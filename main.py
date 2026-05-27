# GLOBALS: run, start_job, job_thread
from config import _check_tokens, ALLOWED_USER_ID, TG_API, TICKER_SEND_CHART, session, RECAP_DEFAULT_LIMIT, RECAP_DEFAULT_DAYS, TOP_DEFAULT_N, EAGLE_DEFAULT_N, log
from db import db_init
from portfolio import migrate_entry_to_trades_if_needed, compute_positions, parse_trades, est_fee, cmd_buy, cmd_sell, cmd_pnl
from telegram_client import tg_send, help_text
from runtime import manual_cancel_event, job_thread, alerts_thread, alerts_chat_id, _last_command_time, restore_alert_state, save_alert_state
from market import format_ticker, compact_ticker_caption, top_bottom, cmd_eagle
from news import cmd_info, cmd_news, cmd_recap
from charts import cmd_chart, start_chart
from alerts import alerts_loop
from utils import esc

import time
import threading
import runtime
import re

def start_job(target, chat_id: int):
    global job_thread
    if job_thread and job_thread.is_alive():
        tg_send(chat_id, "A job is already running. Use /cancel.")
        return False
    manual_cancel_event.clear()
    job_thread = threading.Thread(target=target, daemon=True)
    job_thread.start()
    return True

