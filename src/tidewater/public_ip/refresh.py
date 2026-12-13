import httpx

from tidewater.core import http
from tidewater.core.config import PublicIpSettings
from tidewater.core.files import point_link, write_json
from tidewater.core.paths import Paths
from tidewater.public_ip import provider
from tidewater.public_ip.schema import PublicIp


async def refresh(
    paths: Paths, settings: PublicIpSettings, *, client: httpx.AsyncClient | None = None
) -> PublicIp:
    """Fetch both addresses, write cache/public-ip, ensure std/public-ip."""
    if client is None:
        async with http.client() as client:
            result = await provider.fetch(client)
    else:
        result = await provider.fetch(client)
    write_json(paths.public_ip_file, result)
    point_link(paths.public_ip_link, paths.public_ip_file)
    return result
