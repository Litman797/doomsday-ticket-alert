
import os
import re
import time
import threading
import logging
from datetime import date, datetime, timedelta

import requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify, render_template_string

# Configuration
MOVIE_URL = os.getenv(
    "MOVIE_URL",
    "https://starcineplex.com/movies/avengers-doomsday"
)
CHECK_INTERVAL = max(60, int(os.getenv("CHECK_INTERVAL", "60")))
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
START_DATE = os.getenv("START_DATE", "2026-12-22").strip()
DAYS_AHEAD = max(1, min(120, int(os.getenv("DAYS_AHEAD", "45"))))

BRANCHES = {
    "Bashundhara City": ["bashundhara", "panthapath"],
    "SKS Tower": ["sks tower", "sks"],
    "Sony Square": ["sony square", "sony"],
    "Shimanto Shambhar": ["shimanto shambhar"],
    "Centrepoint": ["centrepoint", "centerpoint"],
    "Bangladesh Military Museum": [
        "military museum", "bijoy sarani", "bijoy shoroni"
    ],
    "Shimanto Tower": ["shimanto tower", "narayanganj"],
    "Bali Arcade": ["bali arcade"],
    "Finlay Square": ["finlay square", "chattogram"],
}

BOOKING_WORDS = (
    "book", "booking", "book now", "book tickets",
    "buy tickets", "select showtime", "choose seats",
    "available", "ticket"
)

TIME_RE = re.compile(
    r"\b(?:[01]?\d|2[0-3])[:.]\d{2}\s*(?:am|pm)?\b", re.I
)
ATMOS_RE = re.compile(r"\b(atmos|dolby\s*atmos)\b", re.I)
THREE_D_RE = re.compile(r"\b(3\s*d|3d)\b", re.I)

# Logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s"
)
logger = logging.getLogger("ticket_monitor")

# Flask application
app = Flask(__name__)

lock = threading.Lock()
monitor_start_lock = threading.Lock()
monitor_thread = None

state = {
    "status": "Starting",
    "last_checked": "Not checked yet",
    "last_message": "Waiting for the first check.",
    "page_title": "Avengers: Doomsday",
    "qualifying_showings": [],
    "alerted_showings": [],
}

HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Doomsday Ticket Monitor</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#10131d;color:#f5f7ff;
font:16px system-ui,sans-serif}
main{max-width:800px;margin:auto;padding:28px 18px}
.card{background:#1a2030;border:1px solid #30394f;
border-radius:18px;padding:20px;margin:20px 0}
.sub,.meta{color:#a9b4d0;line-height:1.7}
.status{font-size:20px;font-weight:700;margin:12px 0}
.show{padding:12px;background:#111827;border-radius:10px;margin-top:9px}
.btn{display:block;text-align:center;background:#7257e8;
color:white;text-decoration:none;padding:14px;border-radius:12px;
font-weight:700;margin-top:16px}
</style>
</head>
<body>
<main>
<p>PERSONAL TICKET MONITOR</p>
<h1>Avengers: Doomsday</h1>
<p class="sub">Monitoring all STAR Cineplex branches.
Alerts require BOTH 3D and Dolby Atmos.</p>
<div class="card">
<div class="status" id="status">Starting</div>
<p class="sub" id="message">Waiting for first check.</p>
<strong>Qualifying showings</strong>
<div id="shows">No qualifying showings detected yet.</div>
<p class="meta">
Last checked: <span id="checked">—</span><br>
Check interval: <span id="interval">—</span> seconds<br>
Telegram: <span id="telegram">—</span><br>
Monitor thread: <span id="thread">—</span>
</p>
<a class="btn"
href="https://starcineplex.com/movies/avengers-doomsday"
target="_blank">Open official movie page</a>
</div>
</main>
<script>
async function refresh(){
    try{
        const r=await fetch('/api/status');
        const d=await r.json();
        document.getElementById('status').textContent=d.status;
        document.getElementById('message').textContent=d.last_message;
        document.getElementById('checked').textContent=d.last_checked;
        document.getElementById('interval').textContent=d.interval;
        document.getElementById('telegram').textContent=
            d.telegram_configured?'Configured':'Not configured';
        document.getElementById('thread').textContent=
            d.monitor_thread_alive?'Running':'Not running';

        const root=document.getElementById('shows');
        root.innerHTML='';
        (d.qualifying_showings||[]).forEach(s=>{
            const el=document.createElement('div');
            el.className='show';
            el.textContent=[
                s.date,s.branch,s.hall,s.time,'3D + Dolby Atmos'
            ].filter(Boolean).join(' · ');
            root.appendChild(el);
        });
        if(!root.children.length){
            root.textContent='No qualifying showings detected yet.';
        }
    }catch(e){
        document.getElementById('status').textContent='Status unavailable';
    }
}
refresh();
setInterval(refresh,15000);
</script>
</body>
</html>
"""


def date_variants(iso_date):
    try:
        dt = datetime.strptime(iso_date, "%Y-%m-%d")
    except ValueError:
        return []

    return [
        dt.strftime("%d %b %Y").lower(),
        dt.strftime("%d %B %Y").lower(),
        dt.strftime("%Y-%m-%d").lower(),
        dt.strftime("%d/%m/%Y").lower(),
        dt.strftime("%d-%m-%Y").lower(),
        dt.strftime("%b %d, %Y").lower(),
        dt.strftime("%B %d, %Y").lower(),
        dt.strftime("%d %b").lower(),
        dt.strftime("%d %B").lower(),
    ]


def target_dates():
    try:
        start = date.fromisoformat(START_DATE)
    except ValueError:
        start = date(2026, 12, 22)

    return [
        (start + timedelta(days=i)).isoformat()
        for i in range(DAYS_AHEAD)
    ]


def find_branch(text):
    low = text.lower()

    for branch, aliases in BRANCHES.items():
        if any(alias in low for alias in aliases):
            return branch

    return "Branch not identified"


def extract_qualifying_showings(soup):
    dates = target_dates()
    found = {}

    for node in soup.find_all(
        ["article", "li", "tr", "section", "div"]
    ):
        block = re.sub(
            r"\s+", " ", node.get_text(" ", strip=True)
        ).strip()

        if not block or len(block) > 3500:
            continue

        low = block.lower()

        if not THREE_D_RE.search(block):
            continue

        if not ATMOS_RE.search(block):
            continue

        if not (
            TIME_RE.search(block)
            or any(word in low for word in BOOKING_WORDS)
        ):
            continue

        branch = find_branch(block)

        time_match = TIME_RE.search(block)
        time_text = (
            time_match.group(0)
            if time_match else "Showtime listed"
        )

        hall_match = re.search(
            r"\bhall\s*[-#]?\s*[a-z0-9]+(?:\s*\([^)]*\))?",
            block,
            re.I
        )
        hall = (
            hall_match.group(0)
            if hall_match else "Atmos hall"
        )

        for iso in dates:
            if any(v in low for v in date_variants(iso)):
                key = (
                    iso, branch, hall.lower(), time_text.lower()
                )
                found[key] = {
                    "date": iso,
                    "branch": branch,
                    "hall": hall,
                    "time": time_text,
                }

    return list(found.values())


def telegram_send(message):
    if not BOT_TOKEN or not CHAT_ID:
        logger.warning("Telegram credentials are not configured.")
        return False

    try:
        response = requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            json={
                "chat_id": CHAT_ID,
                "text": message,
            },
            timeout=15
        )
        response.raise_for_status()

        result = response.json()

        if not result.get("ok"):
            logger.error("Telegram API returned an unsuccessful response.")
            return False

        logger.info("Telegram alert sent successfully.")
        return True

    except requests.RequestException:
        logger.exception("Telegram message sending failed.")
        return False


def check_once():
    now = datetime.now().astimezone().strftime(
        "%Y-%m-%d %H:%M:%S %Z"
    )

    logger.info("Checking STAR Cineplex movie page: %s", MOVIE_URL)

    try:
        response = requests.get(
            MOVIE_URL,
            headers={
                "User-Agent": "Mozilla/5.0 TicketWatcher/3.0"
            },
            timeout=25
        )
        response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")

        title = (
            soup.title.get_text(" ", strip=True)
            if soup.title else "Avengers: Doomsday"
        )

        matches = extract_qualifying_showings(soup)

        logger.info(
            "Page check completed; found %d possible showing(s).",
            len(matches)
        )

        with lock:
            state["last_checked"] = now
            state["page_title"] = title
            state["qualifying_showings"] = matches

            state["status"] = (
                "3D + Dolby Atmos show detected"
                if matches
                else "Waiting for 3D + Dolby Atmos showings"
            )

            state["last_message"] = (
                f"Found {len(matches)} possible qualifying listing(s)."
                if matches
                else "No qualifying listing detected yet."
            )

            already = set(state["alerted_showings"])

        for show in matches:
            key = "|".join([
                show["date"],
                show["branch"],
                show["hall"],
                show["time"]
            ])

            if key in already:
                continue

            message = (
                "🎟️ DOOMSDAY — 3D + DOLBY ATMOS SHOW DETECTED\n\n"
                f"Date: {show['date']}\n"
                f"Branch: {show['branch']}\n"
                f"Hall: {show['hall']}\n"
                f"Showtime: {show['time']}\n\n"
                f"Verify the listing here:\n{MOVIE_URL}\n\n"
                "Seat preference: 3 adjacent seats near the "
                "horizontal centre and middle rows, if available. "
                "This alert does not reserve seats."
            )

            if telegram_send(message):
                with lock:
                    state["alerted_showings"].append(key)

    except requests.RequestException as exc:
        logger.exception("STAR Cineplex page request failed")

        with lock:
            state["last_checked"] = now
            state["status"] = "Could not check official page"
            state["last_message"] = (
                f"Page check failed: {exc.__class__.__name__}. "
                "The monitor will retry."
            )


def monitor_loop():
    logger.info(
        "Background monitor thread started; interval=%s seconds.",
        CHECK_INTERVAL
    )

    while True:
        try:
            check_once()

        except Exception:
            logger.exception(
                "Unexpected monitoring error; will retry."
            )

            with lock:
                state["last_checked"] = (
                    datetime.now().astimezone().strftime(
                        "%Y-%m-%d %H:%M:%S %Z"
                    )
                )
                state["status"] = "Monitor error; retrying"
                state["last_message"] = (
                    "Unexpected error. Check Render application logs."
                )

        time.sleep(CHECK_INTERVAL)


def ensure_monitor_started():
    global monitor_thread

    with monitor_start_lock:
        if monitor_thread is None or not monitor_thread.is_alive():
            monitor_thread = threading.Thread(
                target=monitor_loop,
                name="ticket-monitor",
                daemon=True
            )
            monitor_thread.start()
            logger.info("Monitor startup requested.")


@app.before_request
def start_monitor_on_first_request():
    ensure_monitor_started()


@app.get("/")
def home():
    return render_template_string(HTML)


@app.get("/api/status")
def api_status():
    with lock:
        data = dict(state)

    data["interval"] = CHECK_INTERVAL
    data["start_date"] = START_DATE
    data["days_ahead"] = DAYS_AHEAD
    data["telegram_configured"] = bool(BOT_TOKEN and CHAT_ID)
    data["monitor_thread_alive"] = bool(
        monitor_thread and monitor_thread.is_alive()
    )

    return jsonify(data)


@app.get("/health")
def health():
    return jsonify({"ok": True})


if __name__ == "__main__":
    ensure_monitor_started()
    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", "10000"))
    )