def run():
    global alerts_thread, alerts_chat_id, _last_command_time

    last_update_id = None
    log.info("Bot running... send /help")

    # Auto-resume alerts if they were running before restart
    _resume_alerts_if_needed()

    while True:
        params = {"timeout": 20}
        if last_update_id is not None:
            params["offset"] = last_update_id + 1

        try:
            r = session.get(f"{TG_API}/getUpdates", params=params, timeout=30)
            r.raise_for_status()
            data = r.json()
        except Exception as e:
            log.warning("Poll error: %s", e)
            time.sleep(2)
            continue

        for upd in data.get("result", []):
    
        cbq = upd.get("callback_query")
        if cbq:
            cbq_id = cbq["id"]
            cb_data = cbq.get("data", "")
            cb_msg = cbq.get("message", {})
            chat_id = cb_msg.get("chat", {}).get("id")
            
            from telegram_client import tg_answer_callback
            
            if not ALLOWED_USER_ID or (cbq.get("from", {}).get("id") == ALLOWED_USER_ID):
                if cb_data.startswith("watch_add:"):
                    sym = cb_data.split(":")[1]
                    from portfolio import load_watchlist, save_watchlist
                    wl = load_watchlist()
                    if sym not in wl:
                        wl.append(sym)
                        save_watchlist(wl)
                        tg_answer_callback(cbq_id, f"✅ Added {sym} to watchlist!")
                    else:
                        tg_answer_callback(cbq_id, f"ℹ️ {sym} is already in watchlist.")
                        
                elif cb_data.startswith("watch_rm:"):
                    sym = cb_data.split(":")[1]
                    from portfolio import load_watchlist, save_watchlist
                    wl = load_watchlist()
                    if sym in wl:
                        wl.remove(sym)
                        save_watchlist(wl)
                        tg_answer_callback(cbq_id, f"❌ Removed {sym} from watchlist!")
                    else:
                        tg_answer_callback(cbq_id, f"ℹ️ {sym} not in watchlist.")
                        
                elif cb_data.startswith("chart:"):
                    sym = cb_data.split(":")[1]
                    tg_answer_callback(cbq_id, f"📈 Fetching chart for {sym}...")
                    from charts import start_chart
                    from market import compact_ticker_caption
                    start_chart(chat_id, sym, compact_ticker_caption(sym))
                else:
                    tg_answer_callback(cbq_id, "Unknown action")
            else:
                tg_answer_callback(cbq_id, "Unauthorized")
                
            last_update_id = update_id
            continue
            
        msg = upd.get("message")
            if not msg:
                continue

            update_id = upd.get("update_id")

            # Anti-duplicate guard — only skip, don't advance update_id
            # (advancing would permanently lose the message)
            now_ts = time.time()
            if now_ts - _last_command_time < 1.0:
                continue
            _last_command_time = now_ts

            if ALLOWED_USER_ID:
                uid = (msg.get("from") or {}).get("id")
                if uid != ALLOWED_USER_ID:
                    last_update_id = update_id
                    continue

            chat_id = msg["chat"]["id"]
            text = (msg.get("text") or "").strip()

            try:
                if text in ("/start", "/help"):
                    tg_send(chat_id, help_text())
                elif text == "/status":
                    from status import cmd_status
                    cmd_status(chat_id)

                elif text.startswith("/yt ") or text.startswith("/youtube "):
                    parts = text.split(maxsplit=1)
                    if len(parts) > 1:
                        from youtube import cmd_youtube
                        if start_job(lambda: cmd_youtube(chat_id, parts[1]), chat_id):
                            pass
                    else:
                        tg_send(chat_id, "Usage: /yt [YOUTUBE_URL or TICKER]")

                elif text == "/cancel":
                    manual_cancel_event.set()
                    save_alert_state(running=False)
                    tg_send(chat_id, "Cancel requested.")

                elif text == "/alerts":
                    if alerts_thread and alerts_thread.is_alive():
                        tg_send(chat_id, "Alerts already running. Use /cancel to stop.")
                    else:
                        manual_cancel_event.clear()
                        runtime.alerts_chat_id = chat_id
                        save_alert_state(running=True, chat_id=chat_id)
                        alerts_thread = threading.Thread(target=alerts_loop, daemon=True)
                        alerts_thread.start()
                        tg_send(chat_id, "Starting alerts... /cancel")

                elif text == "/today":
                    from events import cmd_today
                    cmd_today(chat_id)

                elif text == "/week":
                    from events import cmd_week
                    cmd_week(chat_id)

                elif text.startswith("/info "):
                    tkr = text.split(" ", 1)[1].strip().upper()
                    cmd_info(chat_id, tkr)

                elif text.startswith("/recap"):
                    parts = text.split()
                    lim = parts[1] if len(parts) >= 2 else RECAP_DEFAULT_LIMIT
                    days = parts[2] if len(parts) >= 3 else RECAP_DEFAULT_DAYS
                    cmd_recap(chat_id, lim, days)

                elif text.startswith("/news "):
                    parts = text.split()
                    tkr = parts[1].strip().upper()
                    limit = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 3
                    cmd_news(chat_id, tkr, limit)

                elif text.startswith("/chart "):
                    tkr = text.split(" ", 1)[1].strip().upper()
                    cmd_chart(chat_id, tkr)

                elif text.startswith("/top"):
                    parts = text.split()
                    n = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else TOP_DEFAULT_N
                    top_bottom(chat_id, n, losers=False)

                elif text.startswith("/bottom"):
                    parts = text.split()
                    n = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else TOP_DEFAULT_N
                    top_bottom(chat_id, n, losers=True)

                elif text.startswith("/eagle"):
                    parts = text.split()
                    n = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else EAGLE_DEFAULT_N
                    cmd_eagle(chat_id, n)

                elif text.startswith("/buy "):
                    parts = text.split()
                    if len(parts) != 4:
                        tg_send(chat_id, "Usage: /buy SYMBOL QTY PRICE")
                    else:
                        try:
                            cmd_buy(chat_id, parts[1].upper(), float(parts[2]), float(parts[3]))
                        except Exception as e:
                            tg_send(chat_id, f"Invalid numbers. Usage: /buy SYMBOL QTY PRICE ({e})")

                elif text.startswith("/sell "):
                    parts = text.split()
                    if len(parts) != 4:
                        tg_send(chat_id, "Usage: /sell SYMBOL QTY PRICE")
                    else:
                        try:
                            cmd_sell(chat_id, parts[1].upper(), float(parts[2]), float(parts[3]))
                        except Exception as e:
                            tg_send(chat_id, f"Invalid numbers. Usage: /sell SYMBOL QTY PRICE ({e})")

                elif text.startswith("/pnl"):
                    parts = text.split()
                    cmd_pnl(chat_id, only_symbol=parts[1].upper() if len(parts) > 1 else None)

                elif text.startswith("/") and re.fullmatch(r"/[A-Za-z0-9]+", text) and len(text) <= 12:
                    sym = text[1:].upper()
                    try:
                        from portfolio import load_watchlist
                        wl = load_watchlist()
                        watch_btn = {"text": "❌ Unwatch", "callback_data": f"watch_rm:{sym}"} if sym in wl else {"text": "👁️ Watch", "callback_data": f"watch_add:{sym}"}
                        markup = {"inline_keyboard": [[watch_btn, {"text": "📈 Chart", "callback_data": f"chart:{sym}"}]]}
                        tg_send(chat_id, format_ticker(sym), reply_markup=markup)
                        if TICKER_SEND_CHART:
                            start_chart(chat_id, sym, compact_ticker_caption(sym))
                    except Exception as e:
                        tg_send(chat_id, f"/{esc(sym)} error: {esc(e)}")

                else:
                    tg_send(chat_id, "Unknown command. Use /help")

            except Exception as e:
                log.error("Command error for '%s': %s", text, e)
                try:
                    tg_send(chat_id, f"Internal error: {esc(e)}")
                except:
                    pass

            # Atomic: only advance update_id after successful processing
            last_update_id = update_id

        time.sleep(0.5)


def _resume_alerts_if_needed():
    """If alerts were running when bot last stopped, auto-resume them."""
    global alerts_thread, alerts_chat_id
    state = restore_alert_state()
    if state and state.get("running"):
        chat_id = state.get("chat_id")
        if chat_id:
            manual_cancel_event.clear()
            runtime.alerts_chat_id = chat_id
            alerts_thread = threading.Thread(target=alerts_loop, daemon=True)
            alerts_thread.start()
            log.info("Auto-resumed alerts for chat_id=%s", chat_id)
            tg_send(chat_id, "🔄 Alerts auto-resumed after restart. /cancel to stop.")


if __name__ == "__main__":
    _check_tokens()
    db_init()
    migrate_entry_to_trades_if_needed()
    run()
