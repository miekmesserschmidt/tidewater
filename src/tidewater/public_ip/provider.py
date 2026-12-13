"""ipify: one request per address family."""

import asyncio
import logging
from ipaddress import IPv4Address, IPv6Address

import httpx

from tidewater.core.errors import ProviderError
from tidewater.core.files import now
from tidewater.core.http import get_json, url
from tidewater.public_ip.schema import PublicIp

IPV4_URL = "https://api.ipify.org"
IPV6_URL = "https://api6.ipify.org"

log = logging.getLogger(__name__)


async def _lookup[A: (IPv4Address, IPv6Address)](
    client: httpx.AsyncClient, url: str, family: type[A]
) -> A | str:
    """The address, or the reason the lookup failed."""
    try:
        data = await get_json(client, url, {"format": "json"})
    except ProviderError as e:
        return str(e)
    try:
        return family(data["ip"])
    except KeyError, TypeError, ValueError:
        # api6 answers with a v4 address on a host without v6.
        return f"{url}: no {family.__name__[:4].lower()} address in {data!r}"


async def fetch(client: httpx.AsyncClient) -> PublicIp:
    v4, v6 = await asyncio.gather(
        _lookup(client, url("IPV4", IPV4_URL), IPv4Address),
        _lookup(client, url("IPV6", IPV6_URL), IPv6Address),
    )
    for reason in (v4, v6):
        if isinstance(reason, str):
            log.info("%s", reason)
    if isinstance(v4, str) and isinstance(v6, str):
        raise ProviderError(f"no public ip: {v4}; {v6}")
    return PublicIp(
        ipv4=None if isinstance(v4, str) else v4,
        ipv6=None if isinstance(v6, str) else v6,
        age=now(),
    )
