"""DNS resolution utilities with caching."""

import dns.resolver
import socket
from datetime import datetime, timedelta
from typing import Optional, Dict
import logging

logger = logging.getLogger(__name__)


class DNSResolver:
    """DNS resolver with caching capabilities."""
    
    def __init__(self, cache_ttl: int = 3600, timeout: int = 5):
        """Initialize DNS resolver.
        
        Args:
            cache_ttl: Cache TTL in seconds (default: 1 hour)
            timeout: DNS query timeout in seconds
        """
        self.cache_ttl = cache_ttl
        self.timeout = timeout
        self._cache: Dict[str, tuple[str, datetime]] = {}
        self.resolver = dns.resolver.Resolver()
        self.resolver.timeout = timeout
        self.resolver.lifetime = timeout
    
    def resolve(self, hostname: str) -> Optional[str]:
        """Resolve hostname to IP address with caching.
        
        Args:
            hostname: Hostname to resolve
            
        Returns:
            IP address string or None if resolution fails
        """
        # Check cache first
        if hostname in self._cache:
            ip, cached_at = self._cache[hostname]
            if datetime.utcnow() - cached_at < timedelta(seconds=self.cache_ttl):
                logger.debug(f"DNS cache hit for {hostname}: {ip}")
                return ip
            else:
                # Cache expired
                logger.debug(f"DNS cache expired for {hostname}")
                del self._cache[hostname]
        
        # Perform DNS lookup
        try:
            logger.info(f"Resolving DNS for {hostname}")
            
            # Try DNS resolution first
            try:
                answers = self.resolver.resolve(hostname, 'A')
                if answers:
                    ip = str(answers[0])
                    logger.info(f"Resolved {hostname} to {ip}")
                    self._cache[hostname] = (ip, datetime.utcnow())
                    return ip
            except dns.resolver.NXDOMAIN:
                logger.warning(f"Domain does not exist: {hostname}")
            except dns.resolver.NoAnswer:
                logger.warning(f"No A record found for: {hostname}")
            except dns.resolver.Timeout:
                logger.warning(f"DNS query timeout for: {hostname}")
            
            # Fallback to getaddrinfo
            try:
                result = socket.getaddrinfo(hostname, None, socket.AF_INET)
                if result:
                    ip = result[0][4][0]
                    logger.info(f"Resolved {hostname} to {ip} (via getaddrinfo)")
                    self._cache[hostname] = (ip, datetime.utcnow())
                    return ip
            except socket.gaierror as e:
                logger.error(f"Failed to resolve {hostname} via getaddrinfo: {e}")
            
            return None
            
        except Exception as e:
            logger.error(f"Unexpected error resolving {hostname}: {e}")
            return None
    
    def clear_cache(self) -> None:
        """Clear DNS resolution cache."""
        logger.info("Clearing DNS cache")
        self._cache.clear()
    
    def get_cache_stats(self) -> Dict[str, any]:
        """Get cache statistics.
        
        Returns:
            Dictionary with cache stats
        """
        now = datetime.utcnow()
        valid_entries = sum(
            1 for _, cached_at in self._cache.values()
            if now - cached_at < timedelta(seconds=self.cache_ttl)
        )
        
        return {
            'total_entries': len(self._cache),
            'valid_entries': valid_entries,
            'expired_entries': len(self._cache) - valid_entries,
            'cache_ttl': self.cache_ttl,
        }


# Global DNS resolver instance
_resolver: Optional[DNSResolver] = None


def get_resolver(cache_ttl: Optional[int] = None, timeout: Optional[int] = None) -> DNSResolver:
    """Get or create global DNS resolver instance.
    
    Args:
        cache_ttl: Optional cache TTL in seconds
        timeout: Optional timeout in seconds
        
    Returns:
        DNSResolver instance
    """
    global _resolver
    if _resolver is None:
        if cache_ttl is None or timeout is None:
            from .config import get_config
            config = get_config()
            cache_ttl = cache_ttl or config.dns_cache_ttl
            timeout = timeout or config.dns_timeout
        _resolver = DNSResolver(cache_ttl, timeout)
    return _resolver
