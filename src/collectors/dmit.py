"""DMIT bandwidth collector — supports vnstat SSH (preferred) and Selenium fallback."""

import logging
import re
import time
from typing import Dict, Any, Optional
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

from .base import BaseCollector, BandwidthData

logger = logging.getLogger(__name__)


class DMITCollector(BaseCollector):
    """Collector for DMIT VPS.
    
    Supported methods:
        - vnstat_ssh (default): SSH into VPS and query vnstat
        - selenium: Web scraping via Selenium (legacy fallback)
    """
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

    def _fetch_bandwidth(
        self,
        hostname: str,
        credentials: Dict[str, Any]
    ) -> BandwidthData:
        """Fetch bandwidth data using the configured method."""
        method = credentials.get('method', 'vnstat_ssh')
        
        if method == 'vnstat_ssh':
            return self._fetch_via_vnstat(hostname, credentials)
        elif method == 'selenium':
            return self._fetch_via_selenium(hostname, credentials)
        else:
            raise ValueError(f"Unknown method '{method}' for DMIT. Use 'vnstat_ssh' or 'selenium'.")
    
    def _fetch_via_vnstat(self, hostname: str, credentials: Dict[str, Any]) -> BandwidthData:
        """Delegate to VnstatSSHCollector."""
        from .vnstat_ssh import VnstatSSHCollector
        collector = VnstatSSHCollector(
            timeout=self.timeout,
            retry_attempts=self.retry_attempts,
            cache_ttl=self.cache_ttl
        )
        # Pass vendor name through credentials
        creds = dict(credentials)
        creds['_vendor'] = 'dmit'
        return collector._fetch_bandwidth(hostname, creds)
    
    def _fetch_via_selenium(self, hostname: str, credentials: Dict[str, Any]) -> BandwidthData:
        """Fetch bandwidth data by scraping DMIT client portal (legacy)."""
        from .selenium_utils import get_selenium_driver
        
        portal_url = credentials.get('portal_url', 'https://www.dmit.io/clientarea.php')
        username = credentials.get('username')
        password = credentials.get('password')
        service_id = credentials.get('service_id')
        
        if not all([username, password]):
            raise ValueError("Missing required credentials: username, password")
            
        driver = get_selenium_driver()
        
        try:
            logger.info(f"Fetching DMIT bandwidth via Selenium for {hostname}")
            driver.get(portal_url)
            
            # Improved Turnstile Handling
            try:
                # Wait for potential Turnstile iframe
                WebDriverWait(driver, 10).until(EC.presence_of_element_located((By.XPATH, "//iframe[contains(@src, 'challenges.cloudflare.com')]")))
                iframe = driver.find_element(By.XPATH, "//iframe[contains(@src, 'challenges.cloudflare.com')]")
                logger.info("Cloudflare Turnstile challenge detected, attempting click...")
                driver.switch_to.frame(iframe)
                checkbox = WebDriverWait(driver, 10).until(EC.element_to_be_clickable((By.XPATH, "//input[@type='checkbox']")))
                driver.execute_script("arguments[0].click();", checkbox)
                logger.info("Clicked Cloudflare checkbox")
                driver.switch_to.default_content()
                time.sleep(10)
            except Exception as e:
                logger.debug(f"Cloudflare Turnstile not found or clicked failed: {e}")
                driver.switch_to.default_content()
                time.sleep(15) 
            
            # Login
            if "login" in driver.current_url or "Login" in driver.title:
                logger.info("Logging into DMIT...")
                
                try:
                    user_input = WebDriverWait(driver, 10).until(
                         EC.presence_of_element_located((By.NAME, "username"))
                    )
                    pass_input = driver.find_element(By.NAME, "password")
                    
                    user_input.clear()
                    user_input.send_keys(username)
                    pass_input.clear()
                    pass_input.send_keys(password)
                    
                    try:
                        btn = driver.find_element(By.ID, "login")
                        btn.click()
                    except:
                        pass_input.submit()
                        
                    time.sleep(5)
                    
                except Exception as e:
                    logger.error(f"Failed during DMIT login interaction: {e}")
            
            # Navigate to Service
            service_id = credentials.get('service_id')
            if service_id:
                target_url = f"https://www.dmit.io/clientarea.php?action=productdetails&id={service_id}"
                logger.info(f"Using configured DMIT service ID: {service_id}")
                driver.get(target_url)
            else:
                driver.get("https://www.dmit.io/clientarea.php?action=services")
                time.sleep(5)
                
                import socket
                try:
                    service_ip = socket.gethostbyname(hostname)
                except:
                    service_ip = None
                
                logger.info(f"Looking for service {hostname} (IP: {service_ip})")

                rows = driver.find_elements(By.TAG_NAME, "tr")
                found = False
                for row in rows:
                    text = row.text.lower()
                    if hostname.lower() in text or (service_ip and service_ip in text):
                        try:
                            if "terminated" in text or "cancelled" in text:
                                continue
                            link = row.find_element(By.CSS_SELECTOR, "a[href*='productdetails']")
                            target_url = link.get_attribute("href")
                            logger.info(f"Found DMIT service link: {target_url}")
                            driver.get(target_url)
                            found = True
                            break
                        except:
                            continue
                
                if not found:
                    with open("dmit_services_fail.html", "w", encoding="utf-8") as f:
                        f.write(driver.page_source)
                    driver.save_screenshot("dmit_services_fail.png")
                    raise ValueError(f"Service {hostname} (IP: {service_ip}) not found")
                    
            time.sleep(3)
            
            # Parse
            page_text = driver.find_element(By.TAG_NAME, "body").text
            
            match = re.search(r'(\d+(?:\.\d+)?)\s*(GB|MB|TB)\s*(?:/|of)\s*(\d+(?:\.\d+)?)\s*(GB|MB|TB)', page_text, re.IGNORECASE)
            
            used_gb = 0
            limit_gb = 0
            percent = 0
            
            if match:
                 val1 = float(match.group(1))
                 unit1 = match.group(2).upper()
                 val2 = float(match.group(3))
                 unit2 = match.group(4).upper()
                 
                 def to_gb(val, unit):
                     if 'TB' in unit: return val * 1024
                     if 'GB' in unit: return val
                     if 'MB' in unit: return val / 1024
                     return val
                 
                 used_gb = to_gb(val1, unit1)
                 limit_gb = to_gb(val2, unit2)
                 percent = (used_gb / limit_gb * 100) if limit_gb > 0 else 0
            
            # Reset Date
            reset_date = None
            date_match = re.search(r'Next Due Date\s*[:\n]+\s*(\d{2}/\d{2}/\d{4}|\d{4}-\d{2}-\d{2})', page_text, re.IGNORECASE)
            if date_match:
                 reset_date = date_match.group(1)
            
            return BandwidthData(
                hostname=hostname,
                vendor='dmit',
                used_gb=used_gb,
                limit_gb=limit_gb,
                percent=percent,
                status='success',
                reset_date=reset_date
            )
            
        except Exception as e:
            logger.error(f"Selenium error: {e}")
            driver.save_screenshot("dmit_fail.png")
            raise
        finally:
            driver.quit()
