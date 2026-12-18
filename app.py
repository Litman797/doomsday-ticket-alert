    with monitor_start_lock:
        if monitor_thread is None or not monitor_thread.is_alive():
            monitor_thread = threading.Thread(target=monitor_loop, name="ticket-monitor", daemon=True)
            monitor_thread.start()
            logger.info("Monitor startup requested by web process.")


@app.before_request
def start_monitor_on_first_request():
    # Starts reliably under Gunicorn when the first dashboard/API request arrives.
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
    data["monitor_thread_alive"] = bool(monitor_thread and monitor_thread.is_alive())
    return jsonify(data)

@app.get("/health")
def health():
    return jsonify({"ok": True})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "10000")))
