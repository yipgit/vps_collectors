"""Main aggregation logic to collect bandwidth from all configured VPSs."""

import logging
from typing import List, Dict, Any, Optional
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

from .config import get_config
from .models import BandwidthData
from .database import get_database
from .dns_resolver import get_resolver
from .collectors import RacknerdCollector, VPSCollector, DMITCollector, HostdareCollector, VnstatSSHCollector

logger = logging.getLogger(__name__)


class BandwidthAggregator:
    """Aggregates bandwidth data from all configured VPS vendors."""
    
    def __init__(self):
        """Initialize aggregator with config and collectors."""
        self.config = get_config()
        self.db = get_database()
        self.dns_resolver = get_resolver()
        
        # Initialize collectors
        self.collectors = {
            'racknerd': RacknerdCollector(
                timeout=self.config.api_timeout,
                retry_attempts=self.config.api_retry_attempts,
                cache_ttl=self.config.api_cache_ttl
            ),
            'vps': VPSCollector(
                timeout=self.config.api_timeout,
                retry_attempts=self.config.api_retry_attempts,
                cache_ttl=self.config.api_cache_ttl
            ),
            'dmit': DMITCollector(
                timeout=self.config.api_timeout,
                retry_attempts=self.config.api_retry_attempts,
                cache_ttl=self.config.api_cache_ttl
            ),
            'hostdare': HostdareCollector(
                timeout=self.config.api_timeout,
                retry_attempts=self.config.api_retry_attempts,
                cache_ttl=self.config.api_cache_ttl
            ),
        }
    
    def collect_single_vps(
        self,
        vps_config: Dict[str, Any],
        resolve_dns: bool = True
    ) -> Dict[str, Any]:
        """Collect bandwidth data for a single VPS.
        
        Args:
            vps_config: VPS configuration from config file
            resolve_dns: Whether to resolve DNS
            
        Returns:
            Dictionary with bandwidth data and metadata
        """
        hostname = vps_config['hostname']
        vendor = vps_config['vendor'].lower()
        credentials = dict(vps_config['credentials'])
        
        # Merge top-level config fields into credentials for collector access
        for key in ('method', 'bandwidth_limit_gb', 'reset_day'):
            if key in vps_config and key not in credentials:
                credentials[key] = vps_config[key]
        
        logger.info(f"Collecting bandwidth for {hostname} (vendor: {vendor})")
        
        # Resolve DNS
        ip_address = None
        if resolve_dns:
            ip_address = self.dns_resolver.resolve(hostname)
            if ip_address:
                logger.info(f"Resolved {hostname} to {ip_address}")
            else:
                logger.warning(f"Failed to resolve DNS for {hostname}")
        
        # Check if vendor is enabled
        if not self.config.is_vendor_enabled(vendor):
            logger.warning(f"Vendor {vendor} is disabled in configuration")
            return {
                'hostname': hostname,
                'vendor': vendor,
                'ip': ip_address,
                'status': 'failed',
                'error': f'Vendor {vendor} is disabled'
            }
        
        # Get collector
        collector = self.collectors.get(vendor)
        if not collector:
            logger.error(f"Unknown vendor: {vendor}")
            return {
                'hostname': hostname,
                'vendor': vendor,
                'ip': ip_address,
                'status': 'failed',
                'error': f'Unknown vendor: {vendor}'
            }
        
        # Collect bandwidth data
        try:
            bandwidth_data = collector.collect_usage(hostname, credentials)
            
            # Save to database
            self.db.save_bandwidth_data(bandwidth_data, ip_address)
            
            # Build response
            result = bandwidth_data.to_dict()
            result['ip'] = ip_address
            
            return result
            
        except Exception as e:
            logger.error(f"Error collecting bandwidth for {hostname}: {e}", exc_info=True)
            return {
                'hostname': hostname,
                'vendor': vendor,
                'ip': ip_address,
                'status': 'failed',
                'error': str(e)
            }
    
    def collect_all(
        self,
        parallel: bool = True,
        max_workers: int = 5
    ) -> Dict[str, Any]:
        """Collect bandwidth data from all configured VPSs.
        
        Args:
            parallel: Whether to collect in parallel
            max_workers: Maximum number of parallel workers
            
        Returns:
            Dictionary with aggregated results
        """
        vpss = self.config.vpss
        
        if not vpss:
            logger.warning("No VPSs configured")
            return {
                'timestamp': datetime.utcnow().isoformat(),
                'total_vps_count': 0,
                'successful_count': 0,
                'failed_count': 0,
                'vpss': []
            }
        
        logger.info(f"Collecting bandwidth for {len(vpss)} VPS(s)")
        
        results = []
        
        if parallel and len(vpss) > 1:
            # Parallel collection
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                future_to_vps = {
                    executor.submit(self.collect_single_vps, vps): vps
                    for vps in vpss
                }
                
                for future in as_completed(future_to_vps):
                    try:
                        result = future.result()
                        results.append(result)
                    except Exception as e:
                        vps = future_to_vps[future]
                        logger.error(f"Exception collecting {vps['hostname']}: {e}")
                        results.append({
                            'hostname': vps['hostname'],
                            'vendor': vps['vendor'],
                            'status': 'failed',
                            'error': str(e)
                        })
        else:
            # Sequential collection
            for vps in vpss:
                result = self.collect_single_vps(vps)
                results.append(result)
        
        # Calculate summary statistics
        successful_count = sum(1 for r in results if r.get('status') == 'success')
        failed_count = len(results) - successful_count
        
        return {
            'timestamp': datetime.utcnow().isoformat(),
            'total_vps_count': len(results),
            'successful_count': successful_count,
            'failed_count': failed_count,
            'vpss': results
        }
    
    def get_single_vps_history(
        self,
        hostname: str,
        days: int = 30
    ) -> Dict[str, Any]:
        """Get historical bandwidth data for a single VPS.
        
        Args:
            hostname: VPS hostname
            days: Number of days of history
            
        Returns:
            Dictionary with historical data
        """
        records = self.db.get_history(hostname, days)
        
        return {
            'hostname': hostname,
            'days': days,
            'record_count': len(records),
            'history': [record.to_dict() for record in records]
        }
