import logging
from dataclasses import dataclass, field
from typing import Literal

import httpx

from tidewater.core import http
from tidewater.core.config import PublicIpSettings
from tidewater.core.errors import RefreshError
from tidewater.core.files import point_link, read_json, write_json
from tidewater.core.paths import Paths
from tidewater.public_ip import provider
from tidewater.public_ip.schema import PublicIp

log = logging.getLogger(__name__)

type Family = Literal["ipv4", "ipv6"]


@dataclass
class Carry:
    """Keeps an address through a few failed lookups of its family (daemon only).

    Without it one failed v4 lookup flips the current ip to v6 and back, and
    location and weather follow.
    """

    limit: int = 2
    failures: dict[Family, int] = field(default_factory=lambda: {"ipv4": 0, "ipv6": 0})

    def apply(self, new: PublicIp, old: PublicIp | None) -> PublicIp:
        kept: dict[Family, object] = {}
        for family in ("ipv4", "ipv6"):
            if getattr(new, family) is not None:
                self.failures[family] = 0
                continue
            self.failures[family] += 1
            previous = getattr(old, family) if old else None
            if previous is not None and self.failures[family] <= self.limit:
                log.info(
                    "%s lookup failed (%d of %d), keeping %s",
                    family, self.failures[family], self.limit, previous,
                )  # fmt: skip
                kept[family] = previous
        return new.model_copy(update=kept)


async def refresh(
    paths: Paths,
    settings: PublicIpSettings,
    *,
    client: httpx.AsyncClient | None = None,
    carry: Carry | None = None,
) -> PublicIp:
    """Fetch both addresses, write cache/public-ip, ensure std/public-ip."""
    if client is None:
        async with http.client() as client:
            result = await provider.fetch(client)
    else:
        result = await provider.fetch(client)
    if carry is not None:
        try:
            old = read_json(paths.public_ip_file, PublicIp)
        except RefreshError:
            old = None
        result = carry.apply(result, old)
    write_json(paths.public_ip_file, result)
    point_link(paths.public_ip_link, paths.public_ip_file)
    return result
