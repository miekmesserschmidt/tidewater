import os
from pathlib import Path

import httpx

from tidewater.core import http
from tidewater.core.errors import InputMissingError, MissingFileError, RefreshError
from tidewater.core.files import now, point_link, read_json, write_json
from tidewater.core.paths import Paths
from tidewater.location import provider
from tidewater.location.schema import Key, Location, ip_name, parse_key
from tidewater.public_ip.schema import PublicIp


def current_ip(paths: Paths) -> str:
    """`ipv4` from std/public-ip, else `ipv6`."""
    try:
        public = read_json(paths.public_ip_link, PublicIp)
    except MissingFileError:
        raise InputMissingError(
            f"{paths.public_ip_link} does not exist; run tidewater-public-ip refresh"
        ) from None
    ip = public.ipv4 or public.ipv6
    if ip is None:
        raise RefreshError(f"{paths.public_ip_link} has no address")
    return str(ip)


async def refresh(
    paths: Paths, ip: str | None = None, *, client: httpx.AsyncClient | None = None
) -> Location:
    """Without `ip`: the current ip, and std/location-ip and std/location follow (rule 6).
    With `ip`: fill the cache only."""
    default = ip is None
    ip = current_ip(paths) if ip is None else ip_name(ip)
    async with http.session(client) as c:
        location = await provider.by_ip(c, ip)
    file = paths.location_ip_file(ip)
    write_json(file, location)
    if default:
        point_link(paths.location_ip_link, file)
        # Created once; after that only `set` changes it, so a manual choice
        # survives ip changes. A dangling link counts as existing.
        if not os.path.lexists(paths.location_link):
            point_link(paths.location_link, paths.location_ip_link)
    return location


async def grab(
    paths: Paths,
    query: str | None = None,
    *,
    lat: float | None = None,
    lon: float | None = None,
    key: Key | None = None,
    client: httpx.AsyncClient | None = None,
) -> Key:
    """Fetch a manual location into cache/location/manual/{country}/{city}; never touches std/."""
    async with http.session(client) as c:
        if query is not None:
            key, location = await provider.by_name(c, query)
        else:
            assert lat is not None and lon is not None and key is not None
            location = Location(
                lat=lat,
                lon=lon,
                city=None,
                region=None,
                country=None,
                country_code=key.country.upper(),
                timezone=await provider.timezone_at(c, lat, lon),
                source="manual",
                ip=None,
                age=now(),
            )
    write_json(paths.location_manual_file(key.country, key.city), location)
    return key


def set_(paths: Paths, target: str) -> None:
    """Point std/location at location-ip (`ip`) or at a grabbed manual location."""
    if target == "ip":
        point_link(paths.location_link, paths.location_ip_link)
        return
    key = parse_key(target)
    file = paths.location_manual_file(key.country, key.city)
    if not file.is_file():
        raise RefreshError(f"{key} has not been grabbed; run tidewater-location grab first")
    point_link(paths.location_link, file)


def input_changed(paths: Paths) -> bool:
    """The current ip differs from the one std/location-ip points at."""
    try:
        ip = current_ip(paths)
    except RefreshError:
        return False
    try:
        pointed = os.readlink(paths.location_ip_link)
    except OSError:
        return True
    return Path(pointed).name != ip
