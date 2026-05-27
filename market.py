# GLOBALS: egx_stock, egx_analysis, egx_stocks_all, get_last_price, _get_stocks_array
from utils import http_get, to_float, to_int
from utils import AR_STATS_MAP
from config import log, EAGLE_MIN_VOLUME, EAGLE_W_VOLUME, EAGLE_W_TREND, EAGLE_W_CHANGE, EAGLE_W_RSI


def egx_stock(symbol: str):
    r = http_get(f"https://www.egxpilot.com/api/stocks/{symbol}", timeout=25, tries=3)
    return r.json()


def egx_analysis(symbol: str):
    r = http_get(f"https://www.egxpilot.com/api/stockanalysis/{symbol}", timeout=25, tries=2)
    return r.json()


def egx_stocks_all():
    r = http_get("https://www.egxpilot.com/api/stocks/all", timeout=45, tries=3)
    return r.json()


def _get_stocks_array():
    payload = egx_stocks_all()
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        return payload.get("data") or payload.get("stocks") or payload.get("result") or []
    return []


def get_last_price(stock_obj: dict):
    for k in ("LastPrice","BidPrice","PrevClose"):
        v = to_float(stock_obj.get(k))
        if v is not None and v > 0:
            return v
    return None


def norm_sig(s):
    s = (s or "").strip().lower()
    if "strong buy" in s: return "STRONG_BUY"
    if s == "buy": return "BUY"
    if "strong sell" in s: return "STRONG_SELL"
    if s == "sell": return "SELL"
    if s == "neutral": return "NEUTRAL"
    return s.upper() if s else "N/A"


def trend_from_daily_weekly(daily, weekly):
    d, w = norm_sig(daily), norm_sig(weekly)
    if d in ("BUY","STRONG_BUY") and w in ("BUY","STRONG_BUY"): return "BULLISH"
    if d in ("SELL","STRONG_SELL") and w in ("SELL","STRONG_SELL"): return "BEARISH"
    return "MIXED"


def compact_ticker_caption(symbol: str):
    from utils import esc
    s = egx_stock(symbol).get("stock", {})
    name = s.get("StockName","")
    price = get_last_price(s)
    chg = s.get("DailyChange","N/A")
    vol = s.get("Volume","N/A")
    return f"<b>{esc(symbol)}</b> — {esc(name)}\nPrice: {('N/A' if price is None else f'{price:.2f}')} | Chg: {esc(chg)}% | Vol: {esc(vol)}"


def format_ticker(symbol: str):
    from utils import esc, fmt1
    from portfolio import compute_positions, parse_trades, est_fee
    from db import profile_cache_get
    from events import load_company_aliases, find_ticker_for_company
    from db import cache_get
    from datetime import datetime

    sp = egx_stock(symbol)
    try:
        ap = egx_analysis(symbol)
    except:
        ap = {}
    s = sp.get("stock", {})
    name = s.get("StockName","")
    price = get_last_price(s)
    change = s.get("DailyChange","N/A")
    vol = s.get("Volume","N/A")
    arrow = "⚪"
    try:
        arrow = "🟢" if float(change) >= 0 else "🔴"
    except:
        pass
    fiveh, daily, weekly, monthly = s.get("FiveHours","N/A"), s.get("Daily","N/A"), s.get("Weekly","N/A"), s.get("Monthly","N/A")
    trend = trend_from_daily_weekly(daily, weekly)
    rsi = fmt1(s.get("RSI14", s.get("RSI")))
    adx = fmt1(s.get("ADX14"))
    macd_hist = fmt1(s.get("MACDHist"))
    sma20 = fmt1(s.get("SMA20"))
    sma50 = fmt1(s.get("SMA50"))
    
    indicators = f"RSI:{esc(rsi)} ADX:{esc(adx)}"
    if macd_hist != "N/A": indicators += f" MACD:{esc(macd_hist)}"
    if sma20 != "N/A": indicators += f" SMA20:{esc(sma20)}"
    if sma50 != "N/A": indicators += f" SMA50:{esc(sma50)}"
    
    pos, realized, _ = compute_positions(parse_trades())
    pos_block = ""
    if symbol.upper() in pos and price is not None:
        q = pos[symbol.upper()]["qty"]
        avg_cost = pos[symbol.upper()]["avg_cost"]
        cost_basis = q * avg_cost
        value = q * price
        sell_fee = est_fee(value)
        unr = (value - sell_fee) - cost_basis
        unr_pct = (unr / cost_basis * 100) if cost_basis > 0 else 0.0
        icon = "🟢" if unr >= 0 else "🔴"
        pos_block = (
            "\n👤 <b>My Position</b>\n"
            f"• Qty: {q:g} | AvgCost: {avg_cost:.4f} | Cost: {cost_basis:,.2f}\n"
            f"• Unrealized: {icon} {unr:,.2f} ({unr_pct:+.2f}%)\n"
            f"• Realized: {realized.get(symbol.upper(),0.0):,.2f}\n"
        )


    # Technical stats natively from EGXPilot
    tech_lines = []
    pe = s.get("PE")
    eps = s.get("EPS")
    mcap = s.get("MarketCap")
    yld = s.get("Yield")
    if mcap: tech_lines.append(f"• Market Cap: {mcap:,.0f}" if isinstance(mcap, (int, float)) else f"• Market Cap: {mcap}")
    if pe: tech_lines.append(f"• P/E: {pe}")
    if eps: tech_lines.append(f"• EPS: {eps}")
    if yld: tech_lines.append(f"• Yield: {yld}")
    
    tech_block = "\n<b>⚙️ Tech Stats</b>\n" + "\n".join(tech_lines) + "\n" if tech_lines else ""

    cached = profile_cache_get(symbol)
    profile_block = ""
    if cached and cached.get("stats"):
        st = cached["stats"]
        lines = []
        for ar_key, value in st.items():
            eng_key = AR_STATS_MAP.get(ar_key, ar_key)
            # Skip Market Cap if EGXPilot already gave it to us
            if eng_key == "Market Cap" and mcap:
                continue
            lines.append(f"• {eng_key}: {value}")
        if lines:
            profile_block = "\n<b>📌 Profile (ArabFinance)</b>\n" + "\n".join(map(esc, lines)) + "\n" 

    scenario = ap.get("tradingScenario") or {}

    entry_zone = scenario.get("entryZone") or []
    entry_txt = "N/A"
    if isinstance(entry_zone, list) and len(entry_zone) >= 2:
        try:
            entry_txt = f"{float(entry_zone[0]):.2f} – {float(entry_zone[1]):.2f}"
        except:
            pass
            
    r_sup1, r_sup2 = s.get("PivotS1",""), s.get("PivotS2","")
    r_res1, r_res2 = s.get("PivotR1",""), s.get("PivotR2","")
    
    levels_block = ""
    if r_sup1 or r_res1:
        levels_block += f"🎯 <b>Support / Resistance</b>\n"
        levels_block += f"  S1: {esc(fmt1(r_sup1))}  |  R1: {esc(fmt1(r_res1))}\n"
        if r_sup2 and r_res2 and r_sup2.strip() and r_res2.strip():
            levels_block += f"  S2: {esc(fmt1(r_sup2))}  |  R2: {esc(fmt1(r_res2))}\n"


    out = (
        f"<b>📊 {esc(symbol)} — {esc(name)}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{arrow} <b>Price:</b> {('N/A' if price is None else f'{price:.2f}')} | <b>Change:</b> {esc(change)}%\n"
        f"📦 <b>Volume:</b> {esc(vol)}\n"
        f"{pos_block}\n"
        f"🧠 <b>Signals</b> 5H:{esc(fiveh)} | D:{esc(daily)} | W:{esc(weekly)} | M:{esc(monthly)}\n"
        f"🧭 <b>Trend:</b> {esc(trend)}\n"
        f"📟 <b>Indicators</b> {indicators}\n\n"
        f"{levels_block}"
        f"{tech_block}"
        f"{profile_block}\n"
        f"🎯 <b>Plan</b> Entry: {esc(entry_txt)}\n"
    )
    
    try:
        events = cache_get("calendar_events_full")
        if events:
            aliases_map = load_company_aliases()
            today = datetime.now().day
            upcoming = []
            for event in events:
                if event['date'] >= today:
                    ticker = find_ticker_for_company(event['company'], aliases_map)
                    if ticker and ticker.upper() == symbol.upper():
                        upcoming.append(event)
            
            if upcoming:
                out += "\n📅 <b>Upcoming Events</b>\n"
                for e in upcoming[:3]:
                    out += f"  • Day {e['date']}: {esc(e['event_name'])}\n"
    except Exception as e:
        pass

    return out


