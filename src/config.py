"""Configuration management for VPS Traffic Collector."""

import os
import yaml
from typing import Dict, List, Any, Optional


class Config:
    """Application configuration loader and manager."""
    
    def __init__(self, config_path: str = "config.yaml"):
        """Initialize configuration from YAML file.
        
        Args:
            config_path: Path to the YAML configuration file
        """
        self.config_path = config_path
        self._config: Dict[str, Any] = {}
        self.load()
    
    def load(self) -> None:
        """Load configuration from YAML file."""
        if not os.path.exists(self.config_path):
            raise FileNotFoundError(
                f"Configuration file not found: {self.config_path}. "
                f"Please copy config.yaml.example to config.yaml and configure it."
            )
        
        with open(self.config_path, 'r', encoding='utf-8') as f:
            self._config = yaml.safe_load(f)
            
        # Load external VPS config if specified
        vps_config_path = self._config.get('vps_config_path')
        if vps_config_path:
            # Handle relative paths relative to main config
            if not os.path.isabs(vps_config_path):
                base_dir = os.path.dirname(os.path.abspath(self.config_path))
                vps_config_path = os.path.join(base_dir, vps_config_path)
            
            if os.path.exists(vps_config_path):
                with open(vps_config_path, 'r', encoding='utf-8') as f:
                    vps_config = yaml.safe_load(f)
                    if vps_config and 'vpss' in vps_config:
                        self._config['vpss'] = vps_config['vpss']
            else:
                # If configured but missing, log warning (or should we fail?)
                # For now, let's allow it to be missing and rely on validation
                pass
        
        self._validate()
    
    def _validate(self) -> None:
        """Validate required configuration fields."""
        required_sections = ['app', 'database', 'vpss']
        for section in required_sections:
            if section not in self._config:
                raise ValueError(f"Missing required configuration section: {section}")
        
        if 'vpss' not in self._config:
            self._config['vpss'] = []

        if not self._config['vpss']:
            # It's possible the user hasn't configured any VPS yet
            # raise ValueError("At least one VPS must be configured in 'vpss' section")
            # Let's allow empty for now to make initial setup easier
            pass
        
        # Validate each VPS configuration
        for idx, vps in enumerate(self._config['vpss']):
            if 'hostname' not in vps:
                raise ValueError(f"VPS at index {idx} is missing 'hostname'")
            if 'vendor' not in vps:
                raise ValueError(f"VPS '{vps.get('hostname')}' is missing 'vendor'")
            if 'credentials' not in vps:
                raise ValueError(f"VPS '{vps.get('hostname')}' is missing 'credentials'")
    
    @property
    def app_host(self) -> str:
        """Get application host."""
        return self._config.get('app', {}).get('host', '0.0.0.0')
    
    @property
    def app_port(self) -> int:
        """Get application port."""
        return self._config.get('app', {}).get('port', 5000)
    
    @property
    def app_debug(self) -> bool:
        """Get debug mode setting."""
        return self._config.get('app', {}).get('debug', False)
    
    @property
    def database_path(self) -> str:
        """Get database path."""
        return self._config.get('database', {}).get('path', 'data/bandwidth.db')
    
    @property
    def dns_cache_ttl(self) -> int:
        """Get DNS cache TTL in seconds."""
        return self._config.get('dns', {}).get('cache_ttl', 3600)
    
    @property
    def dns_timeout(self) -> int:
        """Get DNS query timeout in seconds."""
        return self._config.get('dns', {}).get('timeout', 5)
    
    @property
    def api_timeout(self) -> int:
        """Get API request timeout in seconds."""
        return self._config.get('api', {}).get('timeout', 30)
    
    @property
    def api_retry_attempts(self) -> int:
        """Get number of API retry attempts."""
        return self._config.get('api', {}).get('retry_attempts', 3)
    
    @property
    def api_cache_ttl(self) -> int:
        """Get API response cache TTL in seconds."""
        return self._config.get('api', {}).get('cache_ttl', 300)
    
    @property
    def vpss(self) -> List[Dict[str, Any]]:
        """Get list of VPS configurations."""
        return self._config.get('vpss', [])
    
    def get_vps_by_hostname(self, hostname: str) -> Optional[Dict[str, Any]]:
        """Get VPS configuration by hostname.
        
        Args:
            hostname: VPS hostname to search for
            
        Returns:
            VPS configuration dict or None if not found
        """
        for vps in self.vpss:
            if vps.get('hostname') == hostname:
                return vps
        return None
    
    def get_vendor_settings(self, vendor: str) -> Dict[str, Any]:
        """Get vendor-specific settings.
        
        Args:
            vendor: Vendor name (vps, racknerd, dmit)
            
        Returns:
            Vendor settings dict
        """
        vendors = self._config.get('vendors', {})
        return vendors.get(vendor, {})
    
    def is_vendor_enabled(self, vendor: str) -> bool:
        """Check if a vendor is enabled.
        
        Args:
            vendor: Vendor name
            
        Returns:
            True if vendor is enabled
        """
        return self.get_vendor_settings(vendor).get('enabled', True)


# Global config instance
_config: Optional[Config] = None


def get_config(config_path: str = "config.yaml") -> Config:
    """Get or create global configuration instance.
    
    Args:
        config_path: Path to configuration file
        
    Returns:
        Config instance
    """
    global _config
    if _config is None:
        _config = Config(config_path)
    return _config
