# GLOBALS: groq_client, _last_groq_call, groq_throttle, groq_decisive_judge, alerts_loop, get_alert_universe
from config import log, MODEL_FAST, GROQ_MIN_DELAY, ALERT_INTERVAL_SEC, ALERT_MAX_AI_PER_CYCLE, ALERT_MAX_SEND_PER_CYCLE
from ai_client import call_groq_json
from runtime import manual_cancel_event, alerts_chat_id, _last_groq_call
from utils import contains_keyword, esc, _fmt_exc
from telegram_client import tg_send
from portfolio import compute_positions, parse_trades
from market import build_universe_from_volume
from config import ALERT_TOPVOLUME_N
from news import get_mubasher_news, news_for_ticker_companyfeed, parse_arabfinance_datetime, mubasher_fetch_article_text, af_fetch_article_text
from db import recap_link_exists, recap_add
from playwright_manager import pw_manager
from utils import now_eg

import time
import json

# Safe default returned when Groq fails
_SAFE_JUDGE_DEFAULT = {
    "should_alert": False,
    "direction": "neutral",
    "confidence": 55,
    "event_type": "other",
    "reason_ar": "",
    "evidence_ar": ""
}


def groq_throttle():
    global _last_groq_call
    dt = time.time() - _last_groq_call
    if dt < GROQ_MIN_DELAY:
        time.sleep(GROQ_MIN_DELAY - dt)


def groq_decisive_judge(ticker: str, title: str, source: str, article_text: str, held_qty: float = 0.0):
    """Returns a judge dict. Never raises — returns safe default on any failure."""
    prompt = f"""
Return ONLY valid JSON.

Decide if this EGX news is decisive enough to alert immediately.

Rules:
- should_alert=true only for actionable, material company-specific events:
  earnings, dividend/coupon, capital change, takeover/offer, suspension/delisting,
  major contract, regulatory sanction/approval, major financing/loan, management change, official disclosure.
- If generic macro or not clearly about the ticker -> should_alert=false.
- Confidence MUST be one of: 55,65,75,85,95.
- Use 95 only when article includes explicit decision or numbers.
- Provide short Arabic reason and a short evidence quote from article.

ticker: {ticker}
held_qty: {held_qty}
source: {source}
headline: {title}

Article:
{article_text[:5500]}

Schema:
{{
 "should_alert": true|false,
 "direction": "bullish|bearish|neutral",
 "confidence": 55|65|75|85|95,
 "event_type": "earnings|dividend|contract|regulatory|capital_change|macro|management|litigation|financing|other",
 "reason_ar": "short Arabic reason",
 "evidence_ar": "short quote"
}}
""".strip()

    return call_groq_json(
        prompt,
        model=MODEL_FAST,
        max_tokens=450,
        temperature=0.1,
        fallback=dict(_SAFE_JUDGE_DEFAULT),
        purpose="alerts_judge"
    )


def get_alert_universe():
    pos, _, _ = compute_positions(parse_trades())
    held = list(pos.keys())
    uni = build_universe_from_volume(ALERT_TOPVOLUME_N)
    for s in held:
        if s not in uni:
            uni.append(s)
    return uni, pos


