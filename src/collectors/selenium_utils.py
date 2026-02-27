"""Selenium utility functions for VPS handling."""
import logging
import os
import shutil
import platform
import subprocess
import re

import undetected_chromedriver as uc

logger = logging.getLogger(__name__)

# Module-level virtual display — started once, shared across all collectors.
_virtual_display = None


def _ensure_virtual_display():
    """Start an Xvfb virtual display if we're on Linux and DISPLAY is not set.

    Returns True if a display is available (real or virtual), False otherwise.
    """
    global _virtual_display

    if platform.system() != "Linux":
        return True  # Windows/Mac have native displays

    if os.environ.get("DISPLAY"):
        return True  # Already have a display (e.g. host with X11)

    if _virtual_display is not None:
        return _virtual_display.is_alive()

    try:
        from pyvirtualdisplay import Display
        _virtual_display = Display(visible=False, size=(1920, 1080))
        _virtual_display.start()
        logger.info(f"Started virtual display: {_virtual_display.display}")
        return True
    except Exception as e:
        logger.warning(f"Could not start virtual display: {e} — falling back to headless")
        return False


def get_chrome_version() -> int | None:
    """Detect Chrome/Chromium major version, cross-platform."""
    try:
        if platform.system() == "Windows":
            path = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
            if os.path.exists(path):
                cmd = f'(Get-Item "{path}").VersionInfo.ProductVersion'
                result = subprocess.check_output(
                    ["powershell", "-Command", cmd], text=True
                ).strip()
                if result:
                    return int(result.split(".")[0])
        else:
            for binary in ("chromium", "chromium-browser", "google-chrome"):
                bin_path = shutil.which(binary)
                if bin_path:
                    result = subprocess.check_output(
                        [bin_path, "--version"],
                        text=True,
                        stderr=subprocess.DEVNULL,
                    ).strip()
                    m = re.search(r"(\d+)\.\d+", result)
                    if m:
                        return int(m.group(1))
    except Exception as e:
        logger.debug(f"Failed to detect Chrome version: {e}")
    return None


def get_selenium_driver(headless: bool = True):
    """Return a Selenium WebDriver instance (Chrome/Chromium).

    On Linux inside Docker, a virtual X display (Xvfb) is started so Chrome
    can run in *non*-headless mode — this defeats Cloudflare's headless
    fingerprint detection.  headless=True is honoured on Windows/Mac where
    there is no need to bypass Cloudflare fingerprinting.
    """
    options = uc.ChromeOptions()
    version_main = get_chrome_version()
    if version_main:
        logger.info(f"Detected Chrome/Chromium version: {version_main}")

    # On Linux, try to get a virtual display so we can run non-headless.
    has_display = _ensure_virtual_display()
    run_headless = headless and not has_display  # non-headless when display available on Linux

    if run_headless:
        logger.info("Running Chrome in headless mode")
        options.add_argument("--headless=new")
    else:
        logger.info("Running Chrome with virtual display (non-headless — bypasses Cloudflare)")

    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1920,1080")
    options.add_argument("--disable-blink-features=AutomationControlled")

    # Prefer env-var paths; fall back to PATH lookup
    browser_executable_path = (
        os.environ.get("CHROME_BIN")
        or shutil.which("chromium")
        or shutil.which("chromium-browser")
        or shutil.which("google-chrome")
    )
    driver_executable_path = os.environ.get("CHROMEDRIVER_PATH") or shutil.which(
        "chromedriver"
    )

    if browser_executable_path and not os.path.exists(browser_executable_path):
        browser_executable_path = (
            shutil.which("chromium")
            or shutil.which("chromium-browser")
            or shutil.which("google-chrome")
        )

    # undetected-chromedriver needs write access to patch the driver binary.
    if driver_executable_path and os.path.exists(driver_executable_path):
        if not os.access(driver_executable_path, os.W_OK):
            tmp_dir = os.environ.get("TMP", os.environ.get("TEMP", "/tmp"))
            new_path = os.path.join(tmp_dir, "chromedriver_patched")
            if not os.path.exists(new_path):
                shutil.copy2(driver_executable_path, new_path)
            driver_executable_path = new_path

    logger.info(
        f"Chrome binary: {browser_executable_path}, driver: {driver_executable_path}"
    )

    try:
        driver = uc.Chrome(
            options=options,
            browser_executable_path=browser_executable_path,
            driver_executable_path=driver_executable_path,
            headless=False,           # always False — display presence controls visibility
            use_subprocess=True,
            version_main=version_main,
        )
        return driver
    except Exception as e:
        logger.error(f"Failed to initialize undetected_chromedriver: {e}")
        raise
