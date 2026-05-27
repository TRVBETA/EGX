# GLOBALS: recap_link_exists, recap_add, profile_cache_get, profile_cache_set, db_init, get_db_path
import sqlite3
import json
from datetime import datetime, timezone
from config import config, DB_PATH, log


# =======================
# VERSIONED MIGRATIONS
# =======================
# To add a new migration: append to MIGRATIONS list with next version number.
# Each migration is (version, description, sql).

MIGRATIONS = [
    (1, "Initial recap table", """
        CREATE TABLE IF NOT EXISTS recap (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT,
            kind TEXT,
            ticker TEXT,
            title TEXT,
            link TEXT,
            article_ts TEXT,
            source TEXT,
            direction TEXT,
            confidence INTEGER,
            event_type TEXT,
            reason_ar TEXT,
            should_alert INTEGER
        )
    """),
    (2, "Recap indexes", """
        CREATE INDEX IF NOT EXISTS idx_recap_link ON recap(link);
        CREATE INDEX IF NOT EXISTS idx_recap_article_ts ON recap(article_ts);
    """),
    (3, "Profile cache table", """
        CREATE TABLE IF NOT EXISTS profile_cache (
            ticker TEXT PRIMARY KEY,
            ts TEXT,
            bio TEXT,
            stats_json TEXT
        )
    """),
    (4, "Runtime state table (alert persistence)", """
        CREATE TABLE IF NOT EXISTS state (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    """),
    (5, "Generic JSON cache table", """
        CREATE TABLE IF NOT EXISTS cache (
            key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL,
            created_ts TEXT NOT NULL,
            expires_ts TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_cache_expires_ts ON cache(expires_ts);
    """),
    (6, "AI decisions history", """
        CREATE TABLE IF NOT EXISTS ai_decisions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL,
            kind TEXT,
            ticker TEXT,
            input_hash TEXT,
            model TEXT,
            prompt_version TEXT,
            raw_json TEXT,
            score INTEGER,
            confidence INTEGER,
            direction TEXT,
            verdict TEXT,
            summary TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_ai_decisions_hash ON ai_decisions(input_hash);
        CREATE INDEX IF NOT EXISTS idx_ai_decisions_ticker_kind ON ai_decisions(ticker, kind, ts);
    """),
    (7, "Portfolio trades table", """
        CREATE TABLE IF NOT EXISTS trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL,
            side TEXT NOT NULL,
            symbol TEXT NOT NULL,
            qty REAL NOT NULL,
            price REAL NOT NULL,
            fees REAL NOT NULL,
            net_value REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_trades_symbol ON trades(symbol);
    """),
    (8, "Watchlist table", """
        CREATE TABLE IF NOT EXISTS watchlist (
            symbol TEXT PRIMARY KEY,
            added_ts TEXT NOT NULL
        );
    """),
]


def _schema_version(con):
    """Get current schema version, returns 0 if no version table."""
    cur = con.cursor()
    cur.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY)")
    row = cur.execute("SELECT MAX(version) FROM schema_version").fetchone()
    return (row[0] or 0) if row else 0


def _run_migration(con, version, description, sql):
    """Run one migration safely."""
    try:
        con.executescript(sql)
        con.execute("INSERT INTO schema_version (version) VALUES (?)", (version,))
        con.commit()
        log.info("DB migration v%d: %s", version, description)
    except Exception as e:
        log.error("DB migration v%d failed: %s", version, e)
        raise


def db_init():
    """Initialize database and run any pending migrations."""
    con = sqlite3.connect(DB_PATH)
    try:
        current = _schema_version(con)
        for version, description, sql in MIGRATIONS:
            if version > current:
                _run_migration(con, version, description, sql)
        log.info("DB ready (schema v%d)", max(m[0] for m in MIGRATIONS))
    finally:
        con.close()


def recap_link_exists(link: str) -> bool:
    if not link:
        return False
    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()
    cur.execute("SELECT 1 FROM recap WHERE link=? LIMIT 1", (link,))
    ok = cur.fetchone() is not None
    con.close()
    return ok