def top_bottom(chat_id: int, n: int, losers: bool):
    from config import TOP_MIN_VOLUME
    from telegram_client import tg_send
    from utils import esc

    arr = _get_stocks_array()
    if not arr:
        tg_send(chat_id, "Unexpected /api/stocks/all response.")
        return
    kept = []
    for it in arr:
        s = it.get("stock", it) if isinstance(it, dict) else None
        if not isinstance(s, dict):
            continue
        sym = s.get("Symbol")
        if not sym:
            continue
        chg = to_float(s.get("DailyChange"))
        if chg is None:
            last, prev = to_float(s.get("LastPrice")), to_float(s.get("PrevClose"))
            if last is not None and prev is not None and prev > 0:
                chg = ((last - prev) / prev) * 100
        vol = to_int(s.get("Volume"))
        if chg is not None and (vol is None or vol >= TOP_MIN_VOLUME):
            kept.append((chg, sym, s.get("StockName",""), s.get("LastPrice"), vol or 0))
    kept.sort(key=lambda x: x[0], reverse=not losers)
    shown = kept[:n]
    label = "Losers" if losers else "Gainers"
    lines = [f"<b>Top Daily {label}</b>", f"<i>MinVol:</i> {TOP_MIN_VOLUME:,} | <i>Showing:</i> {n}"]
    if not shown:
        lines.append("(no results - volume filter may be strict)")
    else:
        for chg, sym, name, last, vol in shown:
            lines.append(f"{'🔴' if chg < 0 else '🟢'} <b>{esc(sym)}</b> {chg:.2f}% | {esc(last)} | Vol {vol:,} | {esc(name)}")
    tg_send(chat_id, "\n".join(lines))


def build_universe_from_volume(max_tickers: int):
    import json

    # Load verified symbols
    try:
        with open('aliases.json', 'r', encoding='utf-8') as f:
            aliases = json.load(f)
        verified_symbols = list(aliases.keys())
    except:
        verified_symbols = ["ETEL", "COMI", "SWDY", "TMGH"]  # fallback

    # Get volume data for verified symbols only
    arr = _get_stocks_array()
    uni = []
    for it in arr:
        s = it.get("stock", it) if isinstance(it, dict) else None
        if isinstance(s, dict):
            symbol = s.get("Symbol")
            if symbol and symbol in verified_symbols:
                uni.append((to_int(s.get("Volume")) or 0, symbol))

    uni.sort(key=lambda x: x[0], reverse=True)
    return [sym for _, sym in uni[:max_tickers]]


# =======================
# EAGLE SCANNER — multi-factor momentum screener
# =======================

def _eagle_score_stock(it: dict) -> tuple:
    """Score a single stock. Returns (score, sym, name, price, chg, vol, trend, rsi_val)."""
    s = it.get("stock", it) if isinstance(it, dict) else None
    if not isinstance(s, dict):
        return (-1000, "", "", 0, 0, 0, "", 0)

    sym = s.get("Symbol", "")
    if not sym:
        return (-1000, "", "", 0, 0, 0, "", 0)

    vol = to_int(s.get("Volume")) or 0
    if vol < EAGLE_MIN_VOLUME:
        return (-1000, "", "", 0, 0, 0, "", 0)

    price = to_float(s.get("LastPrice")) or 0
    chg = to_float(s.get("DailyChange"))
    if chg is None:
        last, prev = to_float(s.get("LastPrice")), to_float(s.get("PrevClose"))
        chg = ((last - prev) / prev * 100) if (last and prev and prev > 0) else 0
    chg = chg or 0

    daily = s.get("Daily", "")
    weekly = s.get("Weekly", "")
    trend = trend_from_daily_weekly(daily, weekly)

    rsi_raw = s.get("RSI14", s.get("RSI"))
    rsi_val = to_float(rsi_raw) or 50

    name = s.get("StockName", "")

    # Score components (0–1 normalized)
    # Volume: log-scale, capped
    vol_score = min(1.0, (vol ** 0.35) / (5_000_000 ** 0.35))

    # Trend: BULLISH=1.0, MIXED=0.5, BEARISH=0.0
    trend_score = 1.0 if trend == "BULLISH" else (0.5 if trend == "MIXED" else 0.0)

    # Change: cap at ±10%
    change_score = max(0.0, min(1.0, (chg + 10) / 20))  # -10%→0, +10%→1

    # RSI: ideal zone 35–75, penalize extremes
    if 35 <= rsi_val <= 75:
        rsi_score = 1.0 - abs(rsi_val - 55) / 20  # best at 55
    else:
        rsi_score = max(0.0, 0.3 - abs(rsi_val - 50) / 100)

    score = (
        EAGLE_W_VOLUME * vol_score +
        EAGLE_W_TREND * trend_score +
        EAGLE_W_CHANGE * change_score +
        EAGLE_W_RSI * rsi_score
    )

    return (round(score, 4), sym, name, price, round(chg, 2), vol, trend, round(rsi_val, 1))


def cmd_eagle(chat_id: int, n: int):
    from telegram_client import tg_send
    from utils import esc
    from config import EAGLE_STAGE_A_CANDIDATES

    try:
        arr = _get_stocks_array()
        if not arr:
            tg_send(chat_id, "Unable to fetch stock data for Eagle scan.")
            return

        # Score all candidates (limited pool for speed)
        candidates = arr[:EAGLE_STAGE_A_CANDIDATES]
        scored = []
        for it in candidates:
            result = _eagle_score_stock(it)
            if result[0] > -999:
                scored.append(result)

        scored.sort(key=lambda x: x[0], reverse=True)
        top = scored[:n]

        if not top:
            tg_send(chat_id, "No stocks met Eagle criteria. Try lowering min volume.")
            return

        lines = [f"<b>🦅 Eagle Scan — Top {len(top)} Momentum Picks</b>"]
        lines.append(f"<i>MinVol:</i> {EAGLE_MIN_VOLUME:,} | <i>Weights:</i> Vol:{EAGLE_W_VOLUME} Trend:{EAGLE_W_TREND} Chg:{EAGLE_W_CHANGE} RSI:{EAGLE_W_RSI}")

        for i, (score, sym, name, price, chg, vol, trend, rsi_val) in enumerate(top, 1):
            icon = "🟢" if chg >= 0 else "🔴"
            trend_icon = "📈" if trend == "BULLISH" else ("📉" if trend == "BEARISH" else "📊")
            lines.append(
                f"\n{i}. <b>{esc(sym)}</b> — Score: {score:.3f} {icon}\n"
                f"   {esc(name)}\n"
                f"   💰 {price:.2f} | Chg: {chg:+.2f}% | Vol: {vol:,}\n"
                f"   {trend_icon} Trend: {trend} | RSI: {rsi_val}"
            )

        tg_send(chat_id, "\n".join(lines))
        log.info(f"Eagle scan returned {len(top)} picks")

    except Exception as e:
        log.error(f"Eagle scan error: {e}")
        tg_send(chat_id, f"Eagle scan error: {esc(e)}")
