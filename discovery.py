"""Announce VINYL on the local network (Bonjour / mDNS, service type _vinyl._tcp),
so apps such as a TV client find the dashboard without typing an IP address.

Optional: without the zeroconf package, or with VINYL_BONJOUR=off, nothing is announced.
"""
from __future__ import annotations

import logging
import os
import socket

log = logging.getLogger('vinyl.discovery')

SERVICE_TYPE = '_vinyl._tcp.local.'


def local_addresses() -> list[str]:
    """The IPv4 addresses other devices can reach this machine at."""
    found = set()
    try:
        # no packet is sent: this only asks the OS which interface would route outside
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(('192.0.2.1', 9))
            found.add(probe.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.add(info[4][0])
    except OSError:
        pass
    return sorted(a for a in found if not a.startswith('127.'))


def service_properties(version: str, station: str) -> dict[str, str]:
    # TXT record: what a client needs before its first request
    return {'version': version, 'station': station[:60], 'path': '/', 'audio': '/audio', 'status': '/api/status'}


def announce(name: str, port: int, version: str, station: str):
    """Start announcing; returns a handle with .close(), or None when not possible."""
    if os.environ.get('VINYL_BONJOUR', '').lower() in ('off', '0', 'false', 'no'):
        return None
    try:
        from zeroconf import ServiceInfo, Zeroconf
    except ImportError:
        log.info('Bonjour: zeroconf not installed, VINYL is not announced on the network')
        return None
    addresses = local_addresses()
    if not addresses:
        log.info('Bonjour: no network address found')
        return None
    host = socket.gethostname().split('.')[0]
    info = ServiceInfo(SERVICE_TYPE, f'{name} ({host}).{SERVICE_TYPE}', port=port,
                       addresses=[socket.inet_aton(a) for a in addresses],
                       properties=service_properties(version, station), server=f'{host}.local.')
    try:
        zc = Zeroconf()
        zc.register_service(info, allow_name_change=True)
    except Exception as err:          # never let discovery stop the dashboard
        log.warning('Bonjour announcement failed: %s', err)
        return None
    log.info('Bonjour: announced as "%s" on %s:%d', info.name, ', '.join(addresses), port)

    class Handle:
        def close(self):
            try:
                zc.unregister_service(info)
            finally:
                zc.close()
    return Handle()
