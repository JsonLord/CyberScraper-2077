"""
Scrapling Adapter Module

This module adapts the Scrapling library to work with the CyberScraper-2077 interface.
It provides stealthy fetching and crawling capabilities using Scrapling's advanced features.
"""

import asyncio
import logging
import random
from typing import List, Optional, Any, Dict
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse

import aioconsole
from scrapling import StealthyFetcher, DynamicFetcher
from scrapling.spiders import Spider, Response, SessionManager
from .base_scraper import BaseScraper
from .playwright_scraper import ScraperConfig
from ..utils.error_handler import ErrorMessages

logger = logging.getLogger(__name__)

class ScraplingAdapter(BaseScraper):
    """
    Adapter for Scrapling library to replace PlaywrightScraper.
    """

    def __init__(self, config: ScraperConfig | None = None):
        self.config = config or ScraperConfig()
        self.logger = logger
        # Map config if needed

    async def fetch_content(
        self,
        url: str,
        proxy: str | None = None,
        pages: str | None = None,
        url_pattern: str | None = None,
        handle_captcha: bool = False
    ) -> List[str]:
        """
        Fetch content using Scrapling.
        Matches PlaywrightScraper signature.
        """
        self.logger.info(f"Fetching {url} with ScraplingAdapter")

        if handle_captcha:
            # For CAPTCHA, use StealthyFetcher with headful mode and user input wait
            return await self._fetch_with_captcha(url, proxy)

        if pages:
            # Multi-page crawl using Spider
            return await self._crawl_multiple_pages(url, pages, url_pattern, proxy)

        # Single page fetch
        try:
            # Use StealthyFetcher for best results
            # Note: Scrapling's StealthyFetcher.async_fetch returns a Response object
            try:
                response = await StealthyFetcher.async_fetch(
                    url,
                    headless=self.config.headless,
                    proxy=proxy,
                    network_idle=True,
                    wait_for_selector="body",
                    timeout=self.config.timeout or 30000,
                )
            except Exception as e:
                 self.logger.warning(f"StealthyFetcher failed, falling back to DynamicFetcher: {e}")
                 response = await DynamicFetcher.async_fetch(
                    url,
                    headless=self.config.headless,
                    proxy=proxy,
                    network_idle=True,
                    wait_for_selector="body",
                    timeout=self.config.timeout or 30000,
                 )
            return [response.body.decode("utf-8")]
        except Exception as e:
            self.logger.error(f"Scrapling single fetch failed: {e}")
            return [f"Error: {str(e)}"]

    async def _fetch_with_captcha(self, url: str, proxy: str | None) -> List[str]:
        """
        Handle CAPTCHA by pausing execution.
        """
        self.logger.info("Waiting for user to solve CAPTCHA...")

        async def captcha_waiter(page):
            print("Please solve the CAPTCHA in the browser window.")
            print("Once solved, press Enter in this console to continue...")
            await aioconsole.ainput()
            await page.wait_for_load_state('load', timeout=5000)

        try:
            response = await StealthyFetcher.async_fetch(
                url,
                headless=False, # Show browser
                proxy=proxy,
                page_action=captcha_waiter,
                network_idle=True,
                wait_for_selector="body",
                timeout=120000 # Increase timeout for manual solving (2 mins)
            )
            return [response.body.decode("utf-8")]
        except Exception as e:
            self.logger.error(f"Scrapling CAPTCHA fetch failed: {e}")
            return [f"Error: {str(e)}"]

    async def _crawl_multiple_pages(
        self,
        url: str,
        pages: str,
        url_pattern: str | None,
        proxy: str | None
    ) -> List[str]:
        """
        Crawl multiple pages using Scrapling Spider.
        """
        if not url_pattern:
            url_pattern = self.detect_url_pattern(url)

        page_numbers = self.parse_page_numbers(pages)
        urls = [
            self.apply_url_pattern(url, url_pattern, num) if url_pattern else url
            for num in page_numbers
        ]

        results = []

        # Capture variables for closure
        outer_headless = self.config.headless
        outer_proxy = proxy
        outer_timeout = self.config.timeout or 30000

        # Define a dynamic spider class
        class DynamicSpider(Spider):
            name = "dynamic_spider"
            start_urls = urls

            def configure_sessions(self, manager: SessionManager) -> None:
                from scrapling.fetchers import AsyncDynamicSession

                # Configure session with stealth options
                session = AsyncDynamicSession(
                    headless=outer_headless,
                    proxy=outer_proxy,
                    network_idle=True,
                    timeout=outer_timeout,
                )
                manager.add("default", session)

            async def parse(self, response: Response):
                # We want to yield the full HTML content
                yield {"content": response.body.decode("utf-8")}

        spider = DynamicSpider()

        # Run spider and collect results
        try:
            async for item in spider.stream():
                if "content" in item:
                    results.append(item["content"])
        except Exception as e:
            self.logger.error(f"Scrapling spider failed: {e}")
            results.append(f"Error: {str(e)}")

        return results

    # Helper methods copied from PlaywrightScraper for URL pattern logic
    def detect_url_pattern(self, url: str) -> Optional[str]:
        parsed_url = urlparse(url)
        query = parse_qs(parsed_url.query)
        for param, value in query.items():
            if value and value[0].isdigit():
                return f"{param}={{{param}}}"
        path_parts = parsed_url.path.split('/')
        for i, part in enumerate(path_parts):
            if part.isdigit():
                path_parts[i] = "{page}"
                return '/'.join(path_parts)
        return None

    def apply_url_pattern(self, base_url: str, pattern: str, page_num: int) -> str:
        parsed_url = urlparse(base_url)
        if '=' in pattern:
            query = parse_qs(parsed_url.query)
            param, value = pattern.split('=')
            query[param] = [value.format(**{param: page_num})]
            return urlunparse(parsed_url._replace(query=urlencode(query, doseq=True)))
        elif '{page}' in pattern:
            return urlunparse(parsed_url._replace(path=pattern.format(page=page_num)))
        else:
            return base_url

    def parse_page_numbers(self, pages: Optional[str]) -> List[int]:
        if not pages:
            return [1]
        page_numbers = []
        for part in pages.split(','):
            if '-' in part:
                start, end = map(int, part.split('-'))
                page_numbers.extend(range(start, end + 1))
            else:
                page_numbers.append(int(part))
        return sorted(set(page_numbers))

    async def extract(self, content: str) -> Dict[str, Any]:
        return {"raw_content": content}

    async def close(self) -> None:
        pass