# =======================
# AI EAGLE SCANNER — rule-based shortlist + Gemini/Groq ranking
# =======================

_AI_EAGLE_FALLBACK = {"picks": [], "market_note_ar": "", "method_note": "fallback"}

def _validate_ai_eagle_result(obj: dict, allowed_symbols: set, max_picks: int) -> dict:
    out = dict(_AI_EAGLE_FALLBACK)
    if isinstance(obj, dict):
        out.update(obj)
    picks = out.get("picks") if isinstance(out.get("picks"), list) else []
    clean = []
    seen = set()
    for item in picks:
        if not isinstance(item, dict):
            continue
        sym = str(item.get("symbol") or "").upper().strip()
        if not sym or sym not in allowed_symbols or sym in seen:
            continue
        try:
            score = int(item.get("score", 0))
        except Exception:
            score = 0
        score = max(0, min(100, score))
        direction = str(item.get("direction") or "neutral").lower()
        if direction not in {"bullish", "bearish", "neutral"}:
            direction = "neutral"
        clean.append({
            "rank": len(clean) + 1,
            "symbol": sym,
            "score": score,
            "direction": direction,
            "confidence": max(0, min(100, int(item.get("confidence") or score or 55))),
            "setup": str(item.get("setup") or "watch candidate")[:80],
            "reason_ar": str(item.get("reason_ar") or "")[:500],
            "reason_en": str(item.get("reason_en") or "")[:300],
            "risk_ar": str(item.get("risk_ar") or "")[:300],
            "watch_level_ar": str(item.get("watch_level_ar") or "")[:250],
        })
        seen.add(sym)
        if len(clean) >= max_picks:
            break
    out["picks"] = clean
    return out

def _short_num(v):
    try:
        if v is None or v == "":
            return None
        n = float(str(v).replace(",", ""))
        if abs(n) >= 1_000_000_000:
            return f"{n/1_000_000_000:.2f}B"
        if abs(n) >= 1_000_000:
            return f"{n/1_000_000:.2f}M"
        if abs(n) >= 1_000:
            return f"{n/1_000:.1f}K"
        return round(n, 4)
    except Exception:
        return v

def _clip_text(value, limit: int = 1200) -> str:
    text = str(value or "")
    return text if len(text) <= limit else text[:limit] + "…"

def _clip_json(obj, limit: int = 5000) -> str:
    import json
    try:
        raw = json.dumps(obj, ensure_ascii=False, default=str)
    except Exception:
        raw = str(obj)
    return _clip_text(raw, limit)

def _ai_eagle_prompt(candidates: list, n: int) -> str:
    import json
    compact = []
    for c in candidates[:max(n, 8)]:
        compact.append({
            "symbol": c.get("symbol"),
            "name": _clip_text(c.get("company_name"), 45),
            "price": c.get("price"),
            "chg": c.get("daily_change_pct"),
            "vol": _short_num(c.get("volume")),
            "trend": c.get("trend"),
            "rsi": c.get("rsi"),
            "adx": c.get("adx"),
            "d": c.get("signal_daily"),
            "w": c.get("signal_weekly"),
            "m": c.get("signal_monthly"),
            "rule": c.get("rule_eagle_score"),
            "held": c.get("held_qty"),
            "wl": c.get("in_watchlist"),
            "news": [_clip_text(h.get("title"), 90) for h in (c.get("recent_headlines") or [])[:1]],
        })
    data = json.dumps(compact, ensure_ascii=False, separators=(",", ":"))
    return f"""
Return ONLY valid JSON object.
Rank these EGX watch candidates. Not financial advice.
Prefer aligned D/W/M trend, good liquidity, RSI not overheated, positive/steady change, useful news.
Penalize RSI>80, bearish signals, weak/red move, vague/no news. Use only supplied data.
Output at most {n} picks from supplied symbols only. Keep Arabic fields short and professional.

CANDIDATES={data}

JSON schema:
{{"market_note_ar":"short Arabic note","picks":[{{"rank":1,"symbol":"XXX","score":0,"direction":"bullish|bearish|neutral","confidence":0,"setup":"short setup","reason_ar":"specific Arabic reason","reason_en":"short English","risk_ar":"main risk","watch_level_ar":"available level or unavailable"}}]}}
""".strip()

def _build_ai_eagle_candidates(limit: int):
    from portfolio import compute_positions, parse_trades, load_watchlist
    from news import news_for_ticker_companyfeed

    arr = _get_detailed_stock_pool()
    scored = []
    for it in arr:
        result = _eagle_score_stock(it)
        if result[0] > -999:
            scored.append((result, it.get("stock", it) if isinstance(it, dict) else {}))
    scored.sort(key=lambda x: x[0][0], reverse=True)

    pos, _, _ = compute_positions(parse_trades())
    watchlist = set(load_watchlist())
    candidates = []

    for result, stock in scored[:limit]:
        score, sym, name, price, chg, vol, trend, rsi_val = result
        headlines = []
        try:
            for date_txt, title, link in news_for_ticker_companyfeed(sym, limit=1, pages=1):
                headlines.append({"date": date_txt, "title": _clip_text(title, 120)})
        except Exception as e:
            log.debug("AI Eagle news fetch failed for %s: %s", sym, e)

        candidates.append({
            "symbol": sym,
            "company_name": name,
            "price": price,
            "daily_change_pct": chg,
            "volume": vol,
            "trend": trend,
            "rsi": rsi_val,
            "adx": stock.get("ADX14", "N/A"),
            "signal_5h": stock.get("FiveHours", "N/A"),
            "signal_daily": stock.get("Daily", "N/A"),
            "signal_weekly": stock.get("Weekly", "N/A"),
            "signal_monthly": stock.get("Monthly", "N/A"),
            "rule_eagle_score": score,
            "held_qty": pos.get(sym, {}).get("qty", 0.0),
            "in_watchlist": sym in watchlist,
            "recent_headlines": headlines,
        })
    return candidates

def _local_scan_reason(c: dict) -> str:
    bits = [f"الاتجاه {c.get('trend')}", f"RSI {c.get('rsi')}", f"السيولة {_short_num(c.get('volume'))}"]
    chg = to_float(c.get("daily_change_pct"))
    if chg is not None:
        bits.append(f"التغير اليومي {chg:+.2f}%")
    rule = c.get("rule_eagle_score")
    if rule is not None:
        bits.append(f"نقاط Eagle {rule}")
    return "، ".join(bits) + "."

def _local_scan_risk(c: dict) -> str:
    risks = []
    rsi = to_float(c.get("rsi"))
    chg = to_float(c.get("daily_change_pct"))
    if rsi is not None and rsi >= 75:
        risks.append("RSI مرتفع وقد يزيد احتمال جني أرباح")
    if chg is not None and chg < 0:
        risks.append("السهم أحمر اليوم رغم قوة الاتجاه")
    if c.get("trend") != "BULLISH":
        risks.append("الاتجاه غير متفق بالكامل عبر الأطر الزمنية")
    return "؛ ".join(risks) if risks else "راقب تغير السيولة وكسر مستويات الدعم/المقاومة."

