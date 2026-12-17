import os, json, hmac, hashlib, urllib.parse, sqlite3, threading, time, requests
from datetime import datetime, timedelta, timezone
from flask import Flask, render_template, request, jsonify
from functools import wraps

app = Flask(__name__)
DB_PATH = os.environ.get("DATABASE_PATH", "calendar.db")
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            event_date TEXT NOT NULL,
            short_text TEXT DEFAULT '',
            description TEXT DEFAULT '',
            event_time TEXT DEFAULT '',
            reminder_minutes INTEGER DEFAULT -1,
            notified INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, event_date, id)
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS preferences (
            user_id TEXT PRIMARY KEY,
            theme TEXT DEFAULT 'lavender'
        )""")

def validate_init_data(init_data):
    if not BOT_TOKEN:
        return None
    try:
        pairs = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True))
        received_hash = pairs.pop("hash", None)
        if not received_hash:
            return None
        data_check_string = "\\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
        secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        calculated = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calculated, received_hash):
            return None
        auth_date = int(pairs.get("auth_date", "0"))
        if datetime.now(timezone.utc).timestamp() - auth_date > 86400:
            return None
        user = json.loads(pairs.get("user", "{}"))
        return str(user["id"])
    except Exception:
        return None

def current_user():
    # Telegram WebApp sends initData in the X-Telegram-Init-Data header.
    raw = request.headers.get("X-Telegram-Init-Data", "")
    return validate_init_data(raw)

def require_user(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        uid = current_user()
        if not uid:
            return jsonify({"error": "Открой приложение через Telegram-бота."}), 401
        request.user_id = uid
        return fn(*args, **kwargs)
    return wrapper

@app.route("/")
def index():
    return render_template("index.html")

@app.get("/api/events")
@require_user
def get_events():
    start = request.args.get("start", "")
    end = request.args.get("end", "")
    with db() as c:
        rows = c.execute(
            "SELECT id,event_date,short_text,description,event_time,reminder_minutes FROM events "
            "WHERE user_id=? AND event_date BETWEEN ? AND ? ORDER BY event_date,event_time",
            (request.user_id, start, end)
        ).fetchall()
    return jsonify([dict(r) for r in rows])

@app.post("/api/events")
@require_user
def save_event():
    data = request.get_json(force=True)
    date = data.get("event_date", "")
    short = str(data.get("short_text", ""))[:100]
    description = str(data.get("description", ""))[:10000]
    event_time = str(data.get("event_time", ""))[:5]
    reminder = int(data.get("reminder_minutes", -1))
    if not date:
        return jsonify({"error": "Не указана дата"}), 400
    if reminder not in [-1, 0, 5, 10, 15, 30, 60, 120, 1440]:
        return jsonify({"error": "Некорректное напоминание"}), 400
    with db() as c:
        if data.get("id"):
            c.execute("""UPDATE events SET event_date=?,short_text=?,description=?,event_time=?,
                         reminder_minutes=?,notified=0 WHERE id=? AND user_id=?""",
                      (date, short, description, event_time, reminder, int(data["id"]), request.user_id))
            event_id = int(data["id"])
        else:
            cur = c.execute("""INSERT INTO events(user_id,event_date,short_text,description,event_time,reminder_minutes)
                               VALUES(?,?,?,?,?,?)""",
                            (request.user_id, date, short, description, event_time, reminder))
            event_id = cur.lastrowid
    return jsonify({"ok": True, "id": event_id})

@app.delete("/api/events/<int:event_id>")
@require_user
def delete_event(event_id):
    with db() as c:
        c.execute("DELETE FROM events WHERE id=? AND user_id=?", (event_id, request.user_id))
    return jsonify({"ok": True})

@app.get("/api/preferences")
@require_user
def get_preferences():
    with db() as c:
        row = c.execute("SELECT theme FROM preferences WHERE user_id=?", (request.user_id,)).fetchone()
        return jsonify({"theme": row["theme"] if row else "lavender"})

@app.post("/api/preferences")
@require_user
def set_preferences():
    theme = request.get_json(force=True).get("theme", "lavender")
    if theme not in ["lavender", "ocean", "mint", "peach", "dark"]:
        return jsonify({"error": "Неизвестная тема"}), 400
    with db() as c:
        c.execute("INSERT INTO preferences(user_id,theme) VALUES(?,?) "
                  "ON CONFLICT(user_id) DO UPDATE SET theme=excluded.theme", (request.user_id, theme))
    return jsonify({"ok": True})

init_db()


# Telegram polling + reminders run in the same web process so the web app and
# scheduler use the same SQLite database. Keep Gunicorn at one worker.
def telegram_send(chat_id, text, reply_markup=None):
    payload = {"chat_id": chat_id, "text": text}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    r = requests.post(f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage", json=payload, timeout=15)
    r.raise_for_status()

def background_loop():
    if not BOT_TOKEN:
        app.logger.warning("BOT_TOKEN is missing; Telegram bot and reminders are disabled.")
        return
    offset = 0
    last_reminder_check = 0
    while True:
        try:
            # Handle /start and show a button that opens the Mini App.
            response = requests.get(
                f"https://api.telegram.org/bot{BOT_TOKEN}/getUpdates",
                params={"timeout": 20, "offset": offset},
                timeout=25
            )
            response.raise_for_status()
            for update in response.json().get("result", []):
                offset = update["update_id"] + 1
                msg = update.get("message", {})
                if msg.get("text", "").startswith("/start"):
                    chat_id = msg["chat"]["id"]
                    webapp_url = os.environ.get("WEBAPP_URL", "").rstrip("/")
                    if webapp_url:
                        markup = {"keyboard": [[{"text": "Открыть календарь", "web_app": {"url": webapp_url}}]],
                                  "resize_keyboard": True}
                        telegram_send(chat_id, "Привет! Здесь можно вести личный календарь и получать напоминания.", markup)
                    else:
                        telegram_send(chat_id, "Добавь WEBAPP_URL в переменные окружения сервиса Render.")
            # Check reminders at least once per 20-second polling cycle.
            now = time.time()
            if now - last_reminder_check >= 20:
                last_reminder_check = now
                with db() as c:
                    rows = c.execute("""SELECT * FROM events
                        WHERE notified=0 AND reminder_minutes>=0 AND event_time!=''""").fetchall()
                    for event in rows:
                        try:
                            event_dt = datetime.strptime(
                                event["event_date"] + " " + event["event_time"], "%Y-%m-%d %H:%M"
                            )
                            remind_at = event_dt - timedelta(minutes=event["reminder_minutes"])
                            current = datetime.now()
                            if remind_at <= current < event_dt:
                                title = event["short_text"] or "У тебя запланировано событие"
                                message = f"🔔 Напоминание!\n{title}\nДата: {event_dt.strftime('%d.%m.%Y в %H:%M')}"
                                if event["description"]:
                                    message += f"\n\n{event['description'][:700]}"
                                telegram_send(event["user_id"], message)
                                c.execute("UPDATE events SET notified=1 WHERE id=?", (event["id"],))
                        except Exception:
                            app.logger.exception("Could not send reminder for event %s", event["id"])
        except Exception:
            app.logger.exception("Telegram background loop failed")
            time.sleep(3)

# Start exactly one polling thread when the single-worker Gunicorn process imports this module.
if BOT_TOKEN and not app.config.get("BACKGROUND_STARTED"):
    app.config["BACKGROUND_STARTED"] = True
    threading.Thread(target=background_loop, daemon=True, name="telegram-calendar-worker").start()
