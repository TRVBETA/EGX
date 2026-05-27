import os, time, threading, re, json, sqlite3, asyncio, html, shutil
import concurrent.futures
from datetime import datetime, timezone, timedelta
from dataclasses import dataclass, field
from typing import List, Optional, Dict
from dotenv import load_dotenv
load_dotenv()
import requests
from bs4 import BeautifulSoup
from groq import Groq
from playwright.async_api import async_playwright

import logging

# =======================
# LOGGING SETUP
# =======================

def setup_logging():
    logger = logging.getLogger("egxeye")
    logger.setLevel(logging.DEBUG)
    fh = logging.FileHandler("egxeye.log", encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(logging.Formatter(
        '%(asctime)s | %(levelname)-8s | %(module)s:%(lineno)d | %(message)s'
    ))
    ch = logging.StreamHandler()
    ch.setLevel(logging.INFO)
    ch.setFormatter(logging.Formatter('%(levelname)s: %(message)s'))
    logger.addHandler(fh)
    logger.addHandler(ch)
    return logger

log = setup_logging()

# =======================
# ENV HELPERS
# =======================

def _env(key: str, default=None):
    v = os.getenv(key)
    if v is None:
        return default
    v = str(v).strip()
    return v if v else default

def _env_int(key: str, default: int) -> int:
    v = _env(key)
    return int(v) if v is not None else default

def _env_float(key: str, default: float) -> float:
    v = _env(key)
    return float(v) if v is not None else default

def _env_bool(key: str, default: bool) -> bool:
    v = _env(key)
    if v is None:
        return default
    return str(v).lower() in ("1", "true", "yes", "y", "on")

# =======================
# CONFIG DATACLASS
# =======================

@dataclass
class Config:
    # --- Required secrets ---
    telegram_bot_token: str = ""
    groq_api_keys: list = field(default_factory=list)
    gemini_api_key: str = ""

    # --- Groq / Telegram ---
    model_fast: str = "llama-3.1-8b-instant"
    model_reasoning: str = "llama-3.3-70b-versatile"
    groq_min_delay: float = 1.2
    allowed_user_id: int = 0

    # --- Local paths ---
    entry_file: str = "entry.txt"
    trades_file: str = "trades.txt"
    watchlist_file: str = "watchlist.txt"
    db_path: str = "bot.db"

    # --- Runtime objects (not from env) ---
    egypt_tz: timezone = timezone(timedelta(hours=3))
    tg_max_len: int = 3900

    # --- Market scan ---
    top_default_n: int = 15
    top_min_volume: int = 100_000
    eagle_default_n: int = 10
    eagle_min_volume: int = 80_000
    eagle_stage_a_candidates: int = 50
    recap_default_limit: int = 25
    recap_default_days: int = 2
    recap_max_scan_tickers: int = 40
    recap_news_per_ticker: int = 5

    # --- AI controls ---
    ai_news_enabled: bool = True
    ai_eagle_enabled: bool = True
    ai_news_max_article_chars: int = 6500
    ai_eagle_max_candidates: int = 8
    ai_eagle_stock_news_limit: int = 5
    ai_eagle_article_excerpts: int = 2
    ai_groq_max_calls_per_hour: int = 30
    ai_groq_max_calls_per_day: int = 200
    ai_market_cache_open_sec: int = 0
    ai_market_cache_closed_sec: int = 900
    ai_news_cache_open_sec: int = 0
    ai_news_cache_closed_sec: int = 1800
    ai_article_cache_sec: int = 21600
    ai_decision_cache_open_sec: int = 900
    ai_decision_cache_closed_sec: int = 3600

    # --- Alerts ---
    alert_interval_sec: int = 120
    alert_topvolume_n: int = 30
    alert_max_ai_per_cycle: int = 8
    alert_max_send_per_cycle: int = 6
    alert_keywords: List[str] = field(default_factory=lambda: [
        "أرباح","خسائر","توزيع","توزيعات","كوبون","زيادة رأس المال","تخفيض رأس المال",
        "استحواذ","اندماج","عرض شراء","تمويل","قرض","تسهيلات","سندات",
        "إيقاف","إلغاء","شطب","غرامة","تحقيق","حكم","موافقة","رفض","تنظيم","إفصاح",
        "تعيين","استقالة","مجلس الإدارة","الرقابة","الهيئة"
    ])

    # --- EAGLE scoring ---
    eagle_w_volume: float = 0.35
    eagle_w_trend: float = 0.30
    eagle_w_change: float = 0.20
    eagle_w_rsi: float = 0.15

    # --- Chart ---
    ticker_send_chart: bool = True
    chart_provider: str = "tv"
    chart_cache_ttl_sec: int = 3600  # 1 hour

    # --- Fee model ---
    fee_fixed_egp: float = 3.00
    fee_pct: float = 0.00125

    @classmethod
    def from_env(cls) -> "Config":
        """Load configuration from environment variables with validation."""
        cfg = cls()
        cfg.telegram_bot_token = _env("TELEGRAM_BOT_TOKEN", "") or ""
        raw_groq = _env("GROQ_API_KEYS", _env("GROQ_API_KEY", ""))
        cfg.groq_api_keys = [k.strip() for k in raw_groq.split(",") if k.strip()]
        cfg.gemini_api_key = _env("GEMINI_API_KEY", "")
        cfg.model_fast = _env("MODEL_FAST", "llama-3.1-8b-instant") or "llama-3.1-8b-instant"
        cfg.model_reasoning = _env("MODEL_REASONING", "llama-3.3-70b-versatile") or "llama-3.3-70b-versatile"
        cfg.groq_min_delay = _env_float("GROQ_MIN_DELAY", 1.2)
        cfg.allowed_user_id = _env_int("ALLOWED_USER_ID", 0)
        cfg.entry_file = _env("ENTRY_FILE", "entry.txt") or "entry.txt"
        cfg.trades_file = _env("TRADES_FILE", "trades.txt") or "trades.txt"
        cfg.watchlist_file = _env("WATCHLIST_FILE", "watchlist.txt") or "watchlist.txt"
        cfg.db_path = _env("DB_PATH", "bot.db") or "bot.db"
        cfg.tg_max_len = _env_int("TG_MAX_LEN", 3900)
        cfg.top_default_n = _env_int("TOP_DEFAULT_N", 15)
        cfg.top_min_volume = _env_int("TOP_MIN_VOLUME", 100_000)
        cfg.eagle_default_n = _env_int("EAGLE_DEFAULT_N", 10)
        cfg.eagle_min_volume = _env_int("EAGLE_MIN_VOLUME", 80_000)
        cfg.eagle_stage_a_candidates = _env_int("EAGLE_STAGE_A_CANDIDATES", 50)
        cfg.recap_default_limit = _env_int("RECAP_DEFAULT_LIMIT", 25)
        cfg.recap_default_days = _env_int("RECAP_DEFAULT_DAYS", 2)
        cfg.recap_max_scan_tickers = _env_int("RECAP_MAX_SCAN_TICKERS", 40)
        cfg.recap_news_per_ticker = _env_int("RECAP_NEWS_PER_TICKER", 5)
        cfg.ai_news_enabled = _env_bool("AI_NEWS_ENABLED", True)
        cfg.ai_eagle_enabled = _env_bool("AI_EAGLE_ENABLED", True)
        cfg.ai_news_max_article_chars = _env_int("AI_NEWS_MAX_ARTICLE_CHARS", 6500)
        cfg.ai_eagle_max_candidates = _env_int("AI_EAGLE_MAX_CANDIDATES", 8)
        cfg.ai_eagle_stock_news_limit = _env_int("AI_EAGLE_STOCK_NEWS_LIMIT", 5)
        cfg.ai_eagle_article_excerpts = _env_int("AI_EAGLE_ARTICLE_EXCERPTS", 2)
        cfg.ai_groq_max_calls_per_hour = _env_int("AI_GROQ_MAX_CALLS_PER_HOUR", 30)
        cfg.ai_groq_max_calls_per_day = _env_int("AI_GROQ_MAX_CALLS_PER_DAY", 200)
        cfg.ai_market_cache_open_sec = _env_int("AI_MARKET_CACHE_OPEN_SEC", 0)
        cfg.ai_market_cache_closed_sec = _env_int("AI_MARKET_CACHE_CLOSED_SEC", 900)
        cfg.ai_news_cache_open_sec = _env_int("AI_NEWS_CACHE_OPEN_SEC", 0)
        cfg.ai_news_cache_closed_sec = _env_int("AI_NEWS_CACHE_CLOSED_SEC", 1800)
        cfg.ai_article_cache_sec = _env_int("AI_ARTICLE_CACHE_SEC", 21600)
        cfg.ai_decision_cache_open_sec = _env_int("AI_DECISION_CACHE_OPEN_SEC", 900)
        cfg.ai_decision_cache_closed_sec = _env_int("AI_DECISION_CACHE_CLOSED_SEC", 3600)
        cfg.alert_interval_sec = _env_int("ALERT_INTERVAL_SEC", 120)
        cfg.alert_topvolume_n = _env_int("ALERT_TOPVOLUME_N", 30)
        cfg.alert_max_ai_per_cycle = _env_int("ALERT_MAX_AI_PER_CYCLE", 8)
        cfg.alert_max_send_per_cycle = _env_int("ALERT_MAX_SEND_PER_CYCLE", 6)
        cfg.eagle_w_volume = _env_float("EAGLE_W_VOLUME", 0.35)
        cfg.eagle_w_trend = _env_float("EAGLE_W_TREND", 0.30)
        cfg.eagle_w_change = _env_float("EAGLE_W_CHANGE", 0.20)
        cfg.eagle_w_rsi = _env_float("EAGLE_W_RSI", 0.15)
        cfg.ticker_send_chart = _env_bool("TICKER_SEND_CHART", True)
        cfg.chart_provider = _env("CHART_PROVIDER", "tv") or "tv"
        cfg.chart_cache_ttl_sec = _env_int("CHART_CACHE_TTL_SEC", 3600)
        cfg.fee_fixed_egp = _env_float("FEE_FIXED_EGP", 3.00)
        cfg.fee_pct = _env_float("FEE_PCT", 0.00125)
        cfg.validate()
        return cfg

    def validate(self):
        if not self.telegram_bot_token:
            raise RuntimeError("Set TELEGRAM_BOT_TOKEN in .env or the environment")
        if not self.groq_api_keys:
            raise RuntimeError("Set GROQ_API_KEY in .env or the environment")
        # Validate weights sum approx 1.0
        w_sum = self.eagle_w_volume + self.eagle_w_trend + self.eagle_w_change + self.eagle_w_rsi
        if abs(w_sum - 1.0) > 0.001:
            log.warning("Eagle weights sum to %.3f (expected 1.0)", w_sum)

    @property
    def tg_api(self) -> str:
        return f"https://api.telegram.org/bot{self.telegram_bot_token}"

    @property
    def ua(self) -> dict:
        return {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}


# =======================
# SINGLETON CONFIG + BACKWARD-COMPATIBLE ALIASES
# =======================

config = Config.from_env()

# Runtime objects (not in dataclass — need actual instances)
session = requests.Session()


# Backward-compatible module-level aliases (all existing imports still work)
TELEGRAM_BOT_TOKEN   = config.telegram_bot_token
GROQ_API_KEYS        = config.groq_api_keys
GEMINI_API_KEY       = config.gemini_api_key
MODEL_FAST           = config.model_fast
MODEL_REASONING      = config.model_reasoning
GROQ_MIN_DELAY       = config.groq_min_delay
ALLOWED_USER_ID      = config.allowed_user_id
ENTRY_FILE           = config.entry_file
TRADES_FILE          = config.trades_file
WATCHLIST_FILE       = config.watchlist_file
DB_PATH              = config.db_path
EGYPT_TZ             = config.egypt_tz
TG_MAX_LEN           = config.tg_max_len
TG_API               = config.tg_api
TOP_DEFAULT_N        = config.top_default_n
TOP_MIN_VOLUME       = config.top_min_volume
EAGLE_DEFAULT_N      = config.eagle_default_n
EAGLE_MIN_VOLUME     = config.eagle_min_volume
EAGLE_STAGE_A_CANDIDATES = config.eagle_stage_a_candidates
RECAP_DEFAULT_LIMIT  = config.recap_default_limit
RECAP_DEFAULT_DAYS   = config.recap_default_days
RECAP_MAX_SCAN_TICKERS = config.recap_max_scan_tickers
RECAP_NEWS_PER_TICKER = config.recap_news_per_ticker
ALERT_INTERVAL_SEC   = config.alert_interval_sec
ALERT_TOPVOLUME_N    = config.alert_topvolume_n
ALERT_MAX_AI_PER_CYCLE = config.alert_max_ai_per_cycle
ALERT_MAX_SEND_PER_CYCLE = config.alert_max_send_per_cycle
ALERT_KEYWORDS       = config.alert_keywords
AI_NEWS_ENABLED      = config.ai_news_enabled
AI_EAGLE_ENABLED     = config.ai_eagle_enabled
AI_NEWS_MAX_ARTICLE_CHARS = config.ai_news_max_article_chars
AI_EAGLE_MAX_CANDIDATES = config.ai_eagle_max_candidates
AI_EAGLE_STOCK_NEWS_LIMIT = config.ai_eagle_stock_news_limit
AI_EAGLE_ARTICLE_EXCERPTS = config.ai_eagle_article_excerpts
AI_GROQ_MAX_CALLS_PER_HOUR = config.ai_groq_max_calls_per_hour
AI_GROQ_MAX_CALLS_PER_DAY = config.ai_groq_max_calls_per_day
AI_MARKET_CACHE_OPEN_SEC = config.ai_market_cache_open_sec
AI_MARKET_CACHE_CLOSED_SEC = config.ai_market_cache_closed_sec
AI_NEWS_CACHE_OPEN_SEC = config.ai_news_cache_open_sec
AI_NEWS_CACHE_CLOSED_SEC = config.ai_news_cache_closed_sec
AI_ARTICLE_CACHE_SEC = config.ai_article_cache_sec
AI_DECISION_CACHE_OPEN_SEC = config.ai_decision_cache_open_sec
AI_DECISION_CACHE_CLOSED_SEC = config.ai_decision_cache_closed_sec
EAGLE_W_VOLUME       = config.eagle_w_volume
EAGLE_W_TREND        = config.eagle_w_trend
EAGLE_W_CHANGE       = config.eagle_w_change
EAGLE_W_RSI          = config.eagle_w_rsi
TICKER_SEND_CHART    = config.ticker_send_chart
CHART_PROVIDER       = config.chart_provider
CHART_CACHE_TTL_SEC  = config.chart_cache_ttl_sec
FEE_FIXED_EGP        = config.fee_fixed_egp
FEE_PCT              = config.fee_pct
UA                   = config.ua

# Removed: _telegram_lock (requests.Session is thread-safe — lock caused unnecessary blocking)
# Kept as no-op for backward compat
_telegram_lock = threading.Lock()  # kept as import target, no longer used for HTTP

def _check_tokens():
    config.validate()

log.info("Config loaded")