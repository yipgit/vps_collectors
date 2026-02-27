"""V.PS bandwidth collector using their REST API."""

import logging
from typing import Dict, Any, Optional
import base64
from datetime import datetime

from .base import BaseCollector, BandwidthData

logger = logging.getLogger(__name__)


class VPSCollector(BaseCollector):
    """Collector for V.PS (vps.hosting) using their REST API."""
    
    def _fetch_bandwidth(
        self,
        hostname: str,
        credentials: Dict[str, Any]
    ) -> BandwidthData:
        """Fetch bandwidth data from V.PS API.
        
        Args:
            hostname: VPS hostname
            credentials: Should contain:
                - api_url: API base URL (default: https://api.vps.hosting/v1)
                - username: Client area email (for Basic Auth or Token generation)
                - password: Client area password
                - token: JWT authentication token (optional, preferred)
                - method: 'api' (default) or 'vnstat_ssh'
            
        Returns:
            BandwidthData instance
        """
        api_url = credentials.get('api_url', 'https://api.vps.hosting/v1').rstrip('/')
        username = credentials.get('username')
        password = credentials.get('password')
        token = credentials.get('token')
        
        # Setup authentication headers
        headers = {
            'Accept': 'application/json',
            'Content-Type': 'application/json'
        }
        
        method = credentials.get('method', 'api')
        if method == 'vnstat_ssh':
             return self._fetch_via_vnstat(hostname, credentials)
             
        if token:
            headers['Authorization'] = f'Bearer {token}'
        elif username and password:
            auth_string = f"{username}:{password}"
            auth_bytes = auth_string.encode('utf-8')
            auth_b64 = base64.b64encode(auth_bytes).decode('utf-8')
            headers['Authorization'] = f'Basic {auth_b64}'
        else:
             raise ValueError("Missing credentials: either token or (username, password) required")

        logger.info(f"Requesting V.PS API for {hostname}: {api_url}")
        
        # 1. Get Service ID for the hostname
        # We need to list services to find the correct ID
        service_id = None
        service_info = None
        
        try:
            # Endpoint to list services/VPS
            response = self.session.get(
                f"{api_url}/param",  # 'param' or 'service' or 'vps' - adjusting based on common patterns
                # If this 404s, we need to try another endpoint.
                # V.PS documentation is sparse, but 'v1/service' is common.
                headers=headers,
                timeout=self.timeout
            )
            
            # If default fails, try /service
            if response.status_code == 404:
                 response = self.session.get(
                    f"{api_url}/service",
                    headers=headers,
                    timeout=self.timeout
                )
            
            response.raise_for_status()
            data = response.json()
            # DEBUG: Log the raw response content if needed
            logger.debug(f"V.PS API Response Status: {response.status_code}")
            logger.debug(f"V.PS API Raw Data: {data}")
            
            # Search for hostname in response
            # Expected structure: { "data": [ { "id": 1, "domain": "hostname", ... } ] }
            # OR { "services": [ ... ] } as seen in debug
            services = []
            if isinstance(data, dict):
                services = data.get('data', data.get('services', []))
            elif isinstance(data, list):
                services = data
            
            logger.debug(f"Parsed Services List: {services}")
            
            # Check if service_id is provided in credentials
            config_service_id = credentials.get('service_id')
            
            for s in services:
                # If service_id configured, match by ID
                if config_service_id and str(s.get('id')) == str(config_service_id):
                    service_id = s.get('id')
                    service_info = s
                    break
                
                # Check domain or hostname fields
                if s.get('domain') == hostname or s.get('hostname') == hostname:
                    service_id = s.get('id')
                    service_info = s
                    break
            
            if not service_id:
                logger.error(f"Available services in V.PS account: {[s.get('domain', s.get('hostname')) for s in services]}")
                raise ValueError(f"Hostname {hostname} not found in V.PS account")
                
            logger.info(f"Found V.PS service ID {service_id} for {hostname}")
            
            # 2. Get Bandwidth Data
            # Often included in service info, but might need separate call
            # { "bandwidth_usage": 12345, "bandwidth_limit": 100000, ... }
            
            # If explicit bandwidth endpoint exists:
            # response = self.session.get(f"{api_url}/service/{service_id}/bandwidth")
            
            # For now, utilize data from service listing if available, else fetch detail
            used_bytes = 0
            limit_bytes = 0
            
            # mapping fields
            if service_info:
                # Common field names
                used_bytes = float(service_info.get('bw_usage', service_info.get('bandwidth_usage', 0)))
                limit_bytes = float(service_info.get('bw_limit', service_info.get('bandwidth_limit', 0)))
            
            # If zeros, try specific endpoint
            if limit_bytes == 0:
                 detail_resp = self.session.get(
                    f"{api_url}/service/{service_id}",
                    headers=headers,
                    timeout=self.timeout
                 )
                 if detail_resp.status_code == 200:
                     detail = detail_resp.json().get('data', detail_resp.json())
                     logger.debug(f"V.PS Service Detail Data: {detail}")
                     used_bytes = float(detail.get('bw_usage', detail.get('bandwidth_usage', 0)))
                     limit_bytes = float(detail.get('bw_limit', detail.get('bandwidth_limit', 0)))

            # Convert to GB
            used_gb = used_bytes / 1024 / 1024 / 1024 if used_bytes > 0 else 0
            limit_gb = limit_bytes / 1024 / 1024 / 1024 if limit_bytes > 0 else 0
            
            percent = (used_gb / limit_gb * 100) if limit_gb > 0 else 0
            
            # extracted reset date
            reset_date = service_info.get('next_due_date', service_info.get('next_due'))
            
            return BandwidthData(
                hostname=hostname,
                vendor='vps',
                used_gb=used_gb,
                limit_gb=limit_gb,
                percent=percent,
                status='success',
                reset_date=reset_date
            )

        except Exception as e:
            logger.error(f"V.PS API error for {hostname}: {e}")
            raise

    def _fetch_via_vnstat(self, hostname: str, credentials: Dict[str, Any]) -> BandwidthData:
        """Delegate to VnstatSSHCollector."""
        from .vnstat_ssh import VnstatSSHCollector
        collector = VnstatSSHCollector(
            timeout=self.timeout,
            retry_attempts=self.retry_attempts,
            cache_ttl=self.cache_ttl
        )
        creds = dict(credentials)
        creds['_vendor'] = 'vps'
        return collector._fetch_bandwidth(hostname, creds)
