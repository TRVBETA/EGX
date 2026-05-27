# GLOBALS: tradingview_url, get_chart_png_bytes, start_chart, _do_screenshot
from playwright_manager import pw_manager
from config import config, log
import threading
import os
import time


CHART_CACHE_DIR = "chart_cache"


def _cache_path(ticker: str) -> str:
    os.makedirs(CHART_CACHE_DIR, exist_ok=True)
    return os.path.join(CHART_CACHE_DIR, f"{ticker.upper()}.png")


def tradingview_url(ticker: str):
    return f"https://www.tradingview.com/chart/?symbol=EGX%3A{ticker.upper()}"


async def _do_screenshot(url: str, wait_ms: int = 4500):
    page = await pw_manager.context.new_page()
    try:
        await page.goto(url, wait_until="networkidle", timeout=60000)

        for txt in ["Accept", "I agree", "Agree", "موافق", "قبول"]:
            try:
                await page.get_by_text(txt, exact=False).first.click(timeout=1200)
                break
            except:
                pass

        await page.wait_for_timeout(wait_ms)

        best = None
        best_area = 0
        for sel in [".tradingview-widget-container","div:has(canvas)","div:has(iframe)","iframe","canvas",".tv-chart",".chart"]:
            try:
                els = await page.query_selector_all(sel)
                for el in els:
                    box = await el.bounding_box()
                    if box and box["width"] > 900 and box["height"] > 350:
                        area = box["width"] * box["height"]
                        if area > best_area:
                            best = box
                            best_area = area
            except:
                pass

        clip = None
        if best:
            x, y = max(0, best["x"] - 10), max(0, best["y"] - 10)
            clip = {"x": x, "y": y,
                    "width": min(1600 - x, best["width"] + 20),
                    "height": min(900 - y, min(880, best["height"] + 20))}
        return await page.screenshot(full_page=False, clip=clip)
    finally:
        await page.close()


def get_chart_png_bytes(ticker: str):
    """Get chart PNG. Uses file cache if available and fresh (< TTL)."""
    cache_file = _cache_path(ticker)

    # Check cache
    try:
        if os.path.exists(cache_file):
            age = time.time() - os.path.getmtime(cache_file)
            if age < config.chart_cache_ttl_sec:
                with open(cache_file, "rb") as f:
                    log.debug("Chart cache hit for %s (age=%.0fs)", ticker, age)
                    return f.read()
    except:
        pass

    # Fetch fresh
    url = tradingview_url(ticker)
    png = pw_manager.run_sync(_do_screenshot(url), timeout=90)

    # Cache it
    try:
        with open(cache_file, "wb") as f:
            f.write(png)
        log.debug("Chart cached for %s (%d bytes)", ticker, len(png))
    except Exception as e:
        log.warning("Chart cache write failed for %s: %s", ticker, e)

    return png


def start_chart(chat_id: int, ticker: str, caption: str):
    from telegram_client import tg_send_photo, tg_send
    from utils import esc

    # Quick cache check for instant "cached" response
    cache_file = _cache_path(ticker)
    try:
        if os.path.exists(cache_file):
            age = time.time() - os.path.getmtime(cache_file)
            if age < config.chart_cache_ttl_sec:
                with open(cache_file, "rb") as f:
                    png = f.read()
                tg_send_photo(chat_id, caption, png)
                return
    except:
        pass

    # Fetch in background
    def job():
        try:
            png = get_chart_png_bytes(ticker)
            tg_send_photo(chat_id, caption, png)
        except Exception as e:
            tg_send(chat_id, f"/chart error: {esc(e)}")

    threading.Thread(target=job, daemon=True).start()
    tg_send(chat_id, f"Generating chart for {esc(ticker.upper())}...")


def cmd_chart(chat_id: int, ticker: str):
    from market import compact_ticker_caption
    start_chart(chat_id, ticker, compact_ticker_caption(ticker))
