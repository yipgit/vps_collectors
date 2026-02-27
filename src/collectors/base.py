"""Base collector class with common functionality."""

import time
import logging
from abc import ABC, abstractmethod
from datetime import datetime, timedelta
from typing import Optional, Dict, Any
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from ..models import BandwidthData

logger = logging.getLogger(__name__)


class BaseCollector(ABC):
    """Abstract base class for bandwidth collectors."""
    
    def __init__(
        self,
        timeout: int = 30,
        retry_attempts: int = 3,
        cache_ttl: int = 300,
        success_cache_ttl: int = 14400,
    ):
        """Initialize base collector.
        
        Args:
            timeout: Request timeout in seconds
            retry_attempts: Number of retry attempts
            cache_ttl: Cache TTL in seconds (used for failed/unknown results)
            success_cache_ttl: Cache TTL in seconds for successful results (default 4 hours)
        """
        self.timeout = timeout
        self.retry_attempts = retry_attempts
        self.cache_ttl = cache_ttl
        self.success_cache_ttl = success_cache_ttl
        # Cache stores (BandwidthData, cached_at, ttl_seconds)
        self._cache: Dict[str, tuple[BandwidthData, datetime, int]] = {}
        
        # Setup requests session with retries
        self.session = requests.Session()
        retry_strategy = Retry(
            total=retry_attempts,
            backoff_factor=1,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["HEAD", "GET", "POST", "PUT", "DELETE", "OPTIONS", "TRACE"]
        )
        adapter = HTTPAdapter(max_retries=retry_strategy)
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)
    
    @abstractmethod
    def _fetch_bandwidth(
        self,
        hostname: str,
        credentials: Dict[str, Any]
    ) -> BandwidthData:
        """Fetch bandwidth data from vendor API.
        
        This method must be implemented by subclasses.
        
        Args:
            hostname: VPS hostname
            credentials: Vendor-specific credentials
            
        Returns:
            BandwidthData instance
        """
        pass
    
    def collect_usage(
        self,
        hostname: str,
        credentials: Dict[str, Any],
        use_cache: bool = True
    ) -> BandwidthData:
        """Collect bandwidth usage with caching and error handling.
        
        Args:
            hostname: VPS hostname
            credentials: Vendor-specific credentials
            use_cache: Whether to use cached data
            
        Returns:
            BandwidthData instance
        """
        # Check cache
        if use_cache and hostname in self._cache:
            data, cached_at, entry_ttl = self._cache[hostname]
            age = datetime.utcnow() - cached_at
            if age < timedelta(seconds=entry_ttl):
                logger.debug(
                    f"Cache hit for {hostname} "
                    f"(age {int(age.total_seconds())}s / ttl {entry_ttl}s)"
                )
                return data
            else:
                logger.debug(f"Cache expired for {hostname}")
                del self._cache[hostname]
        
        # Fetch fresh data
        try:
            logger.info(f"Fetching bandwidth data for {hostname}")
            data = self._fetch_bandwidth(hostname, credentials)
            
            # Cache successful results for the longer success TTL
            if data.status == "success":
                self._cache[hostname] = (data, datetime.utcnow(), self.success_cache_ttl)
                logger.info(
                    f"Cached success for {hostname} "
                    f"(TTL {self.success_cache_ttl}s / "
                    f"{self.success_cache_ttl // 3600}h "
                    f"{(self.success_cache_ttl % 3600) // 60}m)"
                )
            
            return data
            
        except requests.exceptions.Timeout:
            logger.error(f"Timeout fetching bandwidth for {hostname}")
            return BandwidthData(
                hostname=hostname,
                vendor=self.__class__.__name__.replace('Collector', '').lower(),
                used_gb=0,
                limit_gb=0,
                percent=0,
                status="failed",
                error="Request timeout"
            )
        except requests.exceptions.ConnectionError as e:
            logger.error(f"Connection error for {hostname}: {e}")
            return BandwidthData(
                hostname=hostname,
                vendor=self.__class__.__name__.replace('Collector', '').lower(),
                used_gb=0,
                limit_gb=0,
                percent=0,
                status="failed",
                error=f"Connection error: {str(e)}"
            )
        except Exception as e:
            logger.error(f"Error fetching bandwidth for {hostname}: {e}", exc_info=True)
            return BandwidthData(
                hostname=hostname,
                vendor=self.__class__.__name__.replace('Collector', '').lower(),
                used_gb=0,
                limit_gb=0,
                percent=0,
                status="failed",
                error=str(e)
            )
    
    def clear_cache(self) -> None:
        """Clear the response cache."""
        logger.info(f"Clearing cache for {self.__class__.__name__}")
        self._cache.clear()
    
    def get_cache_stats(self) -> Dict[str, Any]:
        """Get cache statistics.
        
        Returns:
            Dictionary with cache stats
        """
        now = datetime.utcnow()
        valid_entries = sum(
            1 for _, cached_at, entry_ttl in self._cache.values()
            if now - cached_at < timedelta(seconds=entry_ttl)
        )
        
        return {
            'collector': self.__class__.__name__,
            'total_entries': len(self._cache),
            'valid_entries': valid_entries,
            'expired_entries': len(self._cache) - valid_entries,
            'cache_ttl': self.cache_ttl,
            'success_cache_ttl': self.success_cache_ttl,
        }
