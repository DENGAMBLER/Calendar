"""Отдельный процесс для Telegram-бота и отправки напоминаний.
Запускается командой: python bot_worker.py
"""
import os, time, sqlite3, logging, requests
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TOKEN = os.environ["9187986531:AAGklnuJ5zLWKoaknVA3y_a1-IPj3jTJYgo"]
DB_PATH = os.environ.get("DATABASE_PATH", "calendar.db")
WEBAPP_URL = os.environ.get("WEBAPP_URL", "").rstrip("/")
API = f"https://api.telegram.org/bot{TOKEN}"
logging.basicConfig(level=logging.INFO)

def conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c

def send(chat_id, text, reply_markup=None):
    payload = {"chat_id": chat_id, "text": text}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    r = requests.post(f"{API}/sendMessage", json=payload, timeout=20)
    r.raise_for_status()

def send_due_reminders():
    # События хранят локальное время пользователя. Для корректного расчёта
    # часового пояса его можно добавить в настройку приложения позднее.
    now = datetime.now()
    with conn() as c:
        rows = c.execute("""SELECT * FROM events
            WHERE notified=0 AND reminder_minutes>=0 AND event_time!=''""").fetchall()
        for e in rows:
            try:
                event_dt = datetime.strptime(e["event_date"] + " " + e["event_time"], "%Y-%m-%d %H:%M")
                remind_at = event_dt - timedelta(minutes=e["reminder_minutes"])
                if remind_at <= now <= event_dt and event_dt > now:
                    title = e["short_text"] or "У тебя запланировано событие"
                    when = event_dt.strftime("%d.%m.%Y в %H:%M")
                    message = f"🔔 Напоминание!\n{title}\nДата: {when}"
                    if e["description"]:
                        message += f"\n\n{e['description'][:700]}"
                    send(e["user_id"], message)
                    c.execute("UPDATE events SET notified=1 WHERE id=?", (e["id"],))
            except Exception:
                logging.exception("Не удалось обработать событие %s", e["id"])

def handle_updates(offset):
    r = requests.get(f"{API}/getUpdates", params={"timeout": 25, "offset": offset}, timeout=30)
    r.raise_for_status()
    for update in r.json().get("result", []):
        offset = update["update_id"] + 1
        msg = update.get("message", {})
        if msg.get("text", "").startswith("/start"):
            chat_id = msg["chat"]["id"]
            if WEBAPP_URL:
                markup = {"keyboard": [[{"text": "Открыть календарь", "web_app": {"url": WEBAPP_URL}}]],
                          "resize_keyboard": True}
                send(chat_id, "Привет! Здесь можно вести личный календарь и получать напоминания.", markup)
            else:
                send(chat_id, "Привет! Добавь WEBAPP_URL в переменные окружения, чтобы открыть календарь.")
    return offset

def main():
    offset = 0
    logging.info("Bot worker started")
    while True:
        try:
            offset = handle_updates(offset)
            send_due_reminders()
        except Exception:
            logging.exception("Worker loop error")
            time.sleep(5)

if __name__ == "__main__":
    main()
