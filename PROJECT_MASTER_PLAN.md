# 📘 EGXEYE PROJECT MASTER PLAN & ARCHITECTURE

**Date Updated:** 2026-05-21
**Purpose:** This document preserves the high-level architecture, recent AI integrations, and future roadmap of the EGXEYE Telegram Trading Bot.

---

## 🏗️ 1. System Architecture (The 5 Pillars)

### Pillar A: Core & Setup (The Foundation)
*   `config.py`: Central nervous system. Reads all `.env` variables (API keys, AI settings, alert limits, Groq/Gemini configurations).
*   `db.py`: Connects to SQLite. Handles versioned migrations (v1-v6), caches API data to prevent rate limits, and saves AI decision history.
*   `runtime.py`: Keeps track of background threads (alert loop) and bot uptime.
*   `playwright_manager.py`: Manages the background headless browser to bypass anti-bot protections.

### Pillar B: Data Fetching (The Scrapers)
*   `market.py`: Pulls live stock prices and technical indicators (RSI, Trend, Volume) from EGXPilot.
*   `news.py`: Scrapes headlines and full Arabic articles from *Mubasher* and *ArabFinance*.
*   `charts.py`: Takes physical TradingView screenshots via Playwright.

### Pillar C: Artificial Intelligence (The Brain)
*   `ai_client.py`: The gatekeeper. Enforces Groq budget limits (max 30 calls/hr, 200/day). Routes heavy tasks to Gemini and fast tasks to Groq.
*   `alerts.py`: Background loop. Scans news, asks AI if it's a material event (dividends, M&A), and triggers Telegram alerts.
*   `youtube.py` & `hivemind.py`: Extracts hidden Arabic transcripts from YouTube videos using `youtube-transcript-api` and `ytInitialData` regex parsing (bypassing YouTube's anti-bot blocks).

### Pillar D: Portfolio & Users (The Ledger)
*   `portfolio.py`: The paper-trading engine. Tracks `/buy`, `/sell`, average costs, realized/unrealized PNL, and the user's `/watch` list.

### Pillar E: Telegram Interface (The UI)
*   `main.py`: The front door. Receives `/commands` and routes them.
*   `telegram_client.py`: Safely sends messages, splits long texts to bypass Telegram limits, and gracefully falls back to plain-text if HTML tags break.
*   `status.py`: Generates the `/status` report (uptime, DB health, AI budget used).

---

## 🚀 2. What We Implemented Recently (The AI Upgrade)

1. **Multi-Key & Multi-Model Architecture:**
   - Switched from a single `GROQ_API_KEY` to `GROQ_API_KEYS` (comma-separated) to support round-robin key rotation and prevent rate-limit crashes.
   - Added **Gemini 1.5 Flash** (`GEMINI_API_KEY`) to handle massive context windows (like 40-minute YouTube transcripts). Llama/Groq is kept for fast, cheap background 24/7 scanning.

2. **YouTube & Hivemind Integration:**
   - Built the `/yt [URL]` command. The bot grabs the transcript, feeds it to Gemini, and extracts:
     - Market summary.
     - Specific EGX stocks mentioned.
     - Analyst sentiment (Bullish/Bearish/Neutral) and price targets.
   - Upgraded the `/eagle TICKER` command to include **Hivemind**: It secretly searches YouTube for recent analysis of the ticker, and checks trusted channels (e.g., *Faisal Brokerage*, *Ostoul Capital*). It merges this YouTube transcript data with the charts and news before giving a final AI verdict.

3. **Robust AI Fallbacks:**
   - Added `extract_json_object()` to forcibly extract valid JSON even if the AI hallucinates markdown or conversational text.
   - Added local, conservative technical-score fallbacks in case the Groq/Gemini APIs go down or limits are reached.

---

## 🎯 3. Future Roadmap (The Kanban Board)

### 🔴 URGENT (Next Steps)
- [ ] **Migrate Flat Files to SQLite:** Move `trades.txt` and `watchlist.txt` into `db.py`. Flat files are prone to race conditions and corruption. We need actual relational data for the user portfolio.

### 🟡 HIGH PRIORITY
- [ ] **Interactive Telegram UI:** Replace typed commands with Telegram Inline Keyboards. For example, when an AI alert fires, add clickable `[ Buy ]` and `[ Add to Watchlist ]` buttons under the message.
- [ ] **Scraper Health Alerts:** Add a daily background task to verify ArabFinance/Mubasher HTML structures haven't changed. Alert the admin if the scrapers start returning empty text.

### 🟢 ENHANCEMENTS (V2 Ideas)
- [ ] **Fundamental Data Integration:** Scrape P/E ratios, Fair Value, and Debt metrics (from TradingView Financials or SimplyWall.st) to feed into the AI Eagle prompt alongside the technical data.
- [ ] **Multi-User Support:** Upgrade the database schema to map portfolios and watchlists to specific `chat_id`s, allowing group chats or multiple friends to use the bot simultaneously with isolated accounts.

---

## 📅 4. V3 Sprint Planning (Future Backlog)

### 🔴 High Priority Hotfixes & Touches
- [ ] **Fix `main.py` Import:** The `/alerts` command threw `NameError: name 'runtime' is not defined`. Ensure `import runtime` is explicitly included at the top of `main.py` so thread state can be tracked.
- [ ] **Add Video Timestamp Context to YouTube Analysis:** When passing the transcript to Gemini, include the video's upload date/time. A price target given 6 months ago is dangerously misleading compared to a price target given yesterday. Gemini needs to know *when* the analyst spoke.

### 🟡 UX & UI Upgrades
- [ ] **Inline Telegram Buttons:** Upgrade from static text to interactive buttons. When `/OBRI` is generated, include clickable buttons underneath: `[ Buy ]`, `[ Sell ]`, `[ Watch ]`, `[ Chart ]`.
- [ ] **Automated Daily YouTube Digest:** Add a scheduled Cron job (e.g., 5:00 PM post-market) that loops through trusted channels' RSS feeds, pulls all daily videos, runs them through Gemini, and sends a single, massive "Daily Analyst Digest" to the chat without needing a manual `/yt` command.

### 🟢 Data Deepening
- [ ] **Financials Extractor:** Scrape fundamental data (P/E, Book Value, Debt-to-Equity, Fair Value) directly from TradingView or SimplyWall.st to inject true valuation metrics into the Eagle AI Screener prompt.
- [ ] **Advanced Calendar Logic:** Stop scraping ArabFinance dynamically. Build an offline scraper that pulls the *entire year's* corporate calendar into the SQLite database at midnight. When a user calls `/week` or `/today`, it queries the local database in 0.01 seconds.
