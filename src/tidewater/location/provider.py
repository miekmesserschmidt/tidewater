"""ipwho.is for locations by ip; Open-Meteo for locations by name and for timezones."""

import logging
from ipaddress import ip_address
from typing import Any

import httpx
from pydantic import ValidationError

from tidewater.core.errors import ProviderError
from tidewater.core.files import now
from tidewater.core.http import get_json, url
from tidewater.location.schema import Key, Location, slug

IPWHOIS_URL = "https://ipwho.is/"
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

log = logging.getLogger(__name__)


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


async def by_ip(client: httpx.AsyncClient, ip: str) -> Location:
    data = await get_json(client, f"{url('IPWHOIS', IPWHOIS_URL)}{ip}")
    if not isinstance(data, dict) or data.get("success") is not True:
        message = data.get("message") if isinstance(data, dict) else None
        raise ProviderError(f"ipwho.is: no location for {ip}: {message or 'lookup failed'}")
    try:
        code = _text(data.get("country_code"))
        return Location(
            lat=data["latitude"],
            lon=data["longitude"],
            city=_text(data.get("city")),
            region=_text(data.get("region")),
            country=_text(data.get("country")),
            country_code=code.upper() if code else None,
            timezone=data["timezone"]["id"],
            source="public-ip",
            ip=ip_address(ip),
            age=now(),
        )
    except (KeyError, TypeError, ValidationError) as e:
        raise ProviderError(f"ipwho.is: unexpected answer for {ip}: {e}") from None


async def _search(client: httpx.AsyncClient, name: str) -> list[dict[str, Any]]:
    data = await get_json(
        client,
        url("GEOCODE", GEOCODE_URL),
        {"name": name, "count": 10, "language": "en", "format": "json"},
    )
    results = data.get("results") if isinstance(data, dict) else None
    return [r for r in results or [] if isinstance(r, dict)]


def _score(result: dict[str, Any], words: list[str]) -> int:
    """How many of `words` appear in the region, country or country code of `result`."""
    fields = ("admin1", "admin2", "admin3", "admin4", "country", "country_code")
    found = set()
    for field in fields:
        if text := _text(result.get(field)):
            found |= set(slug(text).split("-"))
    return sum(slug(w) in found for w in words)


async def _best_match(client: httpx.AsyncClient, query: str) -> dict[str, Any]:
    """The full query first; else drop trailing words one at a time and prefer
    the result whose region or country matches the dropped words.

    The geocoder matches on the place name only: "springfield illinois" finds
    nothing, "springfield" finds ten towns.
    """
    words = query.split()
    for n in range(len(words), 0, -1):
        results = await _search(client, " ".join(words[:n]))
        if not results:
            continue
        dropped = words[n:]
        # max() keeps the first of equal scores, so the geocoder's order breaks ties.
        return max(results, key=lambda r: _score(r, dropped))
    raise ProviderError(f"no place found for {query!r}")


async def by_name(client: httpx.AsyncClient, query: str) -> tuple[Key, Location]:
    best = await _best_match(client, query)
    code = _text(best.get("country_code"))
    name = _text(best.get("name"))
    if not code or not name or not slug(name):
        raise ProviderError(f"{query!r}: the match {best.get('name')!r} has no country code")
    try:
        location = Location(
            lat=best["latitude"],
            lon=best["longitude"],
            city=name,
            region=_text(best.get("admin1")),
            country=_text(best.get("country")),
            country_code=code.upper(),
            timezone=best["timezone"],
            source="manual",
            ip=None,
            age=now(),
        )
    except (KeyError, TypeError, ValidationError) as e:
        raise ProviderError(f"geocoder: unexpected answer for {query!r}: {e}") from None
    return Key(code.lower(), slug(name)), location


async def timezone_at(client: httpx.AsyncClient, lat: float, lon: float) -> str:
    """The forecast endpoint with no variables answers with just the timezone."""
    data = await get_json(
        client,
        url("FORECAST", FORECAST_URL),
        {"latitude": lat, "longitude": lon, "timezone": "auto"},
    )
    timezone = data.get("timezone") if isinstance(data, dict) else None
    if not _text(timezone):
        raise ProviderError(f"no timezone for {lat}, {lon}")
    return timezone