def _local_scan_watch(c: dict) -> str:
    r1 = c.get("pivot_r1")
    s1 = c.get("pivot_s1")
    pivot = c.get("pivot")
    if r1 or s1 or pivot:
        return f"Pivot {pivot or 'N/A'} | R1 {r1 or 'N/A'} | S1 {s1 or 'N/A'}"
    return "راقب اختراق آخر مقاومة أو كسر دعم اليوم مع حجم تداول واضح."

def _generic_ai_text(text: str) -> bool:
    t = (text or "").strip()
    if len(t) < 18:
        return True
    generic_phrases = (
        "توقعات إيجابية", "توقعات سلبية", "توقعات متوسطة", "الضغوط الاقتصادية",
        "متاح", "غير متاح", "الخطر الرئيسي هو انخفاض السعر", "مخاطر عالية بسبب التقلبات"
    )
    return any(t == p or t.startswith(p) for p in generic_phrases)

def _polish_scan_pick(pick: dict, candidate: dict) -> dict:
    if not candidate:
        return pick
    if _generic_ai_text(pick.get("reason_ar")):
        pick["reason_ar"] = _local_scan_reason(candidate)
    if _generic_ai_text(pick.get("risk_ar")):
        pick["risk_ar"] = _local_scan_risk(candidate)
    if _generic_ai_text(pick.get("watch_level_ar")):
        pick["watch_level_ar"] = _local_scan_watch(candidate)
    return pick

def _candidate_local_score(c: dict) -> int:
    rule = to_float(c.get("rule_eagle_score")) or 0
    score = int(max(0, min(100, round(rule * 100))))
    rsi = to_float(c.get("rsi"))
    chg = to_float(c.get("daily_change_pct"))
    trend = c.get("trend")
    if rsi is not None and rsi >= 80:
        score -= min(20, int((rsi - 80) * 1.5 + 8))
    if rsi is not None and rsi <= 30:
        score -= 12
    if chg is not None and chg < 0:
        score -= min(10, int(abs(chg) * 2.5))
    if trend == "MIXED":
        score -= 6
    elif trend == "BEARISH":
        score -= 18
    return max(0, min(100, score))

def _candidate_direction(c: dict) -> str:
    local = _candidate_local_score(c)
    chg = to_float(c.get("daily_change_pct")) or 0
    trend = c.get("trend")
    if local >= 68 and trend == "BULLISH":
        return "bullish"
    if local <= 45 or trend == "BEARISH":
        return "bearish"
    if chg < -2.5 and trend != "BULLISH":
        return "bearish"
    return "neutral"

def _local_scan_pick_from_candidate(c: dict, rank: int) -> dict:
    local = _candidate_local_score(c)
    direction = _candidate_direction(c)
    rsi = to_float(c.get("rsi"))
    chg = to_float(c.get("daily_change_pct"))
    if direction == "bullish":
        setup = "زخم مراقبة مع سيولة واتجاه داعم"
    elif direction == "bearish":
        setup = "مخاطر فنية مرتفعة، يحتاج تأكيد قبل المتابعة"
    else:
        setup = "مرشح مراقبة محايد يحتاج تأكيد"
    return {
        "rank": rank,
        "symbol": c.get("symbol"),
        "score": local,
        "direction": direction,
        "confidence": max(45, min(85, local - 5 if local > 55 else local + 5)),
        "setup": setup,
        "reason_ar": _local_scan_reason(c),
        "reason_en": "Local fallback ranking from Eagle score, trend, RSI, change and liquidity.",
        "risk_ar": _local_scan_risk(c),
        "watch_level_ar": _local_scan_watch(c),
        "_local_fallback": True,
    }

def _local_ai_scan_result(candidates: list, n: int, reason: str = "") -> dict:
    ranked = sorted(candidates, key=_candidate_local_score, reverse=True)[:n]
    picks = [_local_scan_pick_from_candidate(c, i + 1) for i, c in enumerate(ranked)]
    note = "تم استخدام ترتيب محلي محافظ لأن Groq/Gemini لم يرجع ترتيباً صالحاً."
    if reason:
        note += f" السبب: {reason}"
    return {"market_note_ar": note, "picks": picks, "_local_fallback": True}

def _hybridize_scan_picks(picks: list, by_sym: dict, n: int) -> list:
    out = []
    for pick in picks:
        c = by_sym.get(pick.get("symbol"), {})
        pick = _polish_scan_pick(pick, c)
        local = _candidate_local_score(c) if c else int(pick.get("score") or 0)
        ai = int(pick.get("score") or local)
        direction = pick.get("direction") or _candidate_direction(c)
        hybrid = round(0.60 * ai + 0.40 * local)
        if direction == "bearish":
            hybrid = min(hybrid, 60)
        rsi = to_float(c.get("rsi")) if c else None
        if rsi is not None and rsi >= 82:
            hybrid = min(hybrid, 72)
            pick["risk_ar"] = (pick.get("risk_ar") or "") + "؛ RSI مرتفع جداً وقد يسبق جني أرباح."
        pick["score"] = max(0, min(100, int(hybrid)))
        pick["confidence"] = max(40, min(95, int(pick.get("confidence") or pick["score"])))
        pick["_local_score"] = local
        out.append(pick)
    out.sort(key=lambda x: x.get("score", 0), reverse=True)
    for i, p in enumerate(out[:n], 1):
        p["rank"] = i
    return out[:n]

