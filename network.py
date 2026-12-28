"""Network connectivity verification for router controller"""

import ssl
import subprocess
import urllib.request
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from .logger import Logger


class NetworkChecker:
    """Network connectivity verification"""
    
    def __init__(self, logger: 'Logger', target_network: str):
        self.logger = logger
        self.target_network = target_network
    
    @staticmethod
    def _en_interfaces() -> list:
        out = subprocess.run(['ifconfig', '-l'], capture_output=True, text=True).stdout.split()
        return [i for i in out if i.startswith('en')]

    def lan_router_ip(self) -> Optional[str]:
        """The router address the home network itself handed this Mac (DHCP), on any
        Wi-Fi or Ethernet port. A VPN changes DNS and the default route, never this."""
        for iface in self._en_interfaces():
            ip = subprocess.run(['ipconfig', 'getoption', iface, 'router'],
                                capture_output=True, text=True).stdout.strip()
            if ip:
                self.logger.debug(f"LAN router on {iface}: {ip}")
                return ip
        return None

    def is_netgear(self, ip: str) -> bool:
        """True when https://<ip>/ serves a Netgear admin page (the router may sit behind another one)."""
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE  # self-signed cert
        try:
            with urllib.request.urlopen(f"https://{ip}/", timeout=4, context=ctx) as r:
                return 'netgear' in r.read(20000).decode(errors='ignore').lower()
        except Exception as e:
            self.logger.debug(f"{ip} is not answering as a Netgear: {e}")
            return False

    def route_interface(self, ip: str) -> Optional[str]:
        out = subprocess.run(['route', '-n', 'get', ip], capture_output=True, text=True).stdout
        for line in out.splitlines():
            if line.strip().startswith('interface:'):
                return line.split(':', 1)[1].strip()
        return None

    def is_router_behind_vpn(self, router_ip: Optional[str]) -> bool:
        """A VPN only matters if it captures traffic to the router itself. Many VPNs
        (NordVPN with LAN access on) leave the home network alone, so check the route
        to the router rather than whether some VPN is up."""
        if router_ip is None:
            return self.is_vpn_connected()
        iface = self.route_interface(router_ip) or ''
        if iface.startswith(('utun', 'ipsec', 'ppp', 'tun', 'tap')):
            self.logger.warning(f"Traffic to the router ({router_ip}) goes through VPN interface {iface} "
                                "- allow local network access in the VPN, or disconnect it")
            return True
        self.logger.debug(f"Router {router_ip} reached directly via {iface or 'unknown'}")
        return False

    def is_vpn_connected(self) -> bool:
        """Check if VPN is currently connected (fallback when the router address is unknown)"""
        try:
            result = subprocess.run([
                'scutil', '--nc', 'list'
            ], capture_output=True, text=True)
            
            if result.returncode == 0:
                vpn_connected = 'Connected' in result.stdout
                if vpn_connected:
                    self.logger.warning("VPN connection detected - please disconnect VPN and try again")
                else:
                    self.logger.debug("No VPN connection detected")
                return vpn_connected
            else:
                self.logger.debug("Could not check VPN status")
                return False
        except Exception as e:
            self.logger.debug(f"VPN check failed: {e}")
            return False
    
    def is_connected_to_target_network(self) -> bool:
        """Check if connected to target WiFi network or wired connection"""
        try:
            # Check WiFi connection on macOS (try common WiFi interfaces)
            wifi_interfaces = ['en0', 'en1']
            for interface in wifi_interfaces:
                try:
                    wifi_result = subprocess.run([
                        'networksetup', '-getairportnetwork', interface
                    ], capture_output=True, text=True)
                    
                    if wifi_result.returncode == 0:
                        current_network = wifi_result.stdout.strip()
                        if self.target_network in current_network:
                            self.logger.info(f"Connected to target WiFi on {interface}: {current_network}")
                            return True
                except:
                    continue
            
            # Check all ethernet interfaces for wired connection
            # Get list of all network interfaces
            ifconfig_result = subprocess.run(['ifconfig'], capture_output=True, text=True)
            if ifconfig_result.returncode != 0:
                self.logger.warning("Failed to get network interface list")
                return False
            
            # Parse interfaces and check each ethernet interface
            interfaces = []
            lines = ifconfig_result.stdout.split('\n')
            for line in lines:
                if line and not line.startswith('\t') and not line.startswith(' '):
                    interface_name = line.split(':')[0]
                    if interface_name.startswith('en'):  # Ethernet interfaces
                        interfaces.append(interface_name)
            
            self.logger.debug(f"Found ethernet interfaces: {interfaces}")
            
            for interface in interfaces:
                try:
                    wired_result = subprocess.run([
                        'ifconfig', interface
                    ], capture_output=True, text=True)
                    
                    if wired_result.returncode == 0:
                        output = wired_result.stdout
                        # Check if interface is active and has an IP
                        if ("status: active" in output and "inet " in output) or \
                           ("flags=" in output and "UP" in output and "inet " in output):
                            # Extract IP to verify it's in router subnet
                            for line in output.split('\n'):
                                if 'inet ' in line and not '127.0.0.1' in line:
                                    ip_info = line.strip()
                                    self.logger.info(f"Connected via wired ethernet on {interface}: {ip_info}")
                                    return True
                except:
                    continue
            
            self.logger.warning("Not connected to target network or wired connection")
            return False
            
        except Exception as e:
            self.logger.error(f"Network check failed: {e}")
            return False