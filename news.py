# GLOBALS: pw_manager, clean_text, normalize_digits_ar, EGYPT_TZ, now_eg, http_get
from utils import clean_text, normalize_digits_ar, http_get, esc, _fmt_exc, AR_STATS_MAP
from config import EGYPT_TZ, RECAP_NEWS_PER_TICKER, RECAP_MAX_SCAN_TICKERS, RECAP_DEFAULT_LIMIT, RECAP_DEFAULT_DAYS, UA, log
from market import build_universe_from_volume
from portfolio import load_watchlist
from db import recap_link_exists, recap_add
from runtime import manual_cancel_event
from datetime import datetime, timedelta
import re
import time
import concurrent.futures
from bs4 import BeautifulSoup


def now_eg():
    return datetime.now(EGYPT_TZ)


def arabfinance_profile_url(ticker: str):
    return f"https://www.arabfinance.com/EN/home/companyprofile/{ticker.lower()}"


def news_for_ticker_companyfeed(ticker: str, limit: int = 10, pages: int = 1):
    found = []
    base = "https://arabfinance.com/ar/news/newscompany"
    for page in range(1, pages + 1):
        url = base + f"?key={ticker.upper()}&page={page}"
        r = http_get(url, timeout=25, tries=4, backoff=2.0)
        soup = BeautifulSoup(r.text, "lxml")
        for card in soup.select("div.news-thumb"):
            a = card.select_one('a.py-2[href*="/ar/news/newdetails/"]')
            if not a:
                continue
            title = clean_text(a.get_text(" ", strip=True))
            href = a.get("href", "")
            link = "https://arabfinance.com" + href if href.startswith("/") else href
            date_el = card.select_one("span.news-list-date")
            date_txt = clean_text(date_el.get_text(" ", strip=True) if date_el else "")
            found.append((date_txt, title, link))
            if len(found) >= limit:
                return found
    return found


def parse_arabfinance_datetime(date_txt: str):
    if not date_txt:
        return None
    s = clean_text(normalize_digits_ar(date_txt))
    m = re.search(r"(\d{4})/(\d{2})/(\d{2})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*([صم])", s)
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    hh, mm = int(m.group(4)), int(m.group(5))
    ss = int(m.group(6)) if m.group(6) else 0
    ampm = m.group(7)
    if ampm == "م" and hh != 12: hh += 12
    if ampm == "ص" and hh == 12: hh = 0
    return datetime(y, mo, d, hh, mm, ss, tzinfo=EGYPT_TZ)


async def af_fetch_article_text(url: str):
    from playwright_manager import pw_manager
    page = await pw_manager.context.new_page()
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_timeout(1500)
        text = ""
        for sel in ["div.news-details", "article", "div.col-lg-8"]:
            try:
                el = await page.query_selector(sel)
                if el:
                    t = clean_text(await el.inner_text())
                    if len(t) > len(text):
                        text = t
            except:
                pass
        if not text:
            text = clean_text(await page.inner_text("body"))
        return text[:6000]
    finally:
        await page.close()