def cmd_eagle_ai(chat_id: int, n: int):
    from ai_client import call_groq_json, call_gemini_json
    from telegram_client import tg_send
    from utils import esc
    from config import GEMINI_API_KEY

    if not AI_EAGLE_ENABLED:
        tg_send(chat_id, "AI Eagle is disabled. Set AI_EAGLE_ENABLED=true in .env to enable it.")
        return

    try:
        n = max(1, min(int(n), 15))
        candidate_limit = max(n, min(AI_EAGLE_MAX_CANDIDATES, 12))
        candidates = _build_ai_eagle_candidates(candidate_limit)
        if not candidates:
            tg_send(chat_id, "No Eagle AI candidates available. Showing rule-based Eagle scan instead.")
            cmd_eagle(chat_id, n)
            return

        prompt = _ai_eagle_prompt(candidates, n)
        import hashlib
        input_hash = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        cached_decision = None
        try:
            from db import ai_decision_get_by_hash
            cached_decision = ai_decision_get_by_hash(input_hash, max_age_sec=_decision_cache_ttl())
        except Exception as e:
            log.debug("AI Eagle decision cache read failed: %s", e)

        if cached_decision:
            raw = cached_decision["raw"]
            cache_note = " | cached AI"
        else:
            if GEMINI_API_KEY:
                raw = call_gemini_json(
                    prompt,
                    fallback=dict(_AI_EAGLE_FALLBACK),
                    purpose="eagle_ai_gemini",
                )
                cache_note = " | Gemini"
            else:
                raw = call_groq_json(
                    prompt,
                    model=MODEL_FAST,
                    max_tokens=700,
                    temperature=0.15,
                    fallback=dict(_AI_EAGLE_FALLBACK),
                    purpose="eagle_ai",
                )
                cache_note = " | Groq"
                
            try:
                from db import ai_decision_add
                ai_decision_add("eagle_scan", "", input_hash, MODEL_FAST, "eagle_scan_v2", raw,
                                score=None, confidence=None, direction=None, verdict=None,
                                summary=str(raw.get("market_note_ar") or "")[:500])
            except Exception as e:
                log.debug("AI Eagle decision cache write failed: %s", e)

        allowed = {c["symbol"] for c in candidates}
        result = _validate_ai_eagle_result(raw, allowed, n)
        picks = result.get("picks", [])
        reason = raw.get("_error") or ("Groq budget skipped" if raw.get("_budget_skipped") else "")
        if not picks:
            result = _local_ai_scan_result(candidates, n, reason or "AI returned no valid picks")
            picks = result.get("picks", [])

        by_sym = {c["symbol"]: c for c in candidates}
        picks = _hybridize_scan_picks(picks, by_sym, n)
        lines = [f"<b>🦅🤖 AI Eagle — Top {len(picks)} Watch Candidates</b>"]
        note = result.get("market_note_ar")
        if note:
            lines.append(f"<i>{esc(note)}</i>")
        lines.append(f"<i>Shortlist:</i> {len(candidates)} stocks{cache_note} | <i>Not financial advice</i>")

        for pick in picks:
            c = by_sym.get(pick["symbol"], {})
            icon = "🟢" if pick["direction"] == "bullish" else ("🔴" if pick["direction"] == "bearish" else "⚪")
            held = c.get("held_qty") or 0
            held_txt = f" | Held: {held:g}" if held else ""
            lines.append(
                f"\n{pick['rank']}. {icon} <b>{esc(pick['symbol'])}</b> — AI {pick['score']}/100 | Conf {pick['confidence']}\n"
                f"   Price {esc(c.get('price'))} | Chg {esc(c.get('daily_change_pct'))}% | Vol {esc(c.get('volume'))}{held_txt}\n"
                f"   Trend {esc(c.get('trend'))} | RSI {esc(c.get('rsi'))} | Rule {esc(c.get('rule_eagle_score'))} | Local {esc(pick.get('_local_score'))}\n"
                f"   <b>Setup:</b> {esc(pick['setup'])}\n"
                f"   <b>Why:</b> {esc(pick['reason_ar'])}\n"
                f"   <b>Risk:</b> {esc(pick['risk_ar'])}\n"
                f"   <b>Watch:</b> {esc(pick['watch_level_ar'])}"
            )

        tg_send(chat_id, "\n".join(lines))
        log.info("AI Eagle returned %d picks from %d candidates", len(picks), len(candidates))

    except Exception as e:
        log.warning("AI Eagle error: %s", e)
        tg_send(chat_id, f"AI Eagle error: {esc(e)}")


_AI_STOCK_JUDGE_FALLBACK = {
    "symbol": "",
    "verdict": "watch",
    "direction": "neutral",
    "ai_score": 50,
    "confidence": 55,
    "time_horizon": "unclear",
    "technical_grade": "mixed",
    "news_grade": "mixed",
    "summary_ar": "",
    "technical_ar": "",
    "news_ar": "",
    "portfolio_ar": "",
    "risk_ar": "",
    "watch_levels_ar": "",
    "key_evidence": [],
    "what_would_change_mind_ar": "",
}

def _validate_ai_stock_judge(obj: dict, symbol: str) -> dict:
    out = dict(_AI_STOCK_JUDGE_FALLBACK)
    if isinstance(obj, dict):
        out.update(obj)
    out["symbol"] = symbol.upper()

    verdict = str(out.get("verdict") or "watch").lower()
    if verdict not in {"strong_watch", "watch", "neutral", "avoid", "review_later"}:
        verdict = "watch"
    out["verdict"] = verdict

    direction = str(out.get("direction") or "neutral").lower()
    if direction not in {"bullish", "bearish", "neutral"}:
        direction = "neutral"
    out["direction"] = direction

    for key, default in (("ai_score", 50), ("confidence", 55)):
        try:
            out[key] = max(0, min(100, int(out.get(key, default))))
        except Exception:
            out[key] = default

    verdict_min_score = {"strong_watch": 75, "watch": 60, "neutral": 45, "review_later": 40, "avoid": 25}
    verdict_min_conf = {"strong_watch": 65, "watch": 60, "neutral": 50, "review_later": 50, "avoid": 60}
    if out["ai_score"] <= 0:
        out["ai_score"] = verdict_min_score.get(verdict, 50)
    if out["confidence"] <= 0:
        out["confidence"] = verdict_min_conf.get(verdict, 55)
    if verdict == "strong_watch":
        out["ai_score"] = max(out["ai_score"], 75)
        out["confidence"] = max(out["confidence"], 65)
    elif verdict == "watch":
        out["ai_score"] = max(out["ai_score"], 60)
        out["confidence"] = max(out["confidence"], 55)

    horizon = str(out.get("time_horizon") or "unclear").lower()
    if horizon not in {"intraday", "short", "medium", "long", "unclear"}:
        horizon = "unclear"
    out["time_horizon"] = horizon

    evidence = out.get("key_evidence")
    if not isinstance(evidence, list):
        evidence = []
    out["key_evidence"] = [str(x)[:220] for x in evidence[:6] if str(x).strip()]

    for k in (
        "technical_grade", "news_grade", "summary_ar", "technical_ar", "news_ar",
        "portfolio_ar", "risk_ar", "watch_levels_ar", "what_would_change_mind_ar"
    ):
        out[k] = str(out.get(k) or "")[:900]
    return out

def _portfolio_context_for_symbol(symbol: str, price: float = None) -> dict:
    try:
        from portfolio import compute_positions, parse_trades, est_fee, load_watchlist
        pos, realized, sold_cost = compute_positions(parse_trades())
        sym = symbol.upper()
        p = pos.get(sym, {})
        qty = float(p.get("qty", 0.0) or 0.0)
        avg = float(p.get("avg_cost", 0.0) or 0.0)
        ctx = {
            "held_qty": qty,
            "avg_cost": avg,
            "realized_pnl": realized.get(sym, 0.0),
            "sold_cost": sold_cost.get(sym, 0.0),
            "in_watchlist": sym in set(load_watchlist()),
        }
        if qty and avg and price:
            value = qty * price
            cost = qty * avg
            ctx["unrealized_pnl_after_est_sell_fee"] = (value - est_fee(value)) - cost
            ctx["unrealized_pct"] = ctx["unrealized_pnl_after_est_sell_fee"] / cost * 100 if cost > 0 else 0
        return ctx
    except Exception as e:
        log.debug("portfolio context failed for %s: %s", symbol, e)
        return {}

