"""The one place that decides which IP address a request came from.

Anyone can send X-Forwarded-For, so it counts only when the direct peer is a
proxy listed in TRUSTED_PROXIES. X-Real-IP and Forwarded are never read.
"""

import ipaddress
import logging
from functools import lru_cache

from fastapi import Request

from mtc.config import settings

logger = logging.getLogger(__name__)

Address = ipaddress.IPv4Address | ipaddress.IPv6Address
Network = ipaddress.IPv4Network | ipaddress.IPv6Network

_warned = False


@lru_cache(maxsize=8)
def trusted_networks(value: str) -> tuple[Network, ...]:
    """Parse TRUSTED_PROXIES. Raises ValueError on anything doubtful."""
    networks = []
    for entry in filter(None, (e.strip() for e in value.split(","))):
        try:
            network = ipaddress.ip_network(entry, strict=False)
        except ValueError:
            raise ValueError(f"TRUSTED_PROXIES: {entry!r} is not an IP address or range") from None
        if network.prefixlen == 0:
            raise ValueError(f"TRUSTED_PROXIES: {entry} would trust everyone")
        networks.append(network)
    return tuple(networks)


def _parse(value: str) -> Address | None:
    """An address from a header or socket, with any port removed."""
    value = value.strip()
    if value.startswith("["):  # [2001:db8::1]:443
        value = value[1:].partition("]")[0]
    elif value.count(":") == 1:  # 192.0.2.1:443
        value = value.partition(":")[0]
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return None
    # ::ffff:10.0.0.1 is 10.0.0.1, seen through an IPv6 socket.
    return getattr(address, "ipv4_mapped", None) or address


def _trusted(address: Address, networks: tuple[Network, ...]) -> bool:
    return any(address in network for network in networks)


def get_client_ip(request: Request) -> str:
    """The direct peer, or the visitor it vouches for if it is a trusted proxy.

    Each proxy adds the address it heard from at the right, so reading from the
    right, the first address that is not ours is the visitor. Anything further
    left was written by them.
    """
    host = request.client.host if request.client else ""
    client = _parse(host)
    if client is None:
        return host[:64] or "unknown"

    networks = trusted_networks(settings.trusted_proxies)
    # A header can be sent several times. All of them count, in order.
    forwarded = ",".join(request.headers.getlist("x-forwarded-for"))
    if not forwarded:
        return str(client)
    if not _trusted(client, networks):
        _warn_once(client)
        return str(client)
    for hop in reversed(forwarded.split(",")):
        address = _parse(hop)
        if address is None:
            break  # not written by a proxy of ours: keep the last one we know
        client = address
        if not _trusted(address, networks):
            break
    return str(client)


def ip_group(ip: str) -> str:
    """What to count limits against. One IPv6 customer gets a whole /64, so
    counting single addresses would let them start afresh at will."""
    address = _parse(ip)
    if isinstance(address, ipaddress.IPv6Address):
        return str(ipaddress.ip_network((address.packed, 64), strict=False))
    return ip


def _warn_once(peer: Address) -> None:
    """Help whoever set up a proxy and forgot the setting. Once per process, as
    anybody can send the header."""
    global _warned
    if not _warned:
        _warned = True
        logger.warning(
            "Ignored X-Forwarded-For from %s, which is not in TRUSTED_PROXIES. If that is your "
            "own proxy, add it: until then everyone behind it shares one set of IP limits.",
            peer,
        )
