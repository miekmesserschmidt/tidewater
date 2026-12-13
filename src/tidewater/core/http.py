"""The one HTTP client all providers use (§3.4)."""

from typing import Any

import httpx

from tidewater import __version__
from tidewater.core.errors import ProviderError

TIMEOUT = 10.0


def client(transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=TIMEOUT,
        headers={"User-Agent": f"tidewater/{__version__}"},
        transport=transport,
    )


async def get_json(
    client: httpx.AsyncClient, url: str, params: dict[str, Any] | None = None
) -> Any:
    try:
        response = await client.get(url, params=params)
    except httpx.TimeoutException:
        raise ProviderError(f"{url}: timed out") from None
    except httpx.HTTPError as e:
        raise ProviderError(f"{url}: {e}") from None
    if not response.is_success:
        raise ProviderError(f"{url}: HTTP {response.status_code}")
    try:
        return response.json()
    except ValueError:
        raise ProviderError(f"{url}: response is not JSON") from None