def _fetch_eagle_stock_news(symbol: str):
    symbol = symbol.upper()
    news_ttl = _news_cache_ttl()
    if news_ttl > 0:
        try:
            from db import cache_get
            cached = cache_get(f"eagle:news:{symbol}")
            if cached is not None:
                return cached
        except Exception as e:
            log.debug("news cache read failed for %s: %s", symbol, e)

    from news import (
        get_mubasher_news, news_for_ticker_companyfeed, parse_arabfinance_datetime,
        mubasher_fetch_article_text, af_fetch_article_text, now_eg,
    )
    from playwright_manager import pw_manager

    items = []

    try:
        for it in get_mubasher_news(symbol, limit=AI_EAGLE_STOCK_NEWS_LIMIT):
            items.append({
                "source": "mubasher",
                "title": it.get("title", ""),
                "link": it.get("link", ""),
                "date": it.get("date_str") or (it.get("datetime").isoformat() if it.get("datetime") else ""),
                "dt": it.get("datetime") or now_eg(),
            })
    except Exception as e:
        log.debug("/eagle %s Mubasher news failed: %s", symbol, e)

    try:
        for date_txt, title, link in news_for_ticker_companyfeed(symbol, limit=AI_EAGLE_STOCK_NEWS_LIMIT, pages=2):
            dt = parse_arabfinance_datetime(date_txt) or now_eg()
            items.append({
                "source": "arabfinance",
                "title": title,
                "link": link,
                "date": date_txt,
                "dt": dt,
            })
    except Exception as e:
        log.debug("/eagle %s ArabFinance news failed: %s", symbol, e)

    try:
        from youtube import get_yt_transcript_for_ticker
        s = egx_stock(symbol)
        if isinstance(s, dict):
            s = s.get("stock", {})
        cname = s.get("StockName", "") if isinstance(s, dict) else ""
        yt_items = get_yt_transcript_for_ticker(symbol, cname, limit=1)
        for it in yt_items:
            it['dt'] = now_eg()
            items.append(it)
    except Exception as e:
        log.debug("/eagle %s YouTube transcript failed: %s", symbol, e)

    deduped = []
    seen = set()
    for item in items:
        key = item.get("link") or item.get("title")
        if key and key not in seen:
            deduped.append(item)
            seen.add(key)
    deduped.sort(key=lambda x: x.get("dt"), reverse=True)

    excerpts_added = 0
    for item in deduped:
        if excerpts_added >= AI_EAGLE_ARTICLE_EXCERPTS:
            break
        link = item.get("link")
        if not link:
            continue
        try:
            article_cache_key = f"article:{link}"
            text = None
            try:
                from db import cache_get, cache_set
                text = cache_get(article_cache_key)
            except Exception:
                text = None
            if text is None:
                if item.get("source") == "mubasher":
                    text = pw_manager.run_sync(mubasher_fetch_article_text(link), timeout=90)
                else:
                    text = pw_manager.run_sync(af_fetch_article_text(link), timeout=90)
                try:
                    from db import cache_set
                    cache_set(article_cache_key, text, AI_ARTICLE_CACHE_SEC)
                except Exception:
                    pass
            item["article_excerpt"] = _clip_text(text, 1800)
            excerpts_added += 1
        except Exception as e:
            log.debug("article excerpt failed for %s %s: %s", symbol, link, e)

    for item in deduped:
        item.pop("dt", None)
    result = deduped[:AI_EAGLE_STOCK_NEWS_LIMIT * 2]
    if news_ttl > 0:
        try:
            from db import cache_set
            cache_set(f"eagle:news:{symbol}", result, news_ttl)
        except Exception as e:
            log.debug("news cache write failed for %s: %s", symbol, e)
    return result

def _ai_stock_judge_prompt(symbol: str, stock: dict, analysis: dict, eagle_tuple: tuple, portfolio_ctx: dict, news_items: list) -> str:
    import json
    score, _, _, price, chg, vol, trend, rsi = eagle_tuple
    compact = {
        "symbol": symbol.upper(),
        "name": stock.get("StockName"),
        "price": price,
        "chg": chg,
        "vol": _short_num(vol),
        "rule": score,
        "trend": trend,
        "rsi": rsi,
        "adx": _short_num(stock.get("ADX14")),
        "macd_hist": _short_num(stock.get("MACDHist")),
        "sma20": _short_num(stock.get("SMA20")),
        "sma50": _short_num(stock.get("SMA50")),
        "pivot": _short_num(stock.get("PivotP")),
        "r1": _short_num(stock.get("PivotR1")),
        "s1": _short_num(stock.get("PivotS1")),
        "5h": stock.get("FiveHours"),
        "d": stock.get("Daily"),
        "w": stock.get("Weekly"),
        "m": stock.get("Monthly"),
        "rec": stock.get("Recommendation"),
        "summary": _clip_text(stock.get("Summary"), 160),
        "pe": _short_num(stock.get("PE")),
        "eps": _short_num(stock.get("EPS")),
        "market_cap": _short_num(stock.get("MarketCap")),
        "dividend": _short_num(stock.get("Dividend")),
        "yield": _short_num(stock.get("Yield")),
        "next_earnings": stock.get("NextEarningsDate"),
        "portfolio": portfolio_ctx,
    }
    scenario = {}
    try:
        if isinstance(analysis, dict):
            scenario = analysis.get("tradingScenario") or analysis.get("scenario") or {}
    except Exception:
        scenario = {}
    compact["analysis"] = _clip_text(_clip_json(scenario or analysis, 1000), 1000)

    compact_news = []
    for it in (news_items or [])[:8]:
        compact_news.append({
            "src": it.get("source"),
            "date": _clip_text(it.get("date"), 35),
            "title": _clip_text(it.get("title"), 140),
            "excerpt": _clip_text(it.get("article_excerpt"), 450) if it.get("article_excerpt") else "",
        })

    payload = json.dumps({"stock": compact, "news": compact_news}, ensure_ascii=False, separators=(",", ":"))
    payload = _clip_text(payload, 10000)
    return f"""
Return ONLY valid JSON. Deep judge this one EGX stock for a personal monitoring bot. Not financial advice.
Use only supplied data. Separate technical, news, portfolio, and risk. If evidence is limited, lower confidence.
Important: do not leave Arabic sections empty. Write professional Arabic; do not use mixed English words like trend/portfolio.
Scores must be meaningful: strong_watch usually score>=75 confidence>=65; watch score>=60; avoid score<=45.
Reasons must cite supplied numbers/news, not generic phrases.

DATA={payload}

JSON schema:
{{"symbol":"{symbol.upper()}","verdict":"strong_watch|watch|neutral|avoid|review_later","direction":"bullish|bearish|neutral","ai_score":0,"confidence":0,"time_horizon":"intraday|short|medium|long|unclear","technical_grade":"strong|good|mixed|weak|bad","news_grade":"positive|mixed|negative|no_material_news","summary_ar":"2-3 Arabic sentences","technical_ar":"Arabic technical analysis using trend RSI ADX MACD MAs levels","news_ar":"Arabic news analysis and impact","portfolio_ar":"Arabic portfolio relevance if held","risk_ar":"Arabic key risks","watch_levels_ar":"Arabic levels from supplied data only","key_evidence":["evidence 1","evidence 2","evidence 3"],"what_would_change_mind_ar":"Arabic conditions that improve/worsen view"}}
""".strip()

