"""Test portfolio module — fees, positions, P&L, CSV parsing."""
import os
import sys
import tempfile
import pytest


class TestEstFee:
    def test_fee_calculation(self, mock_external_deps):
        from portfolio import est_fee
        import config as cfg_mod
        fee = est_fee(10000.0)
        expected = cfg_mod.config.fee_fixed_egp + 10000.0 * cfg_mod.config.fee_pct
        assert abs(fee - expected) < 0.01

    def test_fee_zero_value(self, mock_external_deps):
        from portfolio import est_fee
        import config as cfg_mod
        fee = est_fee(0)
        assert abs(fee - cfg_mod.config.fee_fixed_egp) < 0.01


class TestComputePositions:
    def test_basic_buy(self, mock_external_deps):
        from portfolio import compute_positions
        trades = [{"sym": "ETEL", "side": "BUY", "qty": 100, "price": 25.0, "fees": 0}]
        pos, realized, sold_cost = compute_positions(trades)
        assert pos["ETEL"]["qty"] == 100
        assert abs(pos["ETEL"]["avg_cost"] - 25.0) < 0.01
        assert realized["ETEL"] == 0

    def test_buy_then_partial_sell(self, mock_external_deps):
        from portfolio import compute_positions
        trades = [
            {"sym": "ETEL", "side": "BUY",  "qty": 100, "price": 25.0, "fees": 0},
            {"sym": "ETEL", "side": "SELL", "qty": 50,  "price": 26.0, "fees": 0},
        ]
        pos, realized, sold_cost = compute_positions(trades)
        assert pos["ETEL"]["qty"] == 50
        assert abs(realized["ETEL"] - 50.0) < 0.01

    def test_buy_then_full_sell(self, mock_external_deps):
        from portfolio import compute_positions
        trades = [
            {"sym": "ETEL", "side": "BUY",  "qty": 100, "price": 25.0, "fees": 0},
            {"sym": "ETEL", "side": "SELL", "qty": 100, "price": 30.0, "fees": 0},
        ]
        pos, realized, sold_cost = compute_positions(trades)
        assert "ETEL" not in pos
        assert abs(realized["ETEL"] - 500.0) < 0.01

    def test_multiple_symbols(self, mock_external_deps):
        from portfolio import compute_positions
        trades = [
            {"sym": "ETEL", "side": "BUY",  "qty": 100, "price": 25, "fees": 0},
            {"sym": "COMI", "side": "BUY",  "qty": 200, "price": 62, "fees": 0},
            {"sym": "ETEL", "side": "SELL", "qty": 30,  "price": 27, "fees": 0},
        ]
        pos, realized, sold_cost = compute_positions(trades)
        assert pos["ETEL"]["qty"] == 70
        assert pos["COMI"]["qty"] == 200
        assert abs(realized["ETEL"] - 60.0) < 0.01

    def test_avg_cost_updates_on_multiple_buys(self, mock_external_deps):
        from portfolio import compute_positions
        trades = [
            {"sym": "ETEL", "side": "BUY", "qty": 50, "price": 20, "fees": 0},
            {"sym": "ETEL", "side": "BUY", "qty": 50, "price": 30, "fees": 0},
        ]
        pos, _, _ = compute_positions(trades)
        assert abs(pos["ETEL"]["avg_cost"] - 25.0) < 0.01

    def test_fees_affect_avg_cost(self, mock_external_deps):
        from portfolio import compute_positions
        import config as cfg_mod
        fee = cfg_mod.config.fee_fixed_egp + 2500 * cfg_mod.config.fee_pct
        trades = [
            {"sym": "ETEL", "side": "BUY", "qty": 100, "price": 25, "fees": fee},
        ]
        pos, _, _ = compute_positions(trades)
        expected_cost = (2500 + fee) / 100
        assert abs(pos["ETEL"]["avg_cost"] - expected_cost) < 0.001

    def test_empty_trades(self, mock_external_deps):
        from portfolio import compute_positions
        pos, realized, sold_cost = compute_positions([])
        assert pos == {}
        assert realized == {}
        assert sold_cost == {}

    def test_sell_more_than_held_silently_capped(self, mock_external_deps):
        from portfolio import compute_positions
        trades = [
            {"sym": "ETEL", "side": "BUY",  "qty": 50, "price": 25, "fees": 0},
            {"sym": "ETEL", "side": "SELL", "qty": 100, "price": 26, "fees": 0},
        ]
        pos, realized, _ = compute_positions(trades)
        assert "ETEL" not in pos
        # value = original_qty * price = 100*26 = 2600
        # qty_sold = min(50, 100) = 50
        # cost_basis = 50 * 25 = 1250
        # realized = (2600 - 0) - 1250 = 1350
        assert abs(realized["ETEL"] - 1350.0) < 0.01


class TestCsvParsing:
    def test_parse_trades_with_csv_reader(self, mock_external_deps, temp_db):
        from portfolio import parse_trades, append_trade
        import config as cfg_mod
        import sqlite3
        
        cfg_mod.config.db_path = temp_db
        cfg_mod.DB_PATH = temp_db
        
        # Clear any existing trades
        con = sqlite3.connect(temp_db)
        con.execute("DELETE FROM trades")
        con.commit()
        con.close()
    
        # Insert a trade
        append_trade("BUY", "COM,I", 10.0, 5.0, 1.0)
    
        trades = parse_trades()
        assert len(trades) == 1
        assert trades[0]["sym"] == "COM,I"

class TestLoadWatchlist:
    def test_loads_and_filters(self, mock_external_deps, temp_db):
        from portfolio import load_watchlist, save_watchlist
        import config as cfg_mod
        
        cfg_mod.config.db_path = temp_db
        cfg_mod.DB_PATH = temp_db

        save_watchlist(["ETEL", "COMI", "SWDY", "invalid!!!"])
        
        result = load_watchlist()
        assert len(result) == 3
        assert "ETEL" in result
        assert "COMI" in result
        assert "SWDY" in result
        assert "invalid!!!" not in result