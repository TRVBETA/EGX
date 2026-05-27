import asyncio
from playwright_manager import pw_manager
from config import log
from utils import clean_text
from datetime import datetime, timedelta
import re
import json


def _normalize_arabic(text: str) -> str:
    import re
    if not text:
        return ""
    t = text.lower()
    t = re.sub(r'[أإآا]', 'ا', t)
    t = re.sub(r'ة', 'ه', t)
    t = re.sub(r'ى', 'ي', t)
    for w in ['شركة', 'مجموعة', 'بنك', 'مستشفى', 'قطاع', 'صناعات', 'صناعة', 'للاستثمار', 'الاستثمار', 'للاسكان', 'الاسكان', 'القابضة', 'العامة', 'الوطنية', 'للتنمية', 'للتطوير']:
        t = t.replace(w, '')
    t = re.sub(r'\bال', '', t)
    t = re.sub(r'[^a-zA-Z0-9ا-ي\s]', ' ', t)
    return " ".join(t.split())

def load_company_aliases():
    try:
        import json
        with open('aliases.json', 'r', encoding='utf-8') as f:
            aliases = json.load(f)
        
        company_to_ticker = {}
        for ticker, names in aliases.items():
            for name in names:
                company_to_ticker[_normalize_arabic(name)] = ticker
                company_to_ticker[name.strip()] = ticker
        return company_to_ticker
    except Exception as e:
        log.error("Failed to load aliases: %s", e)
        return {}

def find_ticker_for_company(company_name, aliases_map):
    if not company_name:
        return None
    if company_name.strip() in aliases_map:
        return aliases_map[company_name.strip()]
    norm_c = _normalize_arabic(company_name)
    if not norm_c:
        return None
    if norm_c in aliases_map:
        return aliases_map[norm_c]
    
    best_match = None
    best_score = 0
    c_words = set(norm_c.split())
    
    for alias_name, ticker in aliases_map.items():
        if not alias_name: continue
        a_words = set(alias_name.split())
        common = c_words.intersection(a_words)
        score = len(common) / max(len(c_words), len(a_words), 1)
        if score == 0:
            if norm_c in alias_name or alias_name in norm_c:
                score = min(len(norm_c), len(alias_name)) / max(len(norm_c), len(alias_name)) * 0.5
        if score > best_score and score > 0.3:
            best_score = score
            best_match = ticker
            
    return best_match


