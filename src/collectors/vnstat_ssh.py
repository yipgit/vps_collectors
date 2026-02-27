"""VPS bandwidth collector using SSH + vnstat."""

import json
import logging
from datetime import datetime
from typing import Dict, Any, Optional

import paramiko

from .base import BaseCollector, BandwidthData

logger = logging.getLogger(__name__)


class VnstatSSHCollector(BaseCollector):
    """Collector that SSHes into VPS and reads vnstat JSON output.
    
    This is the most reliable collection method — it bypasses all vendor
    portals, Cloudflare, CAPTCHAs, and browser automation. It reads
    actual kernel-level traffic stats via vnstat.
    
    Requirements on the target VPS:
        - vnstat installed and running (apt install vnstat)
        - SSH key-based access configured
    """
    
    def _fetch_bandwidth(
        self,
        hostname: str,
        credentials: Dict[str, Any]
    ) -> BandwidthData:
        """Fetch bandwidth via SSH + vnstat.
        
        Args:
            hostname: VPS hostname
            credentials: Should contain:
                - ssh_host: SSH host (IP or hostname, defaults to hostname)
                - ssh_port: SSH port (default: 22)
                - ssh_user: SSH username (default: root)
                - ssh_key_path: Path to SSH private key
                - ssh_password: SSH password (fallback if no key)
                - interface: Network interface to monitor (default: auto-detect)
                - bandwidth_limit_gb: Monthly bandwidth limit from plan
                - reset_day: Day of month when bandwidth resets (default: 1)
                
        Returns:
            BandwidthData instance
        """
        ssh_host = credentials.get('ssh_host', hostname)
        ssh_port = int(credentials.get('ssh_port', 22))
        ssh_user = credentials.get('ssh_user', 'root')
        ssh_key_path = credentials.get('ssh_key_path')
        ssh_password = credentials.get('ssh_password')
        interface = credentials.get('interface')  # None = auto-detect
        bandwidth_limit_gb = float(credentials.get('bandwidth_limit_gb', 0))
        reset_day = int(credentials.get('reset_day', 1))
        
        # Determine vendor from credentials or default
        vendor = credentials.get('_vendor', 'vnstat')
        
        logger.info(f"Fetching bandwidth via SSH+vnstat for {hostname} ({ssh_user}@{ssh_host}:{ssh_port})")
        
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        
        try:
            # Connect
            connect_kwargs = {
                'hostname': ssh_host,
                'port': ssh_port,
                'username': ssh_user,
                'timeout': self.timeout,
            }
            
            if ssh_key_path:
                connect_kwargs['key_filename'] = ssh_key_path
            elif ssh_password:
                connect_kwargs['password'] = ssh_password
            else:
                # Try default key locations
                connect_kwargs['look_for_keys'] = True
            
            client.connect(**connect_kwargs)
            logger.debug(f"SSH connected to {ssh_host}")
            
            # Build vnstat command
            if interface:
                cmd = f"vnstat --json m -i {interface}"
            else:
                cmd = "vnstat --json m"
            
            logger.debug(f"Running: {cmd}")
            stdin, stdout, stderr = client.exec_command(cmd, timeout=self.timeout)
            
            output = stdout.read().decode('utf-8').strip()
            errors = stderr.read().decode('utf-8').strip()
            
            if (not output) or ("command not found" in errors.lower()) or ("not found" in errors.lower()):
                if "command not found" in errors.lower() or "not found" in errors.lower() or not output:
                    if ssh_user == 'root':
                        logger.info(f"vnstat not found on {hostname}. Attempting auto-install...")
                        # Run install command
                        install_stdin, install_stdout, install_stderr = client.exec_command("apt update && apt install -y vnstat && vnstat -u", timeout=120)
                        install_stdout.read() # wait for completion
                        
                        # Try running it again
                        try:
                            stdin, stdout, stderr = client.exec_command(cmd, timeout=self.timeout)
                        except (paramiko.SSHException, EOFError):
                            logger.info("Connection lost after install, reconnecting...")
                            client.connect(**connect_kwargs)
                            stdin, stdout, stderr = client.exec_command(cmd, timeout=self.timeout)
                            
                        output = stdout.read().decode('utf-8').strip()
                        errors = stderr.read().decode('utf-8').strip()
                        
                        if not output:
                            raise ValueError(f"vnstat not found on {hostname} even after install attempt. stderr: {errors}")
                    else:
                        raise ValueError(f"vnstat is not installed on {hostname}. Please install it using: apt update && apt install -y vnstat")
            
            if not output:
                raise ValueError(f"vnstat returned empty output. stderr: {errors}")
            
            # Parse JSON
            vnstat_data = json.loads(output)
            
            # Extract current month's traffic
            rx_bytes, tx_bytes = self._extract_current_month(vnstat_data, reset_day)
            
            # Convert to GB
            rx_gb = rx_bytes / (1024 ** 3)
            tx_gb = tx_bytes / (1024 ** 3)
            used_gb = rx_gb + tx_gb
            
            # Calculate percentage against configured limit
            percent = (used_gb / bandwidth_limit_gb * 100) if bandwidth_limit_gb > 0 else 0
            
            logger.info(
                f"vnstat result for {hostname}: "
                f"RX={rx_gb:.2f}GB TX={tx_gb:.2f}GB "
                f"Total={used_gb:.2f}GB / {bandwidth_limit_gb:.0f}GB ({percent:.1f}%)"
            )
            
            return BandwidthData(
                hostname=hostname,
                vendor=vendor,
                used_gb=used_gb,
                limit_gb=bandwidth_limit_gb,
                percent=percent,
                in_gb=rx_gb,
                out_gb=tx_gb,
                status='success',
            )
            
        except paramiko.AuthenticationException as e:
            logger.error(f"SSH authentication failed for {ssh_host}: {e}")
            raise ValueError(f"SSH authentication failed: {e}")
        except paramiko.SSHException as e:
            logger.error(f"SSH error for {ssh_host}: {e}")
            raise ValueError(f"SSH error: {e}")
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse vnstat JSON: {e}")
            raise ValueError(f"vnstat JSON parse error: {e}")
        finally:
            client.close()
    
    def _extract_current_month(
        self,
        vnstat_data: Dict[str, Any],
        reset_day: int = 1
    ) -> tuple:
        """Extract current month's RX and TX bytes from vnstat JSON.
        
        vnstat --json m returns data structured as:
        {
            "vnstatversion": "2.x",
            "jsonversion": "2",
            "interfaces": [{
                "name": "eth0",
                "traffic": {
                    "month": [
                        {"id": 1, "date": {"year": 2024, "month": 2},
                         "rx": 123456789, "tx": 987654321}
                    ]
                }
            }]
        }
        
        Args:
            vnstat_data: Parsed vnstat JSON
            reset_day: Day of month when bandwidth resets
            
        Returns:
            Tuple of (rx_bytes, tx_bytes)
        """
        interfaces = vnstat_data.get('interfaces', [])
        if not interfaces:
            raise ValueError("No interfaces found in vnstat data")
        
        # Use the first interface (usually eth0 or ens3)
        iface = interfaces[0]
        iface_name = iface.get('name', 'unknown')
        logger.debug(f"Using interface: {iface_name}")
        
        traffic = iface.get('traffic', {})
        months = traffic.get('month', [])
        
        if not months:
            logger.warning(f"No monthly data available for interface {iface_name}. Returning 0 used bandwidth.")
            return 0, 0
        
        now = datetime.utcnow()
        
        if reset_day == 1:
            # Simple case: billing cycle matches calendar month
            # Use the most recent month entry
            current_month = months[-1]
        else:
            # Billing cycle spans two calendar months
            # e.g., reset_day=15 means cycle is 15th to 14th
            # If today is before reset_day, we need previous + current month
            # If today is on/after reset_day, we need current month from reset_day
            #
            # vnstat reports per calendar month, so for mid-month resets
            # we sum partial months. However vnstat --json m only gives
            # monthly totals, not daily. For a rough estimate, use the
            # latest month entry.
            logger.warning(
                f"reset_day={reset_day} (mid-month billing). "
                f"vnstat monthly totals may not align exactly with billing cycle. "
                f"Consider using reset_day=1 for best accuracy."
            )
            current_month = months[-1]
        
        rx_bytes = current_month.get('rx', 0)
        tx_bytes = current_month.get('tx', 0)
        
        date_info = current_month.get('date', {})
        logger.debug(
            f"Month data: {date_info.get('year')}-{date_info.get('month'):02d}, "
            f"RX={rx_bytes}, TX={tx_bytes}"
        )
        
        return rx_bytes, tx_bytes