def alerts_loop():
    from runtime import alerts_chat_id
    chat_id = alerts_chat_id
    if not chat_id:
        log.error("alerts_loop started without chat_id")
        return
        
    tg_send(chat_id, f"🔔 Alerts started (interval {ALERT_INTERVAL_SEC}s). Use /cancel to stop.")

    while not manual_cancel_event.is_set():
        ai_budget = ALERT_MAX_AI_PER_CYCLE
        sent = 0

        try:
            universe, pos = get_alert_universe()

            for sym in universe:
                if manual_cancel_event.is_set():
                    break

                held_qty = pos.get(sym, {}).get("qty", 0.0)

                # Mubasher
                mb_items = get_mubasher_news(sym, limit=2)
                for it in mb_items:
                    if manual_cancel_event.is_set():
                        break
                    if recap_link_exists(it["link"]):
                        continue
                    if not contains_keyword(it["title"]):
                        continue
                    if ai_budget <= 0:
                        break

                    try:
                        article_text = pw_manager.run_sync(mubasher_fetch_article_text(it["link"]), timeout=90)
                    except:
                        article_text = it["title"]

                    j = groq_decisive_judge(sym, it["title"], "mubasher", article_text, held_qty=held_qty)

                    recap_add("alert", sym, it["title"], it["link"], it["datetime"], "mubasher",
                              j.get("direction"), j.get("confidence"), j.get("event_type"),
                              j.get("reason_ar"), j.get("should_alert"))

                    ai_budget -= 1
                    should_alert = bool(j.get("should_alert"))
                    conf = int(j.get("confidence") or 55)
                    direction = (j.get("direction") or "neutral").lower()
                    tag = "🟢" if direction == "bullish" else ("🔴" if direction == "bearish" else "⚪")

                    if should_alert or conf >= 85:
                        sent += 1
                        tg_send(chat_id,
                            f"{tag} <b>ALERT {esc(sym)}</b> {esc(direction.upper())} {conf} | <i>{esc(j.get('event_type'))}</i>\n"
                            f"• <b>{esc(it['title'])}</b>\n"
                            f"• {esc(j.get('reason_ar') or '')}\n"
                            f"• <i>{esc(j.get('evidence_ar') or '')}</i>\n"
                            f"• <a href=\"{esc(it['link'])}\">open</a>"
                        )

                    if sent >= ALERT_MAX_SEND_PER_CYCLE:
                        break

                if sent >= ALERT_MAX_SEND_PER_CYCLE:
                    break

                # ArabFinance
                af_items = news_for_ticker_companyfeed(sym, limit=2, pages=1)
                for date_txt, title, link in af_items:
                    if manual_cancel_event.is_set():
                        break
                    if recap_link_exists(link):
                        continue
                    if not contains_keyword(title):
                        continue
                    if ai_budget <= 0:
                        break

                    dt = parse_arabfinance_datetime(date_txt) or now_eg()

                    try:
                        article_text = pw_manager.run_sync(af_fetch_article_text(link), timeout=90)
                    except:
                        article_text = title

                    j = groq_decisive_judge(sym, title, "arabfinance", article_text, held_qty=held_qty)

                    recap_add("alert", sym, title, link, dt, "arabfinance",
                              j.get("direction"), j.get("confidence"), j.get("event_type"),
                              j.get("reason_ar"), j.get("should_alert"))

                    ai_budget -= 1
                    should_alert = bool(j.get("should_alert"))
                    conf = int(j.get("confidence") or 55)
                    direction = (j.get("direction") or "neutral").lower()
                    tag = "🟢" if direction == "bullish" else ("🔴" if direction == "bearish" else "⚪")

                    if should_alert or conf >= 85:
                        sent += 1
                        tg_send(chat_id,
                            f"{tag} <b>ALERT {esc(sym)}</b> {esc(direction.upper())} {conf} | <i>{esc(j.get('event_type'))}</i>\n"
                            f"• <b>{esc(title)}</b>\n"
                            f"• {esc(j.get('reason_ar') or '')}\n"
                            f"• <i>{esc(j.get('evidence_ar') or '')}</i>\n"
                            f"• <a href=\"{esc(link)}\">open</a>"
                        )

                    if sent >= ALERT_MAX_SEND_PER_CYCLE:
                        break

                time.sleep(0.25)

        except Exception as e:
            tg_send(chat_id, f"alerts error: {esc(e)}")

        # Sleep loop — responsive to cancel
        sleep_total = 0
        while sleep_total < ALERT_INTERVAL_SEC:
            if manual_cancel_event.is_set():
                break
            time.sleep(2)
            sleep_total += 2

    tg_send(chat_id, "🔕 Alerts stopped.")
