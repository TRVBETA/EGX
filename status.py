# GLOBALS: cmd_status
import os
import sqlite3

import config as cfg
import runtime
from db import MIGRATIONS
from portfolio import compute_positions, load_watchlist, parse_trades
from utils import esc


def _format_uptime(seconds: int) -> str:
    seconds = max(0, int(seconds))
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, seconds = divmod(rem, 60)
    if days:
        return f"{days}d {hours}h {minutes}m"
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {seconds}s"
    return f"{seconds}s"


def _db_status():
    try:
        con = sqlite3.connect(cfg.DB_PATH)
        try:
            cur = con.cursor()
            cur.execute("SELECT MAX(version) FROM schema_version")
            row = cur.fetchone()
            version = row[0] if row and row[0] else 0
        finally:
            con.close()
        latest = max(v for v, _, _ in MIGRATIONS)
        return True, f"ok v{version}/{latest}"
    except Exception as e:
        return False, str(e)


def _chart_cache_count():
    try:
        if not os.path.isdir("chart_cache"):
            return 0
        return len([name for name in os.listdir("chart_cache") if name.lower().endswith(".png")])
    except Exception:
        return 0


def cmd_status(chat_id: int):
    """Send a quick local health/status report. No network calls."""
    from telegram_client import tg_send

    db_ok, db_msg = _db_status()
    trades = parse_trades()
    positions, realized, _ = compute_positions(trades)
    watchlist = load_watchlist()
    alert_state = runtime.restore_alert_state() or {}

    alerts_running = runtime.is_alerts_running()
    job_running = runtime.is_job_running()
    persisted_alerts = bool(alert_state.get("running"))

    try:
        from ai_client import groq_budget_status
        budget = groq_budget_status()
    except Exception:
        budget = {"hour_used": 0, "hour_limit": 0, "day_used": 0, "day_limit": 0}

    lines = [
        "<b>EGXEYE Status</b>",
        f"• Bot: ✅ running | uptime {_format_uptime(runtime.uptime_seconds())}",
        f"• Alerts: {'🟢 running' if alerts_running else '⚪ stopped'} | saved {'on' if persisted_alerts else 'off'}",
        f"• Background job: {'🟡 running' if job_running else '⚪ idle'}",
        f"• Database: {'✅' if db_ok else '🔴'} {esc(db_msg)}",
        f"• Trades: {len(trades)} rows | Open positions: {len(positions)} | Realized symbols: {len(realized)}",
        f"• Watchlist: {len(watchlist)} symbols",
        f"• Chart cache: {_chart_cache_count()} images",
        f"• Telegram token: {'✅ set' if cfg.TELEGRAM_BOT_TOKEN else '🔴 missing'}",
        f"• Groq key: {'✅ set' if cfg.GROQ_API_KEYS else '🔴 missing'}",
        f"• AI news: {'✅ on' if cfg.AI_NEWS_ENABLED else '⚪ off'} | AI Eagle: {'✅ on' if cfg.AI_EAGLE_ENABLED else '⚪ off'}",
        f"• Groq budget: {budget['hour_used']}/{budget['hour_limit']} hour | {budget['day_used']}/{budget['day_limit']} day",
    ]

    last_ai = budget.get("last") or {}
    if last_ai.get("purpose"):
        status_icon = "✅" if last_ai.get("ok") else "⚠️"
        lines.append(f"• Last Groq: {status_icon} {esc(last_ai.get('purpose'))} | {esc(last_ai.get('model'))} | {esc(last_ai.get('prompt_chars'))} chars")
        if last_ai.get("error"):
            lines.append(f"• Last Groq error: {esc(last_ai.get('error'))}")

    if watchlist:
        shown = ", ".join(watchlist[:12])
        more = f" +{len(watchlist) - 12} more" if len(watchlist) > 12 else ""
        lines.append(f"• Watchlist symbols: {esc(shown + more)}")

    tg_send(chat_id, "\n".join(lines))
