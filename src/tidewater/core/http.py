"""The one HTTP client all providers use (§3.4)."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx

from tidewater import __version__
from tidewater.core.errors import ProviderError

TIMEOUT = 10.0


def url(name: str, default: str) -> str:
    """A provider URL; `TIDEWATER_{name}_URL` overrides it (for the end-to-end test only)."""
    return os.environ.get(f"TIDEWATER_{name}_URL", default)


def client(transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=TIMEOUT,
        headers={"User-Agent": f"tidewater/{__version__}"},
        transport=transport,
    )


@asynccontextmanager
async def session(given: httpx.AsyncClient | None = None) -> AsyncIterator[httpx.AsyncClient]:
    """`given` if there is one (tests), else a new client closed on exit."""
    if given is not None:
        yield given
    else:
        async with client() as c:
            yield c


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
        reason = ""
        try:
            body = response.json()
            if isinstance(body, dict):
                reason = body.get("reason") or body.get("message") or ""
        except ValueError:
            pass
        raise ProviderError(f"{url}: HTTP {response.status_code}{f': {reason}' if reason else ''}")
    try:
        return response.json()
    except ValueError:
        raise ProviderError(f"{url}: response is not JSON") from None


async def get_bytes(client: httpx.AsyncClient, url: str, label: str) -> bytes:
    """The body of `url`. Errors name `label`, never the URL: it may hold a secret token."""
    try:
        response = await client.get(url, follow_redirects=True)
    except httpx.TimeoutException:
        raise ProviderError(f"{label}: timed out") from None
    except httpx.HTTPError as e:
        raise ProviderError(f"{label}: {type(e).__name__}") from None
    if not response.is_success:
        raise ProviderError(f"{label}: HTTP {response.status_code}")
    return response.content
