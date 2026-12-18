# Doomsday 3D + Dolby Atmos Ticket Watcher

A Telegram alert monitor for the public STAR Cineplex Avengers: Doomsday movie page. It is configured for **all branches** and only alerts when a single compact listing appears to contain all of: a target date (from 22 December 2026 onward by default), a showtime/booking cue, **3D**, and **Atmos / Dolby Atmos**.

## Render environment variables

| Key | Value |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Private token from BotFather |
| `TELEGRAM_CHAT_ID` | Your Telegram chat ID |
| `MOVIE_URL` | `https://starcineplex.com/movies/avengers-doomsday` |
| `CHECK_INTERVAL` | `60` (seconds; do not set below 60) |
| `START_DATE` | `2026-12-22` |
| `DAYS_AHEAD` | `45` |

## Deploy on Render

- Runtime: Python
- Build command: `pip install -r requirements.txt`
- Start command: `gunicorn app:app --workers 1 --threads 4 --timeout 60`
- Add the environment variables above.
- Use one worker because the checker runs in the web process.

## Important limitations

- The checker reads publicly served HTML. If STAR Cineplex loads its showtimes from a JavaScript API or changes its page layout, the checker may miss listings. Check the dashboard and verify every alert on the official site.
- The filter is conservative: both 3D and Atmos text must appear in the same compact listing block. A listing that omits either label will not trigger an alert, even if the actual hall supports it.
- This is an alert-only tool. It does not reserve seats, purchase tickets, bypass queues or captchas, or make phone calls.
- The Telegram message recommends three adjacent seats near the centre and middle rows, but live seat-map data is not currently exposed to this checker, so it cannot select or guarantee seats. Complete seat selection yourself on the official booking page.
- Keep the bot token private. Never commit `.env` or paste the token into public chats or screenshots.
- Free hosting may sleep or pause background checks. Confirm the host's current always-on policy before relying on it.
