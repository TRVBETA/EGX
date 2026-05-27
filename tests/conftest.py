"""
Test fixtures for the EGX trading bot.
Provides mock config, temp DB, sample data — no network needed.
"""
import sys
import os
import tempfile
import json
from unittest.mock import MagicMock

import pytest

# Ensure workspace root is in path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture(autouse=True)
def mock_external_deps():
    """Mock all external libraries that need network/GPU to prevent import errors."""
    mocks = {
        'playwright': MagicMock(),
        'playwright.async_api': MagicMock(),
        'groq': MagicMock(),
        'bs4': MagicMock(),
        'dotenv': MagicMock(),
        'concurrent.futures': MagicMock(),
    }
    for mod, mock in mocks.items():
        sys.modules[mod] = mock
    import dotenv
    dotenv.load_dotenv = lambda: None

    # Set env vars before any imports
    os.environ['TELEGRAM_BOT_TOKEN'] = 'test_bot_token_12345'
    os.environ['GROQ_API_KEY'] = 'test_groq_key_67890'
    yield
    # Cleanup
    for mod in list(mocks.keys()):
        if mod in sys.modules:
            del sys.modules[mod]


@pytest.fixture
def temp_db():
    """Create a temporary database with full schema."""
    import config
    import db
    with tempfile.TemporaryDirectory() as tmp:
        db_path = os.path.join(tmp, 'test.db')
        config.config.db_path = db_path
        config.DB_PATH = db_path
        db.DB_PATH = db_path
        db.db_init()
        yield db_path


@pytest.fixture
def sample_trades():
    """Sample trade list for P&L tests."""
    return [
        {"ts": "2024-01-01T10:00:00", "side": "BUY",  "sym": "ETEL", "qty": 100, "price": 25.0, "fees": 0, "net": -2500},
        {"ts": "2024-01-02T10:00:00", "side": "SELL", "sym": "ETEL", "qty": 50,  "price": 26.0, "fees": 0, "net": 1300},
        {"ts": "2024-01-03T10:00:00", "side": "BUY",  "sym": "COMI", "qty": 200, "price": 62.0, "fees": 0, "net": -12400},
    ]


@pytest.fixture
def mock_playwright_manager():
    """Mock the PlaywrightManager singleton so modules can import safely."""
    import playwright_manager
    playwright_manager.pw_manager.start = lambda: None
    playwright_manager.pw_manager.run_sync = lambda coro, timeout=120: None
    return playwright_manager.pw_manager


@pytest.fixture
def mock_telegram():
    """Mock tg_send and tg_send_photo so modules can call them."""
    import telegram_client
    original_send = telegram_client.tg_send
    original_photo = telegram_client.tg_send_photo
    telegram_client.tg_send = MagicMock()
    telegram_client.tg_send_photo = MagicMock()
    yield telegram_client
    telegram_client.tg_send = original_send
    telegram_client.tg_send_photo = original_photo