def _local_stock_judge_fallback(symbol: str, stock: dict, eagle_tuple: tuple, portfolio_ctx: dict, news_items: list, reason: str = "") -> dict:
    score, _, name, price, chg, vol, trend, rsi = eagle_tuple
    adx = to_float(stock.get("ADX14"))
    macd_hist = to_float(stock.get("MACDHist"))
    sma20 = to_float(stock.get("SMA20"))
    sma50 = to_float(stock.get("SMA50"))
    held_qty = portfolio_ctx.get("held_qty") or 0
    unreal = portfolio_ctx.get("unrealized_pnl_after_est_sell_fee")
    unreal_pct = portfolio_ctx.get("unrealized_pct")

    local_score = int(max(0, min(100, round(score * 100))))
    if trend == "BULLISH" and chg >= 0 and 40 <= rsi <= 72:
        verdict, direction = "watch", "bullish"
        local_score = max(local_score, 65)
    elif trend == "BULLISH" and rsi > 80:
        verdict, direction = "review_later", "neutral"
        local_score = min(max(local_score, 55), 72)
    elif trend == "BEARISH" and chg < 0:
        verdict, direction = "review_later", "bearish"
        local_score = min(local_score, 55)
    else:
        verdict, direction = "neutral", "neutral"
        local_score = min(max(local_score, 45), 65)

    technical_bits = [
        f"الاتجاه العام: {trend}",
        f"التغير اليومي: {chg:+.2f}%",
        f"RSI: {rsi}",
    ]
    if adx is not None:
        technical_bits.append(f"ADX: {adx:.1f} ({'ترند قوي' if adx >= 25 else 'ترند ضعيف/متوسط'})")
    if macd_hist is not None:
        technical_bits.append(f"MACD Hist: {macd_hist:.4f} ({'إيجابي' if macd_hist > 0 else 'سلبي'})")
    if price and sma20:
        technical_bits.append(f"السعر {'فوق' if price >= sma20 else 'تحت'} SMA20 ({sma20:.2f})")
    if price and sma50:
        technical_bits.append(f"السعر {'فوق' if price >= sma50 else 'تحت'} SMA50 ({sma50:.2f})")

    if news_items:
        latest_titles = [it.get("title", "") for it in news_items[:4] if it.get("title")]
        news_ar = "تم العثور على أخبار حديثة، لكن لم يتمكن Groq/Gemini من تحليلها الآن. آخر العناوين: " + " | ".join(latest_titles[:4])
        news_grade = "mixed"
    else:
        news_ar = "لم يتم العثور على أخبار حديثة كافية من المصادر المتاحة."
        news_grade = "no_material_news"

    if held_qty:
        if unreal is not None and unreal_pct is not None:
            portfolio_ar = f"لديك مركز مفتوح: {held_qty:g} سهم. الربح/الخسارة غير المحققة تقريباً {unreal:,.2f} جنيه ({unreal_pct:+.2f}%)."
        else:
            portfolio_ar = f"لديك مركز مفتوح: {held_qty:g} سهم، لذلك أي خبر جوهري أو كسر فني مهم للمراقبة."
    else:
        portfolio_ar = "لا يوجد مركز مفتوح مسجل في المحفظة؛ الحكم هنا للمراقبة فقط."

    risk_parts = []
    if rsi >= 80:
        risk_parts.append("RSI مرتفع جداً، ما يزيد احتمال جني أرباح أو تذبذب.")
    if trend == "BEARISH":
        risk_parts.append("الإشارات اليومية/الأسبوعية تميل للسلبية.")
    if chg < 0:
        risk_parts.append("السهم أحمر اليوم، لذلك الدخول المتسرع أعلى مخاطرة.")
    if reason:
        risk_parts.append(f"سبب استخدام الحكم المحلي: {reason}")

    pivot = to_float(stock.get("PivotP"))
    r1 = to_float(stock.get("PivotR1"))
    s1 = to_float(stock.get("PivotS1"))
    if pivot or r1 or s1:
        watch_levels = f"Pivot: {pivot if pivot is not None else 'N/A'} | مقاومة R1: {r1 if r1 is not None else 'N/A'} | دعم S1: {s1 if s1 is not None else 'N/A'}"
    else:
        watch_levels = "مستويات الدعم/المقاومة غير متاحة من البيانات الحالية."

    evidence = [
        f"Price {price} | Change {chg:+.2f}% | Volume {vol:,}",
        f"Trend {trend} | RSI {rsi} | Rule Eagle {score:.3f}",
    ]
    for it in news_items[:3]:
        title = it.get("title")
        if title:
            evidence.append(f"News: {title}")

    return {
        "symbol": symbol.upper(),
        "verdict": verdict,
        "direction": direction,
        "ai_score": local_score,
        "confidence": 45,
        "time_horizon": "unclear",
        "technical_grade": "mixed" if trend != "BULLISH" else "good",
        "news_grade": news_grade,
        "summary_ar": f"تعذر الحصول على حكم ذكاء اصطناعي صالح، لذلك هذا تقييم محلي محافظ. السهم حالياً {trend} مع RSI عند {rsi} وتغير يومي {chg:+.2f}%.",
        "technical_ar": "؛ ".join(technical_bits),
        "news_ar": news_ar,
        "portfolio_ar": portfolio_ar,
        "risk_ar": " ".join(risk_parts) if risk_parts else "المخاطر الأساسية: تغير سريع في السيولة أو كسر مستويات فنية أو أخبار مفاجئة.",
        "watch_levels_ar": watch_levels,
        "key_evidence": evidence[:6],
        "what_would_change_mind_ar": "تحسن الحكم يحتاج إشارة فنية أقوى، خبر جوهري مؤكد، أو تحسن السعر مع سيولة جيدة. يسوء الحكم مع كسر دعم مهم أو خبر سلبي واضح.",
        "_local_fallback": True,
        "_error": reason,
    }

def _polish_stock_judge(judge: dict, stock: dict, eagle_tuple: tuple, portfolio_ctx: dict) -> dict:
    score, _, _, price, chg, vol, trend, rsi = eagle_tuple
    if judge.get("direction") == "bearish" and judge.get("verdict") in {"strong_watch", "watch"}:
        judge["verdict"] = "review_later"
        judge["ai_score"] = min(int(judge.get("ai_score") or 50), 55)
        judge["risk_ar"] = (judge.get("risk_ar") or "") + " الحكم خُفّض لأن الاتجاه في رد الذكاء الاصطناعي سلبي."

    if judge.get("verdict") == "strong_watch" and judge.get("technical_grade") in {"weak", "bad"}:
        judge["verdict"] = "watch"
        judge["ai_score"] = min(int(judge.get("ai_score") or 60), 70)

    if _generic_ai_text(judge.get("summary_ar")):
        judge["summary_ar"] = f"السهم لديه نقاط Eagle {score:.3f} مع اتجاه {trend}، RSI {rsi}، وتغير يومي {chg:+.2f}%. الحكم للمراقبة وليس توصية تداول."
    if _generic_ai_text(judge.get("technical_ar")):
        judge["technical_ar"] = _local_scan_reason({
            "trend": trend, "rsi": rsi, "volume": vol, "daily_change_pct": chg, "rule_eagle_score": score
        })
    if _generic_ai_text(judge.get("portfolio_ar")) or "الحفظ" in (judge.get("portfolio_ar") or ""):
        held = portfolio_ctx.get("held_qty") or 0
        if held:
            judge["portfolio_ar"] = f"لديك مركز مفتوح {held:g} سهم؛ لذلك الأهم مراقبة المخاطر والأخبار الجوهرية قبل أي قرار."
        else:
            judge["portfolio_ar"] = "لا يوجد مركز مفتوح حالياً في المحفظة لهذا السهم؛ التحليل للمراقبة فقط."
    return judge

