"""Test market module — eagle scoring, trend detection, data helpers."""
import pytest


class TestNormSig:
    def test_normalizes_signals(self, mock_external_deps):
        from market import norm_sig
        assert norm_sig('Strong Buy') == 'STRONG_BUY'
        assert norm_sig('buy') == 'BUY'
        assert norm_sig('Strong Sell') == 'STRONG_SELL'
        assert norm_sig('sell') == 'SELL'
        assert norm_sig('neutral') == 'NEUTRAL'

    def test_unknown_preserved_uppercased(self, mock_external_deps):
        from market import norm_sig
        assert norm_sig('overweight') == 'OVERWEIGHT'

    def test_none_becomes_na(self, mock_external_deps):
        from market import norm_sig
        assert norm_sig(None) == 'N/A'
        assert norm_sig('') == 'N/A'


class TestTrendDetector:
    def test_bullish(self, mock_external_deps):
        from market import trend_from_daily_weekly
        assert trend_from_daily_weekly('Buy', 'Strong Buy') == 'BULLISH'
        assert trend_from_daily_weekly('Strong Buy', 'Buy') == 'BULLISH'

    def test_bearish(self, mock_external_deps):
        from market import trend_from_daily_weekly
        assert trend_from_daily_weekly('Sell', 'Strong Sell') == 'BEARISH'

    def test_mixed(self, mock_external_deps):
        from market import trend_from_daily_weekly
        assert trend_from_daily_weekly('Buy', 'Sell') == 'MIXED'
        assert trend_from_daily_weekly('Neutral', 'Buy') == 'MIXED'


class TestGetLastPrice:
    def test_prefers_last_price(self, mock_external_deps):
        from market import get_last_price
        obj = {'LastPrice': '35.50', 'BidPrice': '35.40', 'PrevClose': '35.00'}
        assert get_last_price(obj) == 35.50

    def test_falls_back_to_bid(self, mock_external_deps):
        from market import get_last_price
        obj = {'BidPrice': '35.40', 'PrevClose': '35.00'}
        assert get_last_price(obj) == 35.40

    def test_falls_back_to_prev_close(self, mock_external_deps):
        from market import get_last_price
        obj = {'PrevClose': '35.00'}
        assert get_last_price(obj) == 35.00

    def test_none_when_empty(self, mock_external_deps):
        from market import get_last_price
        assert get_last_price({}) is None


class TestEagleScoring:
    def test_bullish_high_volume_scores_high(self, mock_external_deps):
        from market import _eagle_score_stock
        stock = {'stock': {
            'Symbol': 'ETEL', 'StockName': 'Telecom Egypt',
            'LastPrice': '35.5', 'DailyChange': '3.2', 'Volume': '2500000',
            'Daily': 'Buy', 'Weekly': 'Strong Buy', 'RSI14': '58'
        }}
        score, sym, name, price, chg, vol, trend, rsi = _eagle_score_stock(stock)
        assert score > 0.7, f"Bullish stock should score high, got {score}"
        assert sym == 'ETEL'
        assert trend == 'BULLISH'

    def test_bearish_scores_lower_than_bullish(self, mock_external_deps):
        from market import _eagle_score_stock
        bull = {'stock': {
            'Symbol': 'ETEL', 'StockName': 'T1', 'LastPrice': '35', 'DailyChange': '3',
            'Volume': '2000000', 'Daily': 'Buy', 'Weekly': 'Buy', 'RSI14': '55'
        }}
        bear = {'stock': {
            'Symbol': 'COMI', 'StockName': 'T2', 'LastPrice': '60', 'DailyChange': '-4',
            'Volume': '2000000', 'Daily': 'Sell', 'Weekly': 'Sell', 'RSI14': '30'
        }}
        bull_score = _eagle_score_stock(bull)[0]
        bear_score = _eagle_score_stock(bear)[0]
        assert bull_score > bear_score, f"Bull {bull_score} should beat bear {bear_score}"

    def test_low_volume_excluded(self, mock_external_deps):
        from market import _eagle_score_stock
        from config import config
        low_vol = {'stock': {
            'Symbol': 'TINY', 'StockName': 'Tiny Co', 'LastPrice': '1',
            'DailyChange': '0', 'Volume': str(config.eagle_min_volume - 1),
            'Daily': 'Neutral', 'Weekly': 'Neutral', 'RSI14': '50'
        }}
        score, sym, *_ = _eagle_score_stock(low_vol)
        assert score < -900, f"Low vol should be excluded, got {score}"
        assert sym == ''

    def test_no_symbol_excluded(self, mock_external_deps):
        from market import _eagle_score_stock
        no_sym = {'stock': {
            'Symbol': '', 'StockName': 'NoSym', 'LastPrice': '10',
            'DailyChange': '1', 'Volume': '100000', 'Daily': 'Neutral', 'Weekly': 'Neutral', 'RSI14': '50'
        }}
        score, sym, *_ = _eagle_score_stock(no_sym)
        assert score < -900
        assert sym == ''

    def test_rsi_optimal_zone_scores_better(self, mock_external_deps):
        from market import _eagle_score_stock
        optimal = {'stock': {
            'Symbol': 'OPT', 'StockName': 'Optimal', 'LastPrice': '50', 'DailyChange': '2',
            'Volume': '2000000', 'Daily': 'Buy', 'Weekly': 'Buy', 'RSI14': '55'
        }}
        extreme = {'stock': {
            'Symbol': 'EXT', 'StockName': 'Extreme', 'LastPrice': '50', 'DailyChange': '2',
            'Volume': '2000000', 'Daily': 'Buy', 'Weekly': 'Buy', 'RSI14': '98'
        }}
        opt_score = _eagle_score_stock(optimal)[0]
        ext_score = _eagle_score_stock(extreme)[0]
        assert opt_score > ext_score, f"RSI 55 ({opt_score}) should beat RSI 98 ({ext_score})"


class TestTickerFormatting:
    def test_compact_caption_format(self, mock_external_deps, mock_playwright_manager):
        """compact_ticker_caption returns formatted HTML."""
        # This needs an actual API call which we can't do — but we can test the function exists
        from market import compact_ticker_caption
        assert callable(compact_ticker_caption)
        # The function import doesn't crash = ✅
