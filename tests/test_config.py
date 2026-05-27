"""Test config dataclass — validation, env loading, backward compat."""
import os
import pytest


class TestConfigDataclass:
    """Config.from_env() + validation."""

    def test_from_env_loads_required(self, mock_external_deps):
        """Required secrets come from environment."""
        from config import Config
        cfg = Config.from_env()
        assert cfg.telegram_bot_token == 'test_bot_token_12345'
        assert cfg.groq_api_keys[0] == 'test_groq_key_67890'

    def test_defaults_are_sensible(self, mock_external_deps):
        """Defaults are applied when env vars not set."""
        from config import Config
        cfg = Config.from_env()
        assert cfg.top_default_n == 15
        assert cfg.alert_interval_sec == 120
        assert cfg.fee_fixed_egp == 3.00
        assert cfg.fee_pct == 0.00125
        assert cfg.chart_cache_ttl_sec == 3600
        assert len(cfg.alert_keywords) > 10

    def test_validate_raises_if_no_token(self, mock_external_deps):
        """Validate raises RuntimeError if TELEGRAM_BOT_TOKEN missing."""
        from config import Config
        cfg = Config()
        cfg.groq_api_key = 'test'
        cfg.telegram_bot_token = ''
        with pytest.raises(RuntimeError, match='TELEGRAM_BOT_TOKEN'):
            cfg.validate()

    def test_validate_raises_if_no_groq(self, mock_external_deps):
        """Validate raises RuntimeError if GROQ_API_KEY missing."""
        from config import Config
        cfg = Config()
        cfg.telegram_bot_token = 'test'
        cfg.groq_api_key = ''
        with pytest.raises(RuntimeError, match='GROQ_API_KEY'):
            cfg.validate()

    def test_tg_api_property(self, mock_external_deps):
        """tg_api property constructs correct URL."""
        from config import Config
        cfg = Config()
        cfg.telegram_bot_token = 'abc123'
        assert cfg.tg_api == 'https://api.telegram.org/botabc123'

    def test_ua_property(self, mock_external_deps):
        """UA property returns dict with User-Agent."""
        from config import Config
        cfg = Config()
        assert 'User-Agent' in cfg.ua
        assert 'Chrome' in cfg.ua['User-Agent']

    def test_egypt_tz_is_utc_plus_3(self, mock_external_deps):
        """Egypt timezone is UTC+3."""
        from config import Config
        cfg = Config()
        from datetime import timezone, timedelta
        assert cfg.egypt_tz == timezone(timedelta(hours=3))

    def test_eagle_weights_near_1(self, mock_external_deps):
        """Eagle weights should sum approximately to 1.0."""
        from config import Config
        cfg = Config()
        w_sum = cfg.eagle_w_volume + cfg.eagle_w_trend + cfg.eagle_w_change + cfg.eagle_w_rsi
        assert abs(w_sum - 1.0) < 0.001, f"Weights sum to {w_sum}"


class TestBackwardCompat:
    """Module-level aliases match config dataclass."""

    def test_all_aliases_match_config(self, mock_external_deps):
        """Every module-level constant equals its Config counterpart."""
        from config import config as cfg
        import config

        aliases = [
            ('TELEGRAM_BOT_TOKEN', cfg.telegram_bot_token),
            ('GROQ_API_KEYS', cfg.groq_api_keys),
            ('MODEL_FAST', cfg.model_fast),
            ('GROQ_MIN_DELAY', cfg.groq_min_delay),
            ('ALLOWED_USER_ID', cfg.allowed_user_id),
            ('ENTRY_FILE', cfg.entry_file),
            ('TRADES_FILE', cfg.trades_file),
            ('WATCHLIST_FILE', cfg.watchlist_file),
            ('DB_PATH', cfg.db_path),
            ('TG_MAX_LEN', cfg.tg_max_len),
            ('TOP_DEFAULT_N', cfg.top_default_n),
            ('TOP_MIN_VOLUME', cfg.top_min_volume),
            ('EAGLE_DEFAULT_N', cfg.eagle_default_n),
            ('EAGLE_MIN_VOLUME', cfg.eagle_min_volume),
            ('EAGLE_STAGE_A_CANDIDATES', cfg.eagle_stage_a_candidates),
            ('RECAP_DEFAULT_LIMIT', cfg.recap_default_limit),
            ('RECAP_DEFAULT_DAYS', cfg.recap_default_days),
            ('RECAP_MAX_SCAN_TICKERS', cfg.recap_max_scan_tickers),
            ('RECAP_NEWS_PER_TICKER', cfg.recap_news_per_ticker),
            ('ALERT_INTERVAL_SEC', cfg.alert_interval_sec),
            ('ALERT_TOPVOLUME_N', cfg.alert_topvolume_n),
            ('ALERT_MAX_AI_PER_CYCLE', cfg.alert_max_ai_per_cycle),
            ('ALERT_MAX_SEND_PER_CYCLE', cfg.alert_max_send_per_cycle),
            ('EAGLE_W_VOLUME', cfg.eagle_w_volume),
            ('EAGLE_W_TREND', cfg.eagle_w_trend),
            ('EAGLE_W_CHANGE', cfg.eagle_w_change),
            ('EAGLE_W_RSI', cfg.eagle_w_rsi),
            ('TICKER_SEND_CHART', cfg.ticker_send_chart),
            ('CHART_PROVIDER', cfg.chart_provider),
            ('CHART_CACHE_TTL_SEC', cfg.chart_cache_ttl_sec),
            ('FEE_FIXED_EGP', cfg.fee_fixed_egp),
            ('FEE_PCT', cfg.fee_pct),
        ]

        for name, expected in aliases:
            actual = getattr(config, name)
            assert actual == expected, f"{name}: {actual!r} != {expected!r}"

    def test_alert_keywords_alias(self, mock_external_deps):
        """ALERT_KEYWORDS list alias matches config.alert_keywords."""
        from config import ALERT_KEYWORDS, config as cfg
        assert ALERT_KEYWORDS == cfg.alert_keywords
        assert isinstance(ALERT_KEYWORDS, list)
        assert 'أرباح' in ALERT_KEYWORDS