def cmd_eagle_stock_ai(chat_id: int, symbol: str, force_refresh: bool = False):
    from ai_client import call_groq_json, call_gemini_json
    from telegram_client import tg_send
    from utils import esc
    from config import GEMINI_API_KEY

    symbol = (symbol or "").strip().upper()
    if not symbol or not symbol.isalnum() or len(symbol) > 12:
        tg_send(chat_id, "Usage: /eagle TICKER  — example: /eagle HRHO")
        return
    if not AI_EAGLE_ENABLED:
        tg_send(chat_id, "AI Eagle is disabled. Set AI_EAGLE_ENABLED=true in .env to enable it.")
        return

    try:
        tg_send(chat_id, f"🦅🤖 Deep Eagle AI judging {esc(symbol)}... fetching data + news{' (force refresh)' if force_refresh else ''}.")

        if force_refresh:
            try:
                from db import cache_delete
                cache_delete(f"market:stock:{symbol}")
                cache_delete(f"market:analysis:{symbol}")
                cache_delete(f"eagle:news:{symbol}")
            except Exception as e:
                log.debug("force refresh cache delete failed for %s: %s", symbol, e)

        stock_payload = _cached_egx_stock(symbol)
        stock = stock_payload.get("stock", stock_payload) if isinstance(stock_payload, dict) else {}
        if not stock or not stock.get("Symbol"):
            tg_send(chat_id, f"Could not load stock data for {esc(symbol)}.")
            return

        try:
            analysis = _cached_egx_analysis(symbol)
        except Exception as e:
            log.debug("/eagle %s analysis fetch failed: %s", symbol, e)
            analysis = {}

        eagle_tuple = _eagle_score_stock(stock)
        if eagle_tuple[0] < -900:
            price = get_last_price(stock) or 0
            chg = to_float(stock.get("DailyChange")) or 0
            daily, weekly = stock.get("Daily"), stock.get("Weekly")
            eagle_tuple = (0.0, symbol, stock.get("StockName", ""), price, chg, _liquidity_value(stock), trend_from_daily_weekly(daily, weekly), to_float(stock.get("RSI14", stock.get("RSI"))) or 50)

        portfolio_ctx = _portfolio_context_for_symbol(symbol, eagle_tuple[3])
        news_items = _fetch_eagle_stock_news(symbol)

        prompt = _ai_stock_judge_prompt(symbol, stock, analysis, eagle_tuple, portfolio_ctx, news_items)
        import hashlib
        input_hash = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        cached_decision = None
        if not force_refresh:
            try:
                from db import ai_decision_get_by_hash
                cached_decision = ai_decision_get_by_hash(input_hash, max_age_sec=_decision_cache_ttl())
            except Exception as e:
                log.debug("AI stock judge decision cache read failed for %s: %s", symbol, e)

        if cached_decision and not force_refresh:
            raw = cached_decision["raw"]
            cache_note = " | cached AI"
        else:
            if GEMINI_API_KEY:
                raw = call_gemini_json(
                    prompt,
                    fallback=dict(_AI_STOCK_JUDGE_FALLBACK),
                    purpose="eagle_stock_judge_gemini"
                )
                cache_note = " | Gemini Deep"
            else:
                raw = call_groq_json(
                    prompt,
                    model=MODEL_FAST,
                    max_tokens=900,
                    temperature=0.12,
                    fallback=dict(_AI_STOCK_JUDGE_FALLBACK),
                    purpose="eagle_stock_judge",
                )
                cache_note = " | Groq"

        raw_error = raw.get("_error") or ("Groq budget skipped" if raw.get("_budget_skipped") else "")
        judge = _validate_ai_stock_judge(raw, symbol)
        if raw_error or not any((judge.get("summary_ar"), judge.get("technical_ar"), judge.get("news_ar"))):
            judge = _local_stock_judge_fallback(symbol, stock, eagle_tuple, portfolio_ctx, news_items, reason=raw_error or "AI returned empty judgment")
            cache_note = f" | local fallback: {raw_error or 'empty AI'}"
        judge = _polish_stock_judge(judge, stock, eagle_tuple, portfolio_ctx)

        if not cached_decision:
            try:
                from db import ai_decision_add
                ai_decision_add("eagle_stock", symbol, input_hash, MODEL_FAST, "eagle_stock_v2", judge,
                                score=judge.get("ai_score"), confidence=judge.get("confidence"),
                                direction=judge.get("direction"), verdict=judge.get("verdict"),
                                summary=judge.get("summary_ar"))
            except Exception as e:
                log.debug("AI stock judge decision cache write failed for %s: %s", symbol, e)

        direction = judge["direction"]
        icon = "🟢" if direction == "bullish" else ("🔴" if direction == "bearish" else "⚪")
        score, _, name, price, chg, vol, trend, rsi = eagle_tuple
        held_qty = portfolio_ctx.get("held_qty") or 0
        held_txt = f" | Held: {held_qty:g}" if held_qty else ""

        lines = [
            f"<b>🦅🤖 Eagle Judge — {esc(symbol)} {icon}</b>",
            f"<b>{esc(name or stock.get('StockName', ''))}</b>",
            f"Verdict: <b>{esc(judge['verdict'])}</b> | Direction: <b>{esc(direction)}</b>",
            f"AI Score: <b>{judge['ai_score']}/100</b> | Confidence: <b>{judge['confidence']}/100</b> | Horizon: {esc(judge['time_horizon'])}{cache_note}",
            f"Price: {esc(price)} | Chg: {esc(chg)}% | Vol: {esc(vol)} | Rule Eagle: {score:.3f}{held_txt}",
            f"Trend: {esc(trend)} | RSI: {esc(rsi)} | Tech: {esc(judge['technical_grade'])} | News: {esc(judge['news_grade'])}",
            "",
            f"<b>الخلاصة</b>\n{esc(judge['summary_ar'])}",
            f"\n<b>الفني</b>\n{esc(judge['technical_ar'])}",
            f"\n<b>الأخبار</b>\n{esc(judge['news_ar'])}",
            f"\n<b>المحفظة</b>\n{esc(judge['portfolio_ar'])}",
            f"\n<b>المخاطر</b>\n{esc(judge['risk_ar'])}",
            f"\n<b>مستويات المراقبة</b>\n{esc(judge['watch_levels_ar'])}",
        ]
        if judge.get("key_evidence"):
            lines.append("\n<b>أدلة مهمة</b>")
            for ev in judge["key_evidence"]:
                lines.append(f"• {esc(ev)}")
        if judge.get("what_would_change_mind_ar"):
            lines.append(f"\n<b>ما الذي يغير الحكم؟</b>\n{esc(judge['what_would_change_mind_ar'])}")
        lines.append(f"\n<i>News items reviewed:</i> {len(news_items)} | <i>Not financial advice</i>")

        tg_send(chat_id, "\n".join(lines))
        log.info("AI Eagle stock judge completed for %s", symbol)

    except Exception as e:
        log.warning("AI Eagle stock judge error for %s: %s", symbol, e)
        tg_send(chat_id, f"/eagle {esc(symbol)} error: {esc(e)}")

def cmd_ai_history(chat_id: int, symbol: str = None, limit: int = 5):
    from telegram_client import tg_send
    from utils import esc
    try:
        from db import ai_decisions_recent
        rows = ai_decisions_recent(symbol, None, limit=limit)
        if not rows:
            tg_send(chat_id, "No AI history yet." if not symbol else f"No AI history for {esc(symbol.upper())} yet.")
            return
        lines = [f"<b>AI History{(' — ' + esc(symbol.upper())) if symbol else ''}</b>"]
        for r in rows:
            raw = r.get("raw") or {}
            summary = r.get("summary") or raw.get("summary_ar") or raw.get("reason_ar") or raw.get("market_note_ar") or ""
            lines.append(
                f"\n• <b>{esc(r.get('ticker') or '-')}</b> | {esc(r.get('kind'))} | {esc((r.get('ts') or '')[:16])}\n"
                f"  Verdict: {esc(r.get('verdict') or raw.get('verdict') or '-')} | Dir: {esc(r.get('direction') or raw.get('direction') or '-')} | Conf: {esc(r.get('confidence') or raw.get('confidence') or '-')}\n"
                f"  {esc(summary)[:350]}"
            )
        tg_send(chat_id, "\n".join(lines))
    except Exception as e:
        tg_send(chat_id, f"/ai_history error: {esc(e)}")

