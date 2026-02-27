"""Hostdare bandwidth collector — supports vnstat SSH (preferred), SolusVM API, and Selenium fallback."""

import logging
import time
from typing import Dict, Any, Optional
import re
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from .base import BaseCollector, BandwidthData

logger = logging.getLogger(__name__)


class HostdareCollector(BaseCollector):
    """Collector for Hostdare VPS.
    
    Supported methods:
        - vnstat_ssh (default): SSH into VPS and query vnstat
        - solusvm_api: SolusVM Client API (if Hostdare enables it)
        - selenium: Web scraping via Selenium (legacy fallback)
    """
    
    def _fetch_bandwidth(
        self,
        hostname: str,
        credentials: Dict[str, Any]
    ) -> BandwidthData:
        """Fetch bandwidth data using the configured method."""
        method = credentials.get('method', 'vnstat_ssh')
        
        if method == 'vnstat_ssh':
            return self._fetch_via_vnstat(hostname, credentials)
        elif method == 'solusvm_api':
            api_key = credentials.get('api_key')
            api_hash = credentials.get('api_hash')
            panel_url = credentials.get('panel_url', 'https://manage.hostdare.com').rstrip('/')
            if not (api_key and api_hash):
                raise ValueError("solusvm_api method requires api_key and api_hash")
            return self._fetch_via_api(hostname, panel_url, api_key, api_hash)
        elif method == 'selenium':
            panel_url = credentials.get('panel_url', 'https://manage.hostdare.com').rstrip('/')
            username = credentials.get('username')
            password = credentials.get('password')
            if not (username and password):
                raise ValueError("selenium method requires username and password")
            return self._fetch_via_selenium(hostname, panel_url, username, password, credentials)
        else:
            raise ValueError(f"Unknown method '{method}' for Hostdare. Use 'vnstat_ssh', 'solusvm_api', or 'selenium'.")
    
    def _fetch_via_vnstat(self, hostname: str, credentials: Dict[str, Any]) -> BandwidthData:
        """Delegate to VnstatSSHCollector."""
        from .vnstat_ssh import VnstatSSHCollector
        collector = VnstatSSHCollector(
            timeout=self.timeout,
            retry_attempts=self.retry_attempts,
            cache_ttl=self.cache_ttl
        )
        creds = dict(credentials)
        creds['_vendor'] = 'hostdare'
        return collector._fetch_bandwidth(hostname, creds)

    def _fetch_via_api(self, hostname: str, panel_url: str, key: str, hash: str) -> BandwidthData:
        """Fetch via SolusVM Client API."""
        logger.info(f"Fetching Hostdare bandwidth via API for {hostname}")
        import requests
        
        url = f"{panel_url}/api/client/command.php"
        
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
                    vendor='hostdare',
                    used_gb=used_gb,
                    limit_gb=limit_gb,
                    percent=percent,
                    status='success'
                )
        except Exception as e:
             raise ValueError(f"API Failed: {e}")
        
        raise ValueError("Unexpected API response format")

    def _fetch_via_selenium(self, hostname: str, panel_url: str, username: str, password: str, credentials: Dict[str, Any]) -> BandwidthData:
        """Fetch via Selenium web scraping (legacy fallback)."""
        from .selenium_utils import get_selenium_driver
        
        logger.info(f"Fetching Hostdare bandwidth via Selenium for {hostname}")
        
        target_login_url = f"{panel_url}/login.php"

        driver = get_selenium_driver()
        
        try:
            # Login
            driver.get(target_login_url)
            time.sleep(5)
            
            logger.info(f"Hostdare Login Check: URL={driver.current_url}, Title={driver.title}")
            
            if "login" in driver.current_url.lower() or "login" in driver.title.lower():
                logger.info("Hostdare: Detected login page, attempting login...")
                try:
                    try:
                        user_input = WebDriverWait(driver, 10).until(
                            EC.presence_of_element_located((By.NAME, "username"))
                        )
                    except:
                        try:
                             user_input = driver.find_element(By.NAME, "email")
                        except:
                             user_input = driver.find_element(By.ID, "inputEmail")

                    try:
                        pass_input = driver.find_element(By.NAME, "password")
                    except:
                        pass_input = driver.find_element(By.ID, "inputPassword")
                    
                    user_input.clear()
                    user_input.send_keys(username)
                    pass_input.clear()
                    pass_input.send_keys(password)
                    
                    try:
                        btn = driver.find_element(By.CSS_SELECTOR, "input[type='submit']")
                        btn.click()
                    except:
                        try:
                            btn = driver.find_element(By.ID, "login")
                            btn.click()
                        except:
                            pass_input.submit()
                    
                    time.sleep(5)
                    
                except Exception as e:
                    logger.error(f"Login interaction failed: {e}")
                    with open("hostdare_login_fail.html", "w", encoding="utf-8") as f:
                        f.write(driver.page_source)
            else:
                logger.info("Hostdare: Did not detect login page (might be already logged in?)")
            
            if "recaptcha" in driver.page_source.lower() or "captcha" in driver.page_source.lower():
                logger.warning("Captcha detected. Selenium might fail if not solved.")
                
            from urllib.parse import urlparse
            current_url = driver.current_url
            parsed = urlparse(current_url)
            base_url = f"{parsed.scheme}://{parsed.netloc}"
            
            services_url = f"{base_url}/clientarea.php?action=services"
            driver.get(services_url)
            time.sleep(10) # Longer wait for Cloudflare/Loading
            
            # Check if still on Cloudflare
            if "challenge" in driver.current_url.lower() or "cloudflare" in driver.page_source.lower():
                logger.info("Cloudflare challenge detected, attempting click...")
                try:
                    # Look for the Turnstile iframe
                    WebDriverWait(driver, 10).until(EC.presence_of_element_located((By.XPATH, "//iframe[contains(@src, 'challenges.cloudflare.com')]")))
                    iframe = driver.find_element(By.XPATH, "//iframe[contains(@src, 'challenges.cloudflare.com')]")
                    driver.switch_to.frame(iframe)
                    checkbox = WebDriverWait(driver, 10).until(EC.element_to_be_clickable((By.XPATH, "//input[@type='checkbox']")))
                    driver.execute_script("arguments[0].click();", checkbox)
                    logger.info("Clicked Cloudflare Turnstile checkbox")
                    driver.switch_to.default_content()
                    time.sleep(10)
                except Exception as cf_e:
                    logger.warning(f"Cloudflare click failed or not found: {cf_e}")
                    driver.switch_to.default_content()
                    time.sleep(15) # Wait anyway
            
            import socket
            try:
                service_ip = socket.gethostbyname(hostname)
            except:
                service_ip = None
                
            logger.info(f"Looking for service {hostname} (IP: {service_ip})")

            # Priority 1: Match by Service ID if provided
            service_id = credentials.get('service_id')
            target_url = None
            
            if service_id:
                target_url = f"{base_url}/clientarea.php?action=productdetails&id={service_id}"
                logger.info(f"Using configured Hostdare service ID: {service_id}")
            else:
                rows = driver.find_elements(By.TAG_NAME, "tr")
                for row in rows:
                    text = row.text.lower()
                    # Check for hostname or IP in the row text (case insensitive)
                    if (hostname.lower() in text) or (service_ip and service_ip in text):
                        try:
                            link = row.find_element(By.CSS_SELECTOR, "a[href*='productdetails']")
                            target_url = link.get_attribute("href")
                            logger.info(f"Found Hostdare service link: {target_url}")
                            break
                        except:
                            continue
                
                if not target_url:
                     # Last resort: search for any productdetails link if there is only one service
                     links = driver.find_elements(By.CSS_SELECTOR, "a[href*='productdetails']")
                     if len(links) == 1:
                         target_url = links[0].get_attribute("href")
                         logger.info(f"Found unique product link (fallback): {target_url}")
            
            if not target_url:
                 with open("hostdare_services_debug.html", "w", encoding="utf-8") as f:
                     f.write(driver.page_source)
                 driver.save_screenshot("hostdare_services_debug.png")
                 raise ValueError(f"Service {hostname} (IP: {service_ip}) not found in account")
            
            driver.get(target_url)
            time.sleep(8) # Wait for page load
            
            page_text = driver.find_element(By.TAG_NAME, "body").text
            match = re.search(r'(\d+(?:\.\d+)?)\s*(GB|MB|KB)\s*(?:/|of)\s*(\d+(?:\.\d+)?)\s*(GB|MB|KB)', page_text, re.IGNORECASE)
            
            if match:
                 val1 = float(match.group(1))
                 unit1 = match.group(2).upper()
                 val2 = float(match.group(3))
                 unit2 = match.group(4).upper()
                 
                 def to_gb(val, unit):
                    if 'TB' in unit: return val * 1024
                    if 'GB' in unit: return val
                    if 'MB' in unit: return val / 1024
                    if 'KB' in unit: return val / 1024 / 1024
                    return val

                 used_gb = to_gb(val1, unit1)
                 limit_gb = to_gb(val2, unit2)
                 percent = (used_gb / limit_gb * 100) if limit_gb > 0 else 0
                 
                 return BandwidthData(
                     hostname=hostname,
                     vendor='hostdare',
                     used_gb=used_gb,
                     limit_gb=limit_gb,
                     percent=percent,
                     status='success'
                 )
            
            driver.save_screenshot("hostdare_fail.png")
            raise ValueError("Could not parse data or login failed (Captcha?)")
            
        except Exception as e:
            logger.error(f"Selenium error: {e}")
            raise
        finally:
            driver.quit()
