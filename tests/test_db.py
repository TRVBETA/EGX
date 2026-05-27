"""Test database module — migrations, CRUD, alert state."""
import os
import json
import pytest


class TestMigrations:
    def test_migration_v1_to_v4(self, mock_external_deps, temp_db):
        """db_init creates all tables and runs all migrations."""
        import sqlite3
        con = sqlite3.connect(temp_db)
        cur = con.cursor()

        # Schema version
        cur.execute("SELECT MAX(version) FROM schema_version")
        version = cur.fetchone()[0]
        assert version == 8, f"Expected schema v8, got v{version}"

        # Recap table exists with all columns
        cur.execute("PRAGMA table_info(recap)")
        cols = [r[1] for r in cur.fetchall()]
        for col in ['id', 'ts', 'kind', 'ticker', 'title', 'link',
                     'article_ts', 'source', 'direction', 'confidence',
                     'event_type', 'reason_ar', 'should_alert']:
            assert col in cols, f"Missing column: {col}"

        # Profile cache table
        cur.execute("PRAGMA table_info(profile_cache)")
        pcols = [r[1] for r in cur.fetchall()]
        assert 'ticker' in pcols
        assert 'stats_json' in pcols

        # State table
        cur.execute("PRAGMA table_info(state)")
        scols = [r[1] for r in cur.fetchall()]
        assert 'key' in scols
        assert 'value' in scols

        # Generic cache table
        cur.execute("PRAGMA table_info(cache)")
        ccols = [r[1] for r in cur.fetchall()]
        assert 'key' in ccols
        assert 'value_json' in ccols
        assert 'expires_ts' in ccols

        # AI decisions table
        cur.execute("PRAGMA table_info(ai_decisions)")
        acols = [r[1] for r in cur.fetchall()]
        assert 'input_hash' in acols
        assert 'raw_json' in acols
        assert 'confidence' in acols

        con.close()

    def test_migration_idempotent(self, mock_external_deps, temp_db):
        """Running db_init twice doesn't break anything."""
        import db
        db.db_init()  # second run
        import sqlite3
        con = sqlite3.connect(temp_db)
        cur = con.cursor()
        cur.execute("SELECT MAX(version) FROM schema_version")
        assert cur.fetchone()[0] == 8
        con.close()


class TestRecap:
    def test_recap_add_and_exists(self, mock_external_deps, temp_db):
        from db import recap_add, recap_link_exists
        from datetime import datetime, timezone

        link = "https://example.com/test_article"
        assert not recap_link_exists(link)

        recap_add("alert", "ETEL", "Test Title", link,
                  datetime.now(timezone.utc), "mubasher",
                  "bullish", 85, "earnings", "سبب وجيه", 1)

        assert recap_link_exists(link)

    def test_recap_link_exists_empty(self, mock_external_deps, temp_db):
        from db import recap_link_exists
        assert not recap_link_exists("")
        assert not recap_link_exists(None)


class TestProfileCache:
    def test_set_and_get(self, mock_external_deps, temp_db):
        from db import profile_cache_set, profile_cache_get

        profile_cache_set("ETEL", "Telecom Egypt is...",
                          {"رأس المال السوقي": "50,000,000,000"})

        cached = profile_cache_get("ETEL")
        assert cached is not None
        assert "Telecom Egypt" in cached["bio"]
        assert cached["stats"]["رأس المال السوقي"] == "50,000,000,000"

    def test_get_missing_returns_none(self, mock_external_deps, temp_db):
        from db import profile_cache_get
        assert profile_cache_get("NONEXISTENT") is None

    def test_upsert_updates(self, mock_external_deps, temp_db):
        from db import profile_cache_set, profile_cache_get

        profile_cache_set("ETEL", "First version", {})
        profile_cache_set("ETEL", "Second version", {"key": "val"})

        cached = profile_cache_get("ETEL")
        assert cached["bio"] == "Second version"
        assert cached["stats"]["key"] == "val"


class TestAlertState:
    def test_save_and_restore(self, mock_external_deps, temp_db):
        # Update both config.DB_PATH and the dynamic lookup
        import config as cfg_mod
        cfg_mod.DB_PATH = temp_db
        cfg_mod.config.db_path = temp_db

        from runtime import save_alert_state, restore_alert_state

        save_alert_state(running=True, chat_id=123456)
        state = restore_alert_state()
        assert state is not None
        assert state["running"] is True
        assert state["chat_id"] == 123456

    def test_save_stopped(self, mock_external_deps, temp_db):
        import config as cfg_mod
        cfg_mod.DB_PATH = temp_db
        cfg_mod.config.db_path = temp_db

        from runtime import save_alert_state, restore_alert_state

        save_alert_state(running=True, chat_id=999)
        save_alert_state(running=False)
        state = restore_alert_state()
        assert state is not None
        assert state["running"] is False

    def test_restore_when_no_state(self, mock_external_deps, temp_db):
        import config as cfg_mod
        cfg_mod.DB_PATH = temp_db
        cfg_mod.config.db_path = temp_db

        from runtime import restore_alert_state
        state = restore_alert_state()
        assert state is None



class TestCacheAndAIDecisions:
    def test_cache_set_get_expiry(self, mock_external_deps, temp_db):
        from db import cache_set, cache_get
        cache_set("unit:test", {"x": 1}, 60)
        assert cache_get("unit:test") == {"x": 1}
        cache_set("unit:expired", {"x": 2}, 0)
        assert cache_get("unit:expired") is None

    def test_ai_decision_add_and_get(self, mock_external_deps, temp_db):
        from db import ai_decision_add, ai_decision_get_by_hash, ai_decisions_recent
        ai_decision_add("eagle_stock", "HRHO", "abc123", "test-model", "v1",
                        {"verdict": "watch", "ai_score": 77}, score=77,
                        confidence=80, direction="bullish", verdict="watch", summary="ok")
        row = ai_decision_get_by_hash("abc123", max_age_sec=3600)
        assert row is not None
        assert row["raw"]["verdict"] == "watch"
        recent = ai_decisions_recent("HRHO", "eagle_stock", limit=2)
        assert len(recent) == 1
        assert recent[0]["score"] == 77
