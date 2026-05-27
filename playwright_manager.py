# GLOBALS: pw_manager, UA
import asyncio
import threading

from playwright.async_api import async_playwright

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}


class PlaywrightManager:
    """Owns one Playwright browser/context on a background asyncio loop.

    Playwright is started lazily. Importing this module should be cheap; the browser
    only launches when code calls run_sync() for /chart, /info, Mubasher fallback,
    or calendar scraping.
    """

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run_loop, daemon=True)
        self.start_lock = threading.Lock()
        self.ready = threading.Event()
        self.playwright = None
        self.browser = None
        self.context = None
        self.start_error = None

    def _run_loop(self):
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._init_pw())
            self.loop.run_forever()
        except BaseException as e:
            self.start_error = e
            self.ready.set()
            raise

    async def _init_pw(self):
        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.launch(headless=True)
        self.context = await self.browser.new_context(
            locale="ar-EG",
            user_agent=UA["User-Agent"],
            extra_http_headers={
                "Accept-Language": "ar-EG,ar;q=0.9,en-US;q=0.8,en;q=0.7",
            },
        )
        self.ready.set()

    def start(self, timeout: float = 60):
        """Start Playwright if needed and wait until the browser context is ready."""
        if self.ready.is_set():
            if self.start_error:
                raise RuntimeError(f"Playwright failed to start: {self.start_error}")
            return

        with self.start_lock:
            if not self.thread.is_alive():
                self.thread.start()

        if not self.ready.wait(timeout=timeout):
            raise TimeoutError("Playwright did not become ready in time")
        if self.start_error:
            raise RuntimeError(f"Playwright failed to start: {self.start_error}")

    def run_sync(self, coro, timeout=120):
        # Browser startup can be slow on first launch, especially on Windows.
        # Give startup a fair timeout instead of failing the first chart/info call.
        start_timeout = max(60, min(int(timeout or 120), 90))
        try:
            self.start(timeout=start_timeout)
        except BaseException:
            # If startup fails before the coroutine is submitted, close it to avoid
            # RuntimeWarning: coroutine was never awaited.
            try:
                coro.close()
            except Exception:
                pass
            raise
        future = asyncio.run_coroutine_threadsafe(coro, self.loop)
        return future.result(timeout=timeout)


pw_manager = PlaywrightManager()
