"""Tests for /status and /watch commands."""
from unittest.mock import MagicMock


def test_watch_add_remove_list_clear(mock_external_deps, tmp_path, temp_db):
    import config as cfg_mod
    cfg_mod.config.db_path = temp_db
    cfg_mod.DB_PATH = temp_db
    import config as cfg_mod
    import telegram_client
    from portfolio import cmd_watch, load_watchlist

    wl = tmp_path / "watchlist.txt"
    cfg_mod.config.watchlist_file = str(wl)
    cfg_mod.WATCHLIST_FILE = str(wl)

    original_send = telegram_client.tg_send
    telegram_client.tg_send = MagicMock()
    try:
        cmd_watch(123, ["add", "hrho"])
        assert load_watchlist() == ["HRHO"]
        assert "Added HRHO" in telegram_client.tg_send.call_args[0][1]

        cmd_watch(123, ["add", "HRHO"])
        assert load_watchlist() == ["HRHO"]
        assert "already" in telegram_client.tg_send.call_args[0][1]

        cmd_watch(123, ["list"])
        assert "HRHO" in telegram_client.tg_send.call_args[0][1]

        cmd_watch(123, ["remove", "HRHO"])
        assert load_watchlist() == []

        cmd_watch(123, ["clear"])
        assert load_watchlist() == []
    finally:
        telegram_client.tg_send = original_send


def test_status_command_no_network(mock_external_deps, temp_db, tmp_path):
    import config as cfg_mod
    import telegram_client
    from status import cmd_status

    cfg_mod.config.db_path = temp_db
    cfg_mod.DB_PATH = temp_db

    original_send = telegram_client.tg_send
    telegram_client.tg_send = MagicMock()
    try:
        cmd_status(123)
        msg = telegram_client.tg_send.call_args[0][1]
        assert "EGXEYE Status" in msg
        assert "Trades: 0 rows" in msg
        assert "Watchlist: 0 symbols" in msg
        assert "Database: ✅" in msg
    finally:
        telegram_client.tg_send = original_send
