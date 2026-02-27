"""Racknerd bandwidth collector — supports SolusVM API, vnstat SSH, and Selenium."""

import logging
import re
import threading
import time
from typing import Dict, Any
from .base import BaseCollector, BandwidthData

logger = logging.getLogger(__name__)

# Serialize all Selenium login attempts so two parallel RackNerd collectors don't
# race on chromedriver patching or trigger rate-limits by hitting /login twice at once.
_selenium_lock = threading.Lock()


class RacknerdCollector(BaseCollector):
    """Collector for Racknerd VPS.

    Supported methods:
        - solusvm_api: SolusVM Client API (if you have key+hash)
        - vnstat_ssh: SSH into VPS and query vnstat
        - selenium (default): WHMCS web scraping via Selenium

    Method priority when no explicit method set:
        1. solusvm_api (if api_key + api_hash present)
        2. vnstat_ssh (if ssh_host present)
        3. selenium (fallback)
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)

    def _fetch_bandwidth(
        self,
        hostname: str,
        credentials: Dict[str, Any]
    ) -> BandwidthData:
        """Fetch bandwidth data using the best available method."""
        method = credentials.get('method')

        # Auto-detect method if not explicitly set
        if not method:
            if credentials.get('api_key') and credentials.get('api_hash'):
                method = 'solusvm_api'
            elif credentials.get('ssh_host'):
                method = 'vnstat_ssh'
            else:
                method = 'selenium'

        logger.info(f"RackNerd collector using method: {method} for {hostname}")

        if method == 'solusvm_api':
            panel_url = credentials.get('panel_url', 'https://nerdvm.racknerd.com').rstrip('/')
            return self._fetch_via_api(hostname, panel_url, credentials['api_key'], credentials['api_hash'])
        elif method == 'vnstat_ssh':
            return self._fetch_via_vnstat(hostname, credentials)
        elif method == 'selenium':
            panel_url = credentials.get('panel_url', 'https://my.racknerd.com').rstrip('/')
            username = credentials.get('username')
            password = credentials.get('password')
            if not (username and password):
                raise ValueError("selenium method requires username and password")
            return self._fetch_via_selenium(hostname, panel_url, username, password)
        else:
            raise ValueError(f"Unknown method '{method}' for RackNerd. Use 'solusvm_api', 'vnstat_ssh', or 'selenium'.")

    def _fetch_via_vnstat(self, hostname: str, credentials: Dict[str, Any]) -> BandwidthData:
        """Delegate to VnstatSSHCollector."""
        from .vnstat_ssh import VnstatSSHCollector
        collector = VnstatSSHCollector(
            timeout=self.timeout,
            retry_attempts=self.retry_attempts,
            cache_ttl=self.cache_ttl
        )
        creds = dict(credentials)
        creds['_vendor'] = 'racknerd'
        return collector._fetch_bandwidth(hostname, creds)

    def _fetch_via_api(self, hostname: str, panel_url: str, key: str, hash: str) -> BandwidthData:
        """Fetch via SolusVM Client API."""
        import requests
        logger.info(f"Fetching Racknerd bandwidth via SolusVM API for {hostname}")

        url = f"{panel_url.rstrip('/')}/api/client/command.php"
        params = {
            'key': key,
            'hash': hash,
            'action': 'info',
            'ipaddr': 'true',
            'hdd': 'true',
            'mem': 'true',
            'bw': 'true'
        }

        try:
            response = requests.get(url, params=params, timeout=self.timeout)
            response.raise_for_status()
            content = response.text

            if '<status>success</status>' not in content:
                raise ValueError(f"API Error: {content}")

            import xml.etree.ElementTree as ET
            root = ET.fromstring(content)
            bw_str = root.find('bw').text
            bw_parts = bw_str.split(',')

            if len(bw_parts) >= 4:
                used_bytes = float(bw_parts[0])
                total_bytes = float(bw_parts[2])

                used_gb = used_bytes / 1024 / 1024 / 1024
                limit_gb = total_bytes / 1024 / 1024 / 1024
                percent = (used_gb / limit_gb * 100) if limit_gb > 0 else 0

                return BandwidthData(
                    hostname=hostname,
                    vendor='racknerd',
                    used_gb=used_gb,
                    limit_gb=limit_gb,
                    percent=percent,
                    status='success'
                )
        except Exception as e:
            raise ValueError(f"API Request Failed: {e}")

        raise ValueError("Unexpected API response format")

    def _fetch_via_selenium(
        self,
        hostname: str,
        panel_url: str,
        username: str,
        password: str,
    ) -> BandwidthData:
        """Fetch via Selenium — serialized via module-level lock.

        Uses a threading.Lock so that two parallel RackNerd collectors don't:
        - Race on the chromedriver binary (Text file busy)
        - Hammer the /login endpoint simultaneously (429 rate limit)

        Flow:
          1. Navigate to site — undetected_chromedriver + Xvfb solve Cloudflare naturally.
          2. Wait for Cloudflare "Just a moment" to clear.
          3. Fill the username/password form and submit.
          4. Wait for redirect away from /login (up to 20s).
          5. Load the services page; find the product detail link.
          6. Load the product detail page; read JS-rendered bandwidth spans.
        """
        from .selenium_utils import get_selenium_driver
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support.ui import WebDriverWait
        from selenium.webdriver.support import expected_conditions as EC
        import socket

        logger.info(f"Fetching RackNerd bandwidth via Selenium for {hostname} (waiting for lock)")
        with _selenium_lock:
            logger.info(f"Selenium lock acquired for {hostname}")
            return self._run_selenium(
                hostname, panel_url, username, password,
                get_selenium_driver, By, WebDriverWait, EC, socket
            )

    def _run_selenium(self, hostname, panel_url, username, password,
                      get_selenium_driver, By, WebDriverWait, EC, socket):
        """Inner Selenium execution (called while holding _selenium_lock)."""
        if not panel_url.startswith('http'):
            panel_url = f"https://{panel_url}"
        elif panel_url.startswith('http://'):
            panel_url = panel_url.replace('http://', 'https://')

        is_whmcs = 'my.racknerd.com' in panel_url
        start_url = f"{panel_url}/clientarea.php" if is_whmcs else f"{panel_url}/login.php"

        driver = get_selenium_driver()
        try:
            # ── Step 1: Navigate — let uc + Xvfb solve Cloudflare ────────────────
            logger.info(f"Navigating to {start_url}")
            driver.get(start_url)

            # ── Step 2: Wait for Cloudflare to clear ─────────────────────────────
            for _ in range(30):
                title = driver.title.lower()
                if 'just a moment' not in title and 'cloudflare' not in title:
                    break
                time.sleep(1)
            else:
                logger.warning("Cloudflare challenge did not clear in 30s")

            logger.info(f"Past Cloudflare. Title='{driver.title}' URL={driver.current_url}")

            # ── Step 3: Form login ────────────────────────────────────────────────
            on_login = (
                'login' in driver.current_url.lower()
                or 'login' in driver.title.lower()
                or 'sign in' in driver.title.lower()
            )
            if on_login:
                logger.info("On login page — filling form")
                try:
                    user_field = WebDriverWait(driver, 15).until(
                        EC.presence_of_element_located((By.NAME, 'username'))
                    )
                    pass_field = driver.find_element(By.NAME, 'password')
                    # Use JS to set values + trigger events (more reliable than send_keys on some WHMCS builds)
                    driver.execute_script(
                        "arguments[0].value = arguments[1]; arguments[0].dispatchEvent(new Event('input'));",
                        user_field, username
                    )
                    driver.execute_script(
                        "arguments[0].value = arguments[1]; arguments[0].dispatchEvent(new Event('input'));",
                        pass_field, password
                    )
                    # Submit the form directly (avoid click detection)
                    driver.execute_script("arguments[0].closest('form').submit();", user_field)
                    logger.info("Login form submitted — waiting for redirect")
                except Exception as e:
                    logger.error(f"Failed to fill login form: {e}")

            # ── Step 4: Wait for redirect away from /login ────────────────────────
            deadline = time.time() + 20
            while time.time() < deadline:
                if 'login' not in driver.current_url.lower():
                    break
                time.sleep(1)

            if 'login' in driver.current_url.lower():
                driver.save_screenshot('/tmp/racknerd_login_fail.png')
                with open('/tmp/racknerd_login_fail.html', 'w', encoding='utf-8') as f:
                    f.write(driver.page_source)
                raise ValueError(
                    "WHMCS login failed — check username/password in servers.yaml"
                )
            logger.info(f"Login successful — now at: {driver.current_url}")

            # ── Step 5: Find service row on services page ─────────────────────────
            try:
                service_ip = socket.gethostbyname(hostname)
            except Exception:
                service_ip = None

            services_url = (
                f"{panel_url}/clientarea.php?action=services"
                if is_whmcs else f"{panel_url}/"
            )
            driver.get(services_url)
            time.sleep(3)

            logger.info(f"Looking for service {hostname} (IP: {service_ip})")
            if 'login' in driver.current_url.lower():
                raise ValueError("Redirected back to login after navigating to services page")

            target_url = None
            rows = driver.find_elements(By.TAG_NAME, 'tr')
            for row in rows:
                text = row.text
                if hostname in text or (service_ip and service_ip in text):
                    try:
                        link = row.find_element(By.CSS_SELECTOR, "a[href*='productdetails']")
                        target_url = link.get_attribute('href')
                        break
                    except Exception:
                        continue

            if not target_url:
                with open('/tmp/racknerd_notservice_debug.html', 'w', encoding='utf-8') as f:
                    f.write(driver.page_source)
                raise ValueError(
                    f"Service {hostname} (IP: {service_ip}) not found — "
                    f"debug HTML at /tmp/racknerd_notservice_debug.html"
                )

            # ── Step 6: Product detail page — read JS-rendered bandwidth spans ────
            logger.info(f"Loading product page: {target_url}")
            driver.get(target_url)
            time.sleep(5)  # Allow JS to populate bandwidth spans

            # Try the specific bandwidth spans first
            used_gb = limit_gb = None
            try:
                span1 = driver.find_element(By.ID, 'displaybandwidthbarInfoSpan1')
                span2 = driver.find_element(By.ID, 'displaybandwidthbarInfoSpan2')
                used_text = span1.text.strip()
                limit_text = span2.text.strip()
                logger.info(f"Bandwidth spans: used={used_text!r} limit={limit_text!r}")

                def parse_size(s):
                    m = re.search(r'([\d.]+)\s*(GB|MB|KB|TB)', s, re.IGNORECASE)
                    if not m:
                        return None
                    val, unit = float(m.group(1)), m.group(2).upper()
                    if 'TB' in unit: return val * 1024
                    if 'GB' in unit: return val
                    if 'MB' in unit: return val / 1024
                    if 'KB' in unit: return val / 1024 / 1024
                    return val

                used_gb = parse_size(used_text)
                limit_gb = parse_size(limit_text)
            except Exception as e:
                logger.debug(f"Could not read bandwidth spans: {e}")

            if used_gb is None or limit_gb is None:
                # Fall back: regex scan the full page text
                body_text = driver.find_element(By.TAG_NAME, 'body').text
                match = re.search(
                    r'([\d.]+)\s*(GB|MB|KB|TB)\s*(?:of|/)\s*([\d.]+)\s*(GB|MB|KB|TB)',
                    body_text, re.IGNORECASE
                )
                if match:
                    def _to_gb(val, unit):
                        unit = unit.upper()
                        if 'TB' in unit: return val * 1024
                        if 'GB' in unit: return val
                        if 'MB' in unit: return val / 1024
                        if 'KB' in unit: return val / 1024 / 1024
                        return val
                    used_gb = _to_gb(float(match.group(1)), match.group(2))
                    limit_gb = _to_gb(float(match.group(3)), match.group(4))

            if used_gb is not None and limit_gb is not None:
                percent = (used_gb / limit_gb * 100) if limit_gb > 0 else 0
                return BandwidthData(
                    hostname=hostname,
                    vendor='racknerd',
                    used_gb=used_gb,
                    limit_gb=limit_gb,
                    percent=percent,
                    status='success'
                )

            driver.save_screenshot('/tmp/racknerd_parse_fail.png')
            with open('/tmp/racknerd_parse_fail.html', 'w', encoding='utf-8') as f:
                f.write(driver.page_source)
            raise ValueError(
                f"Could not parse bandwidth data for {hostname} — "
                f"debug files saved to /tmp/racknerd_parse_fail.*"
            )

        except Exception as e:
            logger.error(f"Selenium error for {hostname}: {e}")
            raise
        finally:
            driver.quit()