def recap_add(kind, ticker, title, link, article_dt=None, source=None,
              direction=None, confidence=None, event_type=None, reason_ar=None, should_alert=None):
    article_ts = article_dt.isoformat() if article_dt else None
    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()
    cur.execute("""INSERT INTO recap
        (ts, kind, ticker, title, link, article_ts, source, direction, confidence, event_type, reason_ar, should_alert)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (datetime.now(timezone.utc).isoformat(), kind, ticker, title, link, article_ts, source,
         direction,
         int(confidence) if confidence is not None else None,
         event_type, reason_ar,
         int(should_alert) if should_alert is not None else None)
    )
    con.commit()
    con.close()


def profile_cache_get(ticker: str):
    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()
    cur.execute("SELECT ts,bio,stats_json FROM profile_cache WHERE ticker=?", (ticker.upper(),))
    row = cur.fetchone()
    con.close()
    if not row:
        return None
    ts, bio, stats_json = row
    try:
        stats = json.loads(stats_json) if stats_json else {}
    except:
        stats = {}
    return {"ts": ts, "bio": bio or "", "stats": stats}


def profile_cache_set(ticker: str, bio: str, stats: dict):
    con = sqlite3.connect(DB_PATH)
    cur = con.cursor()
    cur.execute("""INSERT INTO profile_cache (ticker, ts, bio, stats_json)
                   VALUES (?,?,?,?)
                   ON CONFLICT(ticker) DO UPDATE SET ts=excluded.ts, bio=excluded.bio, stats_json=excluded.stats_json
                """,
                (ticker.upper(), datetime.now(timezone.utc).isoformat(), bio or "", json.dumps(stats or {}, ensure_ascii=False)))
    con.commit()
    con.close()


# =======================
# GENERIC CACHE HELPERS
# =======================

def _utc_now():
    return datetime.now(timezone.utc)


def cache_get(key: str):
    """Return cached JSON value if not expired, otherwise None."""
    if not key:
        return None
    now = _utc_now().isoformat()
    con = sqlite3.connect(DB_PATH)
    try:
        cur = con.cursor()
        cur.execute("SELECT value_json, expires_ts FROM cache WHERE key=?", (key,))
        row = cur.fetchone()
        if not row:
            return None
        value_json, expires_ts = row
        if expires_ts <= now:
            cur.execute("DELETE FROM cache WHERE key=?", (key,))
            con.commit()
            return None
        return json.loads(value_json)
    except Exception as e:
        log.debug("cache_get failed for %s: %s", key, e)
        return None
    finally:
        con.close()


def cache_set(key: str, value, ttl_sec: int):
    """Store JSON value for ttl_sec. ttl<=0 disables writes."""
    if not key or ttl_sec <= 0:
        return
    now = _utc_now()
    expires = datetime.fromtimestamp(now.timestamp() + ttl_sec, tz=timezone.utc)
    con = sqlite3.connect(DB_PATH)
    try:
        cur = con.cursor()
        cur.execute("""INSERT INTO cache (key, value_json, created_ts, expires_ts)
                       VALUES (?,?,?,?)
                       ON CONFLICT(key) DO UPDATE SET
                         value_json=excluded.value_json,
                         created_ts=excluded.created_ts,
                         expires_ts=excluded.expires_ts""",
                    (key, json.dumps(value, ensure_ascii=False, default=str), now.isoformat(), expires.isoformat()))
        con.commit()
    except Exception as e:
        log.debug("cache_set failed for %s: %s", key, e)
    finally:
        con.close()


def cache_delete_expired():
    con = sqlite3.connect(DB_PATH)
    try:
        con.execute("DELETE FROM cache WHERE expires_ts <= ?", (_utc_now().isoformat(),))
        con.commit()
    finally:
        con.close()


def cache_delete(key: str):
    if not key:
        return
    con = sqlite3.connect(DB_PATH)
    try:
        con.execute("DELETE FROM cache WHERE key=?", (key,))
        con.commit()
    finally:
        con.close()


# =======================
# AI DECISION HISTORY
# =======================

def ai_decision_get_by_hash(input_hash: str, max_age_sec: int = None):
    if not input_hash:
        return None
    con = sqlite3.connect(DB_PATH)
    try:
        cur = con.cursor()
        cur.execute("""SELECT ts, raw_json, model, prompt_version, score, confidence, direction, verdict, summary
                       FROM ai_decisions WHERE input_hash=? ORDER BY ts DESC LIMIT 1""", (input_hash,))
        row = cur.fetchone()
        if not row:
            return None
        ts, raw_json, model, prompt_version, score, confidence, direction, verdict, summary = row
        if max_age_sec is not None:
            try:
                age = (_utc_now() - datetime.fromisoformat(ts)).total_seconds()
                if age > max_age_sec:
                    return None
            except Exception:
                return None
        try:
            parsed = json.loads(raw_json) if raw_json else {}
        except Exception:
            parsed = {}
        return {
            "ts": ts, "raw": parsed, "model": model, "prompt_version": prompt_version,
            "score": score, "confidence": confidence, "direction": direction,
            "verdict": verdict, "summary": summary,
        }
    finally:
        con.close()


def ai_decision_add(kind: str, ticker: str, input_hash: str, model: str, prompt_version: str,
                    raw_obj: dict, score=None, confidence=None, direction=None, verdict=None, summary=None):
    con = sqlite3.connect(DB_PATH)
    try:
        con.execute("""INSERT INTO ai_decisions
            (ts, kind, ticker, input_hash, model, prompt_version, raw_json, score, confidence, direction, verdict, summary)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (_utc_now().isoformat(), kind, (ticker or "").upper(), input_hash, model, prompt_version,
             json.dumps(raw_obj or {}, ensure_ascii=False, default=str), score, confidence, direction, verdict, summary))
        con.commit()
    except Exception as e:
        log.debug("ai_decision_add failed: %s", e)
    finally:
        con.close()


def ai_decisions_recent(ticker: str = None, kind: str = None, limit: int = 5):
    clauses, params = [], []
    if ticker:
        clauses.append("ticker=?")
        params.append(ticker.upper())
    if kind:
        clauses.append("kind=?")
        params.append(kind)
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    con = sqlite3.connect(DB_PATH)
    try:
        cur = con.cursor()
        cur.execute(f"""SELECT ts, kind, ticker, raw_json, score, confidence, direction, verdict, summary
                        FROM ai_decisions {where} ORDER BY ts DESC LIMIT ?""", params + [int(limit)])
        rows = []
        for ts, kind, ticker, raw_json, score, confidence, direction, verdict, summary in cur.fetchall():
            try:
                raw = json.loads(raw_json) if raw_json else {}
            except Exception:
                raw = {}
            rows.append({"ts": ts, "kind": kind, "ticker": ticker, "raw": raw,
                         "score": score, "confidence": confidence, "direction": direction,
                         "verdict": verdict, "summary": summary})
        return rows
    finally:
        con.close()