async def scrape_calendar_with_navigation(months=2):
    """Scrape calendar for current and next month(s)"""
    page = await pw_manager.context.new_page()
    all_events = []

    try:
        await page.goto("https://www.arabfinance.com/ar/home/calender", wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(2000)

        for month in range(months):
            log.info("Scraping month %s...", month + 1)

            # Scrape current month
            events = await scrape_current_month(page)
            all_events.extend(events)

            # Navigate to next month (except on last iteration)
            if month < months - 1:
                try:
                    # Look for next month button - try different selectors
                    next_button = None

                    # Common selectors for next month buttons
                    next_selectors = [
                        'a[title*="Next"]',
                        'button[title*="Next"]',
                        '.next',
                        '[class*="next"]',
                        'a:has-text("›")',
                        'a:has-text(">")',
                        'button:has-text("›")',
                        'button:has-text(">")'
                    ]

                    for selector in next_selectors:
                        try:
                            next_button = await page.query_selector(selector)
                            if next_button:
                                log.debug("Found next button with selector: %s", selector)
                                break
                        except:
                            continue

                    if next_button:
                        await next_button.click()
                        await page.wait_for_timeout(2000)  # Wait for navigation
                    else:
                        log.debug("No next button found, stopping navigation")
                        break

                except Exception as e:
                    log.warning("Navigation error: %s", e)
                    break

        return all_events

    except Exception as e:
        log.warning("Calendar scraping error: %s", e)
        return []

    finally:
        await page.close()


async def scrape_current_month(page):
    """Scrape events from current visible month"""
    events = []

    try:
        calendar_cells = await page.query_selector_all('td')

        current_date = None
        for cell in calendar_cells:
            try:
                cell_text = clean_text(await cell.inner_text())
                if not cell_text:
                    continue

                date_match = re.search(r'^(\d{1,2})$', cell_text.split('\n')[0])
                if date_match:
                    current_date = int(date_match.group(1))
                    continue

                if current_date and any(keyword in cell_text for keyword in ['عمومية', 'أرباح', 'نتائج', 'توزيع', 'اجتماع']):
                    lines = cell_text.split('\n')
                    for line in lines:
                        line = clean_text(line)
                        if len(line) > 5:
                            if "عمومية" in line:
                                event_type = "AGM"
                                event_name = "General Assembly"
                            elif "أرباح" in line or "توزيع" in line or "كوبون" in line:
                                event_type = "Dividend"
                                event_name = "Dividend Payment"
                            elif "نتائج" in line:
                                event_type = "Earnings"
                                event_name = "Earnings Report"
                            elif "اجتماع" in line:
                                event_type = "Meeting"
                                event_name = "Board Meeting"
                            else:
                                event_type = "Other"
                                event_name = "Corporate Event"

                            company = line
                            for word in ['عمومية', 'أرباح', 'نتائج', 'توزيع', 'اجتماع']:
                                company = company.replace(word, '').strip()

                            events.append({
                                "date": current_date,
                                "company": company,
                                "type": event_type,
                                "event_name": event_name,
                                "description": line
                            })

            except Exception as e:
                continue

    except Exception as e:
        log.warning("Month scraping error: %s", e)

    return events


def _get_cached_calendar(months=2, force=False):
    from db import cache_get, cache_set
    from playwright_manager import pw_manager
    events = cache_get("calendar_events_full")
    if events and not force:
        return events
    try:
        events = pw_manager.run_sync(scrape_calendar_with_navigation(months=months), timeout=90)
        if events:
            cache_set("calendar_events_full", events, 43200) # Cache for 12 hours
        return events
    except Exception as e:
        log.warning(f"Calendar fetch failed: {e}")
        return events or []

def cmd_week(chat_id: int):
    from telegram_client import tg_send
    from main import start_job

    def run_job():
        try:
            # Try cache first to avoid Playwright hang
            events = _get_cached_calendar(months=2)
            if not events:
                tg_send(chat_id, "📅 Could not load calendar data.")
                return
                
            aliases_map = load_company_aliases()
            today = datetime.now().day

            # Next 7 days
            week_events = [e for e in events if e['date'] >= today and e['date'] <= today + 7]

            if not week_events:
                tg_send(chat_id, "📅 This Week - No events scheduled")
                return

            lines = [f"📅 This Week's Events ({len(week_events)} total)"]

            # Group by date
            by_date = {}
            for event in week_events:
                if event['date'] not in by_date:
                    by_date[event['date']] = []
                by_date[event['date']].append(event)

            for date in sorted(by_date.keys()):
                lines.append(f"\nDay {date}:")
                for event in by_date[date][:8]:
                    ticker = find_ticker_for_company(event['company'], aliases_map)
                    ticker_text = f" ({ticker})" if ticker else ""

                    icon = "🏢" if event['type'] == "AGM" else "💰" if event['type'] == "Dividend" else "📊" if event['type'] == "Earnings" else "📋"

                    lines.append(f"  {icon} {event['company']}{ticker_text}")
                    lines.append(f"      📌 {event['event_name']}")

            tg_send(chat_id, "\n".join(lines))

        except Exception as e:
            tg_send(chat_id, f"📅 Calendar error: {str(e)}")

    if start_job(run_job, chat_id):
        tg_send(chat_id, "Loading this week's events...")

def cmd_today(chat_id: int):
    from telegram_client import tg_send
    from main import start_job

    def run_job():
        try:
            events = _get_cached_calendar(months=1)
            if not events:
                tg_send(chat_id, "📅 Could not load calendar data.")
                return
                
            aliases_map = load_company_aliases()
            today = datetime.now().day

            today_events = [e for e in events if e['date'] == today]

            if not today_events:
                tg_send(chat_id, f"📅 Today ({today}) - No events scheduled")
                return

            lines = [f"📅 Today's Events ({today})"]

            for event in today_events:
                ticker = find_ticker_for_company(event['company'], aliases_map)
                ticker_text = f" ({ticker})" if ticker else ""

                icon = "🏢" if event['type'] == "AGM" else "💰" if event['type'] == "Dividend" else "📊" if event['type'] == "Earnings" else "📋"

                lines.append(f"{icon} {event['company']}{ticker_text}")
                lines.append(f"    📌 {event['event_name']}")

            tg_send(chat_id, "\n".join(lines))

        except Exception as e:
            tg_send(chat_id, f"📅 Today - Calendar error: {str(e)}")

    if start_job(run_job, chat_id):
        tg_send(chat_id, "Loading today's events...")
