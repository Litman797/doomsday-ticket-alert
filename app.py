import os
import re
import time
import threading
from datetime import date, datetime, timedelta

import requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify, render_template_string

MOVIE_URL = os.getenv("MOVIE_URL", "https://starcineplex.com/movies/avengers-doomsday")
CHECK_INTERVAL = max(60, int(os.getenv("CHECK_INTERVAL", "60")))
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
START_DATE = os.getenv("START_DATE", "2026-12-22").strip()
DAYS_AHEAD = max(1, min(120, int(os.getenv("DAYS_AHEAD", "45"))))

BRANCHES = {
    "Bashundhara City": ["bashundhara", "panthapath"],
    "SKS Tower": ["sks tower", "sks"],
    "Sony Square": ["sony square", "sony"],
    "Shimanto Shambhar": ["shimanto shambhar", "shimanto shambhar"],
    "Centrepoint": ["centrepoint", "centerpoint"],
    "Bangladesh Military Museum": ["military museum", "bijoy sarani", "bijoy shoroni"],
    "Shimanto Tower": ["shimanto tower", "narayanganj"],
    "Bali Arcade": ["bali arcade"],
    "Finlay Square": ["finlay square", "chattogram"],
}

BOOKING_WORDS = ("book", "booking", "book now", "book tickets", "buy tickets", "select showtime", "choose seats", "available", "ticket")
TIME_RE = re.compile(r"\b(?:[01]?\d|2[0-3])[:.]\d{2}\s*(?:am|pm)?\b", re.I)
ATMOS_RE = re.compile(r"\b(atmos|dolby\s*atmos)\b", re.I)
THREE_D_RE = re.compile(r"\b(3\s*d|3d)\b", re.I)

app = Flask(__name__)
lock = threading.Lock()
state = {
    "status": "Starting", "last_checked": "Not checked yet",
    "last_message": "Waiting for the first check.", "page_title": "Avengers: Doomsday",
    "qualifying_showings": [], "alerted_showings": [],
}

HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#10131d"><title>Doomsday 3D Atmos Ticket Watch</title>
<style>*{box-sizing:border-box}body{margin:0;background:#10131d;color:#f5f7ff;font:16px system-ui,sans-serif}main{max-width:680px;margin:0 auto;padding:28px 18px}.top{color:#a9b4d0;font-size:13px;letter-spacing:2px;text-transform:uppercase}h1{font-size:29px;margin:10px 0}.sub,.note{color:#a9b4d0;line-height:1.55}.card{background:#1a2030;border:1px solid #30394f;border-radius:18px;padding:20px;margin:20px 0}.status{font-size:20px;font-weight:700;margin:6px 0 12px}.meta{color:#a9b4d0;font-size:13px;line-height:1.9}.btn{display:block;text-align:center;background:#7257e8;color:white;text-decoration:none;padding:14px;border-radius:12px;font-weight:700;margin-top:16px}.tag{display:inline-block;border:1px solid #46516d;border-radius:99px;padding:5px 10px;color:#cbd5f1;font-size:12px;margin:2px}.show{padding:12px;background:#111827;border-radius:10px;margin-top:9px}.note{font-size:13px}</style></head><body><main><div class="top">Personal ticket monitor</div><h1>Avengers: Doomsday</h1><p class="sub">Monitoring all STAR Cineplex branches. Alerts require BOTH 3D and Dolby Atmos.</p><div class="card"><span class="tag">ALL BRANCHES</span><span class="tag">3D ONLY</span><span class="tag">DOLBY ATMOS ONLY</span><div class="status" id="status">Loading status…</div><p class="sub" id="message">Checking official movie page.</p><strong>Qualifying showings</strong><div id="shows"></div><p class="meta">Last checked: <span id="checked">—</span><br>Check interval: <span id="interval">—</span> seconds<br>Telegram: <span id="telegram">—</span></p><a class="btn" href="https://starcineplex.com/movies/avengers-doomsday" target="_blank" rel="noopener">Open official movie page</a></div><p class="note">A match is a detected listing, not a ticket reservation. Seat availability can change. The bot does not purchase tickets or bypass queues/captchas. If the website loads schedules dynamically or changes its page structure, manual verification may be needed.</p></main><script>async function refresh(){try{const r=await fetch('/api/status');const d=await r.json();document.getElementById('status').textContent=d.status;document.getElementById('message').textContent=d.last_message;document.getElementById('checked').textContent=d.last_checked;document.getElementById('interval').textContent=d.interval;document.getElementById('telegram').textContent=d.telegram_configured?'Configured':'Not configured';const root=document.getElementById('shows');root.innerHTML='';(d.qualifying_showings||[]).forEach(s=>{const el=document.createElement('div');el.className='show';el.textContent=[s.date,s.branch,s.hall,s.time,'3D + Dolby Atmos'].filter(Boolean).join(' · ');root.appendChild(el);});if(!root.children.length)root.textContent='No qualifying showings detected yet.';}catch(e){document.getElementById('status').textContent='Status unavailable';}}refresh();setInterval(refresh,15000);</script></body></html>"""


def date_variants(iso_date):
    try:
        dt = datetime.strptime(iso_date, "%Y-%m-%d")
    except ValueError:
        return []
    return [dt.strftime("%d %b %Y").lower(), dt.strftime("%d %B %Y").lower(), dt.strftime("%Y-%m-%d").lower(), dt.strftime("%d/%m/%Y").lower(), dt.strftime("%d-%m-%Y").lower(), dt.strftime("%b %d, %Y").lower(), dt.strftime("%B %d, %Y").lower(), dt.strftime("%d %b").lower(), dt.strftime("%d %B").lower()]


def target_dates():
    try:
        start = date.fromisoformat(START_DATE)
    except ValueError:
        start = date(2026, 12, 22)
    return [(start + timedelta(days=i)).isoformat() for i in range(DAYS_AHEAD)]


def find_branch(text):
    low = text.lower()
    for branch, aliases in BRANCHES.items():
        if any(alias in low for alias in aliases):
            return branch
    return "Branch not identified"


def extract_qualifying_showings(soup):
    dates = target_dates()
    found = {}
    # Inspect compact DOM containers so the date, branch, format and showtime
    # are associated with the same listing rather than unrelated page text.
    for node in soup.find_all(["article", "li", "tr", "section", "div"]):
        block = re.sub(r"\s+", " ", node.get_text(" ", strip=True)).strip()
        if not block or len(block) > 3500:
            continue
        low = block.lower()
        if not THREE_D_RE.search(block) or not ATMOS_RE.search(block):
            continue
        if not (TIME_RE.search(block) or any(word in low for word in BOOKING_WORDS)):
            continue
        branch = find_branch(block)
        time_match = TIME_RE.search(block)
        time_text = time_match.group(0) if time_match else "Showtime listed"
        hall_match = re.search(r"\bhall\s*[-#]?\s*[a-z0-9]+(?:\s*\([^)]*\))?", block, re.I)
        hall = hall_match.group(0) if hall_match else "Atmos hall"
        for iso in dates:
            if any(v in low for v in date_variants(iso)):
                key = (iso, branch, hall.lower(), time_text.lower())
                found[key] = {"date": iso, "branch": branch, "hall": hall, "time": time_text}
    return list(found.values())


def telegram_send(message):
    if not BOT_TOKEN or not CHAT_ID:
        return False
    try:
        response = requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage", json={"chat_id": CHAT_ID, "text": message, "disable_web_page_preview": False}, timeout=15)
        response.raise_for_status()
        return response.json().get("ok", False)
    except requests.RequestException as exc:
        with lock:
            state["last_message"] = f"Telegram send failed: {exc.__class__.__name__}"
        return False


def check_once():
    now = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
    try:
        response = requests.get(MOVIE_URL, headers={"User-Agent": "Mozilla/5.0 (compatible; DoomsdayTicketWatcher/3.0)"}, timeout=25)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        title = soup.title.get_text(" ", strip=True) if soup.title else "Avengers: Doomsday"
        matches = extract_qualifying_showings(soup)
        with lock:
            state["last_checked"] = now
            state["page_title"] = title
            state["qualifying_showings"] = matches
            state["status"] = "3D + Dolby Atmos show detected" if matches else "Waiting for 3D + Dolby Atmos showings"
            state["last_message"] = (f"Found {len(matches)} possible qualifying listing(s). Check details on the official site." if matches else "No listing containing the target date, 3D, Dolby Atmos and a showtime/booking cue was detected.")
            already = set(state["alerted_showings"])
        for show in matches:
            key = "|".join([show["date"], show["branch"], show["hall"], show["time"]])
            if key in already:
                continue
            msg = ("🎟️ DOOMSDAY — 3D + DOLBY ATMOS SHOW DETECTED\n\n"
                   f"Date: {show['date']}\nBranch: {show['branch']}\nHall: {show['hall']}\nShowtime: {show['time']}\n\n"
                   "Open STAR Cineplex and verify the listing and seat map now:\n" + MOVIE_URL +
                   "\n\nSeat preference: choose 3 adjacent seats near the horizontal centre, around the middle rows, if available. This alert does not reserve seats.")
            if telegram_send(msg):
                with lock:
                    state["alerted_showings"].append(key)
    except requests.RequestException as exc:
        with lock:
            state["last_checked"] = now
            state["status"] = "Could not check official page"
            state["last_message"] = f"Page check failed: {exc.__class__.__name__}. The monitor will retry."


def monitor_loop():
    while True:
        check_once()
        time.sleep(CHECK_INTERVAL)


threading.Thread(target=monitor_loop, daemon=True).start()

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
    return jsonify(data)

@app.get("/health")
def health():
    return jsonify({"ok": True})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "10000")))
