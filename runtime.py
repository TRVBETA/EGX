import threading
import json
import sqlite3
import time

from config import log
# NOTE: DB_PATH accessed dynamically via config.DB_PATH to allow test overrides

BOT_START_TS = time.time()
_last_groq_call = 0.0
_last_command_time = 0
manual_cancel_event = threading.Event()
job_thread = None
alerts_thread = None
alerts_chat_id = None


def is_thread_running(thread) -> bool:
    return bool(thread and thread.is_alive())


def is_job_running() -> bool:
    return is_thread_running(job_thread)


def is_alerts_running() -> bool:
    return is_thread_running(alerts_thread)


def uptime_seconds() -> int:
    return int(time.time() - BOT_START_TS)


def _get_db_path():
    """Get current DB path — allows tests to change config.DB_PATH at runtime."""
    from config import DB_PATH
    return DB_PATH


def save_alert_state(running: bool, chat_id: int = None):
    """Persist alert running state so it can resume after restart."""
    try:
        con = sqlite3.connect(_get_db_path())
        cur = con.cursor()
        cur.execute("""CREATE TABLE IF NOT EXISTS state (
            key TEXT PRIMARY KEY,
            value TEXT
        )""")
        state = {
            "running": running,
            "chat_id": chat_id or alerts_chat_id
        }
        cur.execute("""INSERT INTO state (key, value) VALUES ('alerts', ?)
                       ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
                    (json.dumps(state),))
        con.commit()
        con.close()
    except Exception as e:
        log.warning("Failed to save alert state: %s", e)


def restore_alert_state():
    """Return alert state dict or None if not found."""
    try:
        con = sqlite3.connect(_get_db_path())
        cur = con.cursor()
        cur.execute("""CREATE TABLE IF NOT EXISTS state (
            key TEXT PRIMARY KEY,
            value TEXT
        )""")
        cur.execute("SELECT value FROM state WHERE key='alerts'")
        row = cur.fetchone()
        con.close()
        if row:
            return json.loads(row[0])
    except Exception as e:
        log.warning("Failed to restore alert state: %s", e)
    return None
