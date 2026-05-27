# GLOBALS: tg_send, tg_send_photo, help_text
import html
import re

from config import log, TG_MAX_LEN, TG_API, session


def _html_to_plain(text: str) -> str:
    """Best-effort readable fallback if Telegram rejects HTML parsing."""
    text = re.sub(r"<br\s*/?>", "\n", text or "", flags=re.I)
    text = re.sub(r"</p\s*>", "\n", text, flags=re.I)
    text = re.sub(r"<a\s+href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", r"\2 (\1)", text, flags=re.I | re.S)
    text = re.sub(r"</?(b|strong|i|em|code|pre|u|s|span)[^>]*>", "", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text)


def _split_message(text: str, max_len: int = TG_MAX_LEN):
    """Split on line boundaries to avoid breaking HTML tags mid-chunk."""
    text = text or ""
    if len(text) <= max_len:
        return [text]

    chunks = []
    current = ""
    for line in text.splitlines(keepends=True):
        if len(line) > max_len:
            if current:
                chunks.append(current.rstrip())
                current = ""
            for i in range(0, len(line), max_len):
                chunks.append(line[i:i + max_len])
            continue
        if len(current) + len(line) > max_len:
            chunks.append(current.rstrip())
            current = line
        else:
            current += line
    if current:
        chunks.append(current.rstrip())
    return chunks


def _log_telegram_response(method: str, response):
    """Log Telegram API errors without raising into command handlers."""
    try:
        if response is None:
            return
        if not response.ok:
            body = (response.text or "")[:500]
            log.warning("Telegram %s failed: HTTP %s | %s", method, response.status_code, body)
    except Exception as e:
        log.warning("Telegram %s response logging failed: %s", method, e)


def _post_message(chat_id: int, chunk: str, *, parse_mode: str = "HTML", reply_markup: dict = None):
    data = {
        "chat_id": chat_id,
        "text": chunk,
        "disable_web_page_preview": True,
    }
    if parse_mode:
        data["parse_mode"] = parse_mode
    if reply_markup:
        import json
        data["reply_markup"] = json.dumps(reply_markup)
    return session.post(f"{TG_API}/sendMessage", data=data, timeout=25)


def tg_send(chat_id: int, text: str, reply_markup: dict = None):
    """Send a Telegram message safely, with plain-text fallback for bad HTML."""
    if not chat_id:
        log.warning("tg_send called without chat_id")
        return

    try:
        chunks = _split_message(text, TG_MAX_LEN)
        for i, chunk in enumerate(chunks):
            markup = reply_markup if i == len(chunks) - 1 else None
            response = _post_message(chat_id, chunk, parse_mode="HTML", reply_markup=markup)
            if not response.ok and response.status_code == 400 and "parse entities" in (response.text or ""):
                _log_telegram_response("sendMessage/html", response)
                # Retry without parse_mode so important content still arrives.
                plain = _html_to_plain(chunk)
                response = _post_message(chat_id, plain, parse_mode=None, reply_markup=markup)
            _log_telegram_response("sendMessage", response)
    except Exception as e:
        log.warning("Telegram send exception: %s", e)


def tg_send_photo(chat_id: int, caption: str, image_bytes: bytes):
    """Send a Telegram photo and log Telegram-side errors."""
    if not chat_id:
        log.warning("tg_send_photo called without chat_id")
        return

    try:
        files = {"photo": ("chart.png", image_bytes)}
        data = {"chat_id": chat_id, "caption": caption, "parse_mode": "HTML"}
        response = session.post(f"{TG_API}/sendPhoto", data=data, files=files, timeout=90)
        if not response.ok and response.status_code == 400 and "parse entities" in (response.text or ""):
            _log_telegram_response("sendPhoto/html", response)
            data = {"chat_id": chat_id, "caption": _html_to_plain(caption)}
            response = session.post(f"{TG_API}/sendPhoto", data=data, files=files, timeout=90)
        _log_telegram_response("sendPhoto", response)
    except Exception as e:
        log.warning("sendPhoto exception: %s", e)


def help_text():
    return (
        "<b>EGXEYE</b>\n\n"
        "<b>Ticker</b>\n"
        "• /TICKER — snapshot + chart\n"
        "• /chart TICKER — chart + summary\n\n"
        "<b>News</b>\n"
        "• /news TICKER — Mubasher + ArabFinance\n"
        "• /info TICKER — معلومات عن الشركة + stats (cached)\n"
        "• /recap [LIMIT] [DAYS] — market recap (headlines)\n\n"
        "<b>Alerts</b>\n"
        "• /alerts — start decisive alerts (AI)\n"
        "• /cancel — stop alerts / jobs\n\n"
        "<b>Market</b>\n"
        "• /top [N]\n"
        "• /bottom [N]\n"
        "• /eagle [N] — rule-based momentum scan\n"
        "• /eagle TICKER — deep Groq AI stock judge\n"
        "• /eagle_refresh TICKER — force fresh AI judge\n"
        "• /eagle_ai [N] — Groq AI-ranked Eagle scan\n"
        "• /ai_history [TICKER] — previous AI judgments\n"
        "• /yt [URL] — analyze EGX stocks in a video\n"

        "• /status — bot health/status\n\n"
        "<b>Portfolio</b>\n"
        "• /buy SYMBOL QTY PRICE\n"
        "• /sell SYMBOL QTY PRICE\n"
        "• /pnl [SYMBOL]\n"
        "• /watch [list] | /watch add SYMBOL | /watch remove SYMBOL\n"
        "<b>Calendar</b>\n"
        "• /today — today's AGMs, earnings, events\n"
        "• /week — this week's events\n\n"
    )


def tg_answer_callback(callback_query_id: str, text: str = ""):
    try:
        data = {"callback_query_id": callback_query_id}
        if text:
            data["text"] = text
        session.post(f"{TG_API}/answerCallbackQuery", data=data, timeout=10)
    except Exception as e:
        log.warning("answerCallbackQuery error: %s", e)