async def af_scrape_info(ticker: str):
    from playwright_manager import pw_manager
    page = await pw_manager.context.new_page()
    try:
        url = arabfinance_profile_url(ticker)
        await page.goto(url, wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_timeout(2800)
        try:
            tab = page.get_by_text("معلومات عن الشركة", exact=False).first
            await tab.wait_for(state="visible", timeout=35000)
        except Exception:
            pass
        for _ in range(4):
            clicked = False
            try:
                await page.get_by_text("معلومات عن الشركة", exact=False).first.click(timeout=12000)
                clicked = True
            except Exception:
                try:
                    await page.locator("span", has_text="معلومات عن الشركة").first.click(timeout=12000)
                    clicked = True
                except Exception:
                    try:
                        await page.locator("a,button,div[role='tab']", has_text="معلومات عن الشركة").first.click(timeout=12000)
                        clicked = True
                    except Exception:
                        pass
            if clicked:
                break
            await page.wait_for_timeout(900)
        try:
            await page.wait_for_selector("#extraInfo", timeout=35000, state="attached")
        except Exception:
            pass
        await page.wait_for_timeout(1200)
        bio = ""
        try:
            bio = clean_text(await page.locator("#extraInfo p.profile-desc").first.inner_text(timeout=8000))
        except Exception:
            pass
        if not bio:
            try:
                loc = page.locator("div.compnameandrouter")
                n = await loc.count()
                if n >= 2:
                    bio = clean_text(await loc.nth(1).inner_text())
                elif n == 1:
                    bio = clean_text(await loc.nth(0).inner_text())
            except Exception:
                pass
        stats = {}
        try:
            full = clean_text(await page.inner_text("body"))
            keys = [
                "متوسط حجم التداول-90 يوم","متوسط حجم التداول-30 يوم","إجمالى عدد الأسهم","القيمة الاسمية",
                "نسبة الطلبات","مضاعف الربحية","رأس المال السوقي","العائد على الكوبون","السيولة",
                "ربحية السهم","نسبة التداول الحر","عدد المساهمين-آخر إفصاح"
            ]
            for k in keys:
                m = re.search(re.escape(k) + r"\s*([0-9\.,%\-]+)", full)
                if m:
                    stats[k] = m.group(1)
        except Exception:
            pass
        return bio, stats
    finally:
        await page.close()


ARABIC_MONTHS = {
    "يناير": 1, "فبراير": 2, "مارس": 3, "أبريل": 4, "مايو": 5, "يونيو": 6,
    "يوليو": 7, "أغسطس": 8, "سبتمبر": 9, "أكتوبر": 10, "نوفمبر": 11, "ديسمبر": 12
}


def mubasher_parse_datetime(s: str):
    s = clean_text(s)
    if not s:
        return None
    now = now_eg()
    rel = re.search(r"منذ\s+(\d+)?\s*([^\s]+)", s)
    if rel:
        val = int(rel.group(1)) if rel.group(1) else 1
        unit = rel.group(2)
        if "دقيق" in unit:
            return now - timedelta(minutes=val)
        if "ساعت" in unit:
            return now - timedelta(hours=2)
        if "ساع" in unit:
            return now - timedelta(hours=val)
        if "يومين" in unit:
            return now - timedelta(days=2)
        if "يوم" in unit or "أيام" in unit:
            return now - timedelta(days=val)
        if "أسبوع" in unit:
            return now - timedelta(weeks=val)
        if "شهر" in unit:
            return now - timedelta(days=val*30)
    month_pattern = "|".join(ARABIC_MONTHS.keys())
    m = re.search(fr"(\d{{1,2}})\s+({month_pattern})\s+(\d{{1,2}}):(\d{{2}})\s*([صم])", s)
    if m:
        d = int(m.group(1))
        mo = ARABIC_MONTHS[m.group(2)]
        hh = int(m.group(3))
        mm = int(m.group(4))
        ampm = m.group(5)
        y = now.year
        if ampm == "م" and hh != 12: hh += 12
        if ampm == "ص" and hh == 12: hh = 0
        try:
            return datetime(y, mo, d, hh, mm, 0, tzinfo=EGYPT_TZ)
        except:
            return None
    return None





def _mubasher_fetch_list_http(ticker: str, limit: int = 8):
    out = []
    try:
        url = f"https://www.mubasher.info/markets/EGX/stocks/{ticker.upper()}/news"
        r = http_get(url, timeout=45)
        soup = BeautifulSoup(r.text, "lxml")
        for c in soup.select("div.mi-article-media-block")[:30]:
            try:
                title_el = c.select_one("a.mi-article-media-block__title")
                if not title_el:
                    continue
                href = title_el.get("href") or ""
                title = clean_text(title_el.get_text(" ", strip=True))
                date_el = c.select_one("span.mi-article-media-block__date")
                date_str = clean_text(date_el.get_text(" ", strip=True) if date_el else "")
                if not title or not href:
                    continue
                link = "https://www.mubasher.info" + href if href.startswith("/") else href
                dt = mubasher_parse_datetime(date_str) or now_eg()
                out.append({"title": title, "link": link, "date_str": date_str or "Unknown", "datetime": dt})
                if len(out) >= limit:
                    break
            except Exception as e:
                log.warning("Mubasher http parse item error: %s", e)
                continue
        out.sort(key=lambda x: x["datetime"], reverse=True)
        return out
    except Exception as e:
        log.warning("Mubasher http fetch error: %s", e)
        return []


async def _mubasher_fetch_list(ticker: str, limit: int = 8):
    from playwright_manager import pw_manager
    page = await pw_manager.context.new_page()
    out = []
    try:
        url = f"https://www.mubasher.info/markets/EGX/stocks/{ticker.upper()}/news"
        await page.goto(url, wait_until="domcontentloaded", timeout=60000)
        try:
            await page.wait_for_selector("div.mi-article-media-block", timeout=45000)
        except Exception:
            pass
        await page.wait_for_timeout(1500)
        for _ in range(2):
            await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            await page.wait_for_timeout(800)
        cards = page.locator("div.mi-article-media-block")
        n = await cards.count()
        for i in range(min(n, 30)):
            c = cards.nth(i)
            try:
                title_el = c.locator("a.mi-article-media-block__title").first
                href = await title_el.get_attribute("href")
                title = clean_text(await title_el.inner_text())
                date_str = ""
                if await c.locator("span.mi-article-media-block__date").count():
                    date_str = clean_text(await c.locator("span.mi-article-media-block__date").first.inner_text())
                if not title or not href:
                    continue
                link = "https://www.mubasher.info" + href if href.startswith("/") else href
                dt = mubasher_parse_datetime(date_str) or now_eg()
                out.append({"title": title, "link": link, "date_str": date_str or "Unknown", "datetime": dt})
                if len(out) >= limit:
                    break
            except Exception as e:
                log.warning("Mubasher parse item error: %s", e)
                continue
        out.sort(key=lambda x: x["datetime"], reverse=True)
        return out
    except Exception as e:
        log.warning("Mubasher fetch error: %s", e)
        return []
    finally:
        await page.close()


def get_mubasher_news(ticker: str, limit: int = 8, *, timeout: float = 120):
    items = _mubasher_fetch_list_http(ticker, limit)
    if items:
        return items
    # Skip Playwright for Mubasher if the ticker is numeric, as it's likely a bad map
    if ticker.isdigit():
        return []
    try:
        from playwright_manager import pw_manager
        items = pw_manager.run_sync(_mubasher_fetch_list(ticker, limit), timeout=timeout) or []
    except BaseException as e:
        log.warning("Mubasher playwright error for %s: %s", ticker, str(e)[:50])
    return items


async def mubasher_fetch_article_text(url: str):
    from playwright_manager import pw_manager
    page = await pw_manager.context.new_page()
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_timeout(1200)
        text = ""
        for sel in ["article", "div[itemprop='articleBody']", "div.mi-news__body", "div.mi-article__body"]:
            try:
                el = await page.query_selector(sel)
                if el:
                    t = clean_text(await el.inner_text())
                    if len(t) > len(text):
                        text = t
            except:
                pass
        if not text:
            text = clean_text(await page.inner_text("body"))
        return text[:6000]
    finally:
        await page.close()


def cmd_news(chat_id: int, ticker: str, limit: int = 3):
    from telegram_client import tg_send
    from main import start_job
    from utils import clamp

    def run_job():
        try:
            actual_limit = min(limit, 8)

            mb_items, af_items = [], []
            mb_err, af_err = None, None

            def _fetch_mb():
                return get_mubasher_news(ticker, limit=actual_limit)

            def _fetch_af():
                return news_for_ticker_companyfeed(ticker, limit=actual_limit, pages=1)

            wait_s = 30.0

            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                f_mb = pool.submit(_fetch_mb)
                f_af = pool.submit(_fetch_af)
                try:
                    mb_items = f_mb.result(timeout=wait_s)
                except BaseException as e:
                    mb_err = _fmt_exc(e)
                try:
                    af_items = f_af.result(timeout=wait_s)
                except BaseException as e:
                    af_err = _fmt_exc(e)

            # Build single clean message
            lines = [f"📰 News — {ticker.upper()}", ""]

            # Mubasher section
            lines.append("Ⓜ️ Mubasher")
            if mb_err:
                lines.append(f"Error: {mb_err}")
            elif not mb_items:
                lines.append("No news found")
            else:
                for i, item in enumerate(mb_items[:actual_limit]):
                    try:
                        clean_date = item['datetime'].strftime("%d/%m/%Y")
                    except:
                        clean_date = "Unknown date"
                    lines.append(f"{i+1}. {item['title']}")
                    lines.append(f"    📅 {clean_date} | <a href=\"{item['link']}\">open</a>")

            lines.append("")  # Blank line between sources

            # ArabFinance section
            lines.append("🗞️ ArabFinance")
            if af_err:
                lines.append(f"Error: {af_err}")
            elif not af_items:
                lines.append("No news found")
            else:
                for i, (date_txt, title, link) in enumerate(af_items[:actual_limit]):
                    dt = parse_arabfinance_datetime(date_txt)
                    try:
                        clean_date = dt.strftime("%d/%m/%Y") if dt else "Unknown date"
                    except:
                        clean_date = "Unknown date"
                    lines.append(f"{i+1}. {title}")
                    lines.append(f"    📅 {clean_date} | <a href=\"{link}\">open</a>")

            # Send as single message
            tg_send(chat_id, "\n".join(lines))

        except Exception as e:
            tg_send(chat_id, f"Error: {str(e)}")

    if start_job(run_job, chat_id):
        tg_send(chat_id, f"Fetching news for {ticker.upper()}...")





def cmd_info(chat_id: int, ticker: str):
    from telegram_client import tg_send
    from main import start_job
    from db import profile_cache_set
    from playwright_manager import pw_manager

    def run_job():
        try:
            bio, stats = pw_manager.run_sync(af_scrape_info(ticker), timeout=120)
            if not bio and not stats:
                tg_send(chat_id, f"Could not load info for {esc(ticker)}.")
                return

            profile_cache_set(ticker, bio, stats)

            lines = [f"<b>🏢 Company Info — {esc(ticker.upper())}</b>"]
            if bio:
                lines.append("")
                lines.append(esc(bio))
            if stats:
                lines.append("\n<b>📌 Key Data</b>")
                for ar_key, value in stats.items():
                    eng_key = AR_STATS_MAP.get(ar_key, ar_key)
                    lines.append(f"• {esc(eng_key)}: {esc(value)}")

            tg_send(chat_id, "\n".join(lines))

        except Exception as e:
            import traceback
            tg_send(chat_id, f"/info error: {str(e)}\n{traceback.format_exc()[-500:]}")

    if start_job(run_job, chat_id):
        tg_send(chat_id, f"Fetching info for {esc(ticker.upper())}... /cancel")


def cmd_recap(chat_id: int, limit=RECAP_DEFAULT_LIMIT, days=RECAP_DEFAULT_DAYS):
    from telegram_client import tg_send
    from main import start_job
    from utils import clamp
    from datetime import datetime, timezone, timedelta
    from config import EGYPT_TZ
    from utils import now_eg, esc

    def run_job():
        try:
            lim = int(clamp(int(limit), 1, 80))
            days_i = int(clamp(int(days), 1, 14))
            
            from db import ai_decisions_recent
            recent = ai_decisions_recent(kind="news_judge", limit=100)
            
            if not recent:
                tg_send(chat_id, f"<b>🗞️ RECAP</b> | last {days_i}d | limit={lim}\n<i>(No items found in local database. Ensure the /alerts background loop is running to populate the recap.)</i>")
                return

            cutoff = now_eg() - timedelta(days=days_i)
            valid_items = []
            seen_titles = set()
            
            for r in recent:
                try:
                    dt = datetime.fromisoformat(r['ts']).replace(tzinfo=timezone.utc).astimezone(EGYPT_TZ)
                except:
                    continue
                    
                if dt < cutoff:
                    continue
                    
                raw = r.get('raw', {})
                if not isinstance(raw, dict):
                    continue
                    
                if not raw.get('should_alert') and int(raw.get('confidence', 0)) < 75:
                    continue
                    
                title = r.get('summary') or raw.get('reason_ar') or "N/A"
                if title in seen_titles:
                    continue
                seen_titles.add(title)
                
                valid_items.append({
                    "ticker": r.get('ticker', 'N/A'),
                    "dt": dt,
                    "title": title,
                    "direction": raw.get('direction', 'neutral'),
                    "conf": raw.get('confidence', 0)
                })

            if not valid_items:
                tg_send(chat_id, f"<b>🗞️ RECAP</b> | last {days_i}d | limit={lim}\n<i>(No material events found in the recent AI database.)</i>")
                return

            out_items = valid_items[:lim]
            lines = [f"<b>🗞️ RECAP</b> | last {days_i}d | items={len(out_items)}"]
            
            for it in out_items:
                tshort = it["dt"].strftime("%m/%d %I:%M %p")
                icon = "🟢" if it["direction"] == "bullish" else ("🔴" if it["direction"] == "bearish" else "⚪")
                lines.append(f"\n📰 {icon} <b>{esc(it['ticker'])}</b> | <i>{esc(tshort)}</i>")
                lines.append(f"  {esc(it['title'])}")

            tg_send(chat_id, "\n".join(lines))

        except Exception as e:
            tg_send(chat_id, f"Recap error: {esc(e)}")

    if start_job(run_job, chat_id):
        tg_send(chat_id, f"Running /recap... /cancel")
