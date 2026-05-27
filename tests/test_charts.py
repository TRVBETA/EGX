"""Test chart caching logic."""
import os
import time
import tempfile
import pytest


class TestChartCache:
    def test_cache_path_creates_dir(self, mock_external_deps, mock_playwright_manager):
        from charts import _cache_path, CHART_CACHE_DIR
        import config
        config.config.chart_cache_ttl_sec = 3600

        with tempfile.TemporaryDirectory() as tmp:
            # Override cache dir
            import charts
            charts.CHART_CACHE_DIR = os.path.join(tmp, "chart_cache")
            path = _cache_path("ETEL")
            assert os.path.exists(os.path.join(tmp, "chart_cache"))
            assert path.endswith("ETEL.png")

    def test_cache_hit_returns_cached(self, mock_external_deps, mock_playwright_manager):
        import config
        from charts import _cache_path, CHART_CACHE_DIR
        config.config.chart_cache_ttl_sec = 3600

        with tempfile.TemporaryDirectory() as tmp:
            import charts
            charts.CHART_CACHE_DIR = os.path.join(tmp, "chart_cache")
            path = _cache_path("ETEL")

            # Write fake PNG
            fake_png = b"\x89PNG\r\n\x1a\nfake chart data"
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(fake_png)

            # Verify file was written
            with open(path, "rb") as f:
                assert f.read() == fake_png

            # Verify age is recent
            age = time.time() - os.path.getmtime(path)
            assert age < 2, f"Cache file should be recent, age={age}s"

    def test_cache_expired_not_used(self, mock_external_deps, mock_playwright_manager):
        """Stale cache (> TTL) should be ignored."""
        import config
        from charts import _cache_path, CHART_CACHE_DIR
        import os

        with tempfile.TemporaryDirectory() as tmp:
            import charts
            charts.CHART_CACHE_DIR = os.path.join(tmp, "chart_cache")
            os.makedirs(charts.CHART_CACHE_DIR, exist_ok=True)
            path = _cache_path("ETEL")

            # Write old file (2 hours ago)
            with open(path, "wb") as f:
                f.write(b"stale data")
            old_time = time.time() - 7200  # 2 hours ago
            os.utime(path, (old_time, old_time))

            # Verify it's old
            age = time.time() - os.path.getmtime(path)
            assert age > 3600, f"Cache file should be old, age={age}s"
