# GLOBALS: clean_text, esc, http_get, contains_keyword, now_eg, AR_STATS_MAP, and helpers
import html
import re
from datetime import datetime

# Import shared constants from config (single source of truth)
from config import EGYPT_TZ, ALERT_KEYWORDS


# Shared Arabic → English stats translation (used by market.py and news.py)
AR_STATS_MAP = {
    "متوسط حجم التداول-30 يوم": "Avg Volume (30d)",
    "متوسط حجم التداول-90 يوم": "Avg Volume (90d)",
    "رأس المال السوقي": "Market Cap",
    "نسبة التداول الحر": "Free Float %",
    "مضاعف الربحية": "P/E Ratio",
    "ربحية السهم": "EPS",
    "العائد على الكوبون": "Dividend Yield",
    "إجمالى عدد الأسهم": "Total Shares",
    "القيمة الاسمية": "Par Value",
    "نسبة الطلبات": "Bid Ratio",
    "السيولة": "Liquidity",
    "عدد المساهمين-آخر إفصاح": "Shareholders Count"
}


def now_eg():
    return datetime.now(EGYPT_TZ)


def clean_text(s: str) -> str:
    s = (s or "").replace("ـ", "")
    return re.sub(r"\s+", " ", s).strip()


def esc(s) -> str:
    # Preserve numeric zero; only None becomes empty.
    return html.escape("" if s is None else str(s), quote=False)


def _fmt_exc(e: BaseException) -> str:
    name = type(e).__name__
    msg = str(e).strip()
    if msg:
        return f"{name}: {msg}"
    return name


def to_float(x):
    if x is None: return None
    if isinstance(x, (int, float)): return float(x)
    s = str(x).strip().replace(",", "")
    if not s: return None
    try: return float(s)
    except: return None


def to_int(x):
    v = to_float(x)
    return None if v is None else int(v)


def fmt2(x):
    v = to_float(x)
    return "N/A" if v is None else f"{v:.2f}"


def fmt1(x):
    v = to_float(x)
    return "N/A" if v is None else f"{v:.1f}"


def clamp(v, lo, hi): return max(lo, min(hi, v))


_ARABIC_INDIC = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def normalize_digits_ar(s: str) -> str:
    return (s or "").translate(_ARABIC_INDIC)


def contains_keyword(text: str) -> bool:
    t = (text or "")
    return any(k in t for k in ALERT_KEYWORDS)


def http_get(url, timeout=25, tries=3, backoff=2.0):
    import time
    import requests
    UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, headers=UA, timeout=timeout)
            r.raise_for_status()
            return r
        except Exception as e:
            last = e
            time.sleep(backoff + i * backoff)
    raise last
