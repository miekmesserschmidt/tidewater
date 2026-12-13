import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from ipaddress import IPv4Address, IPv6Address, ip_address
from typing import Literal, Self

from pydantic import BaseModel, model_validator


class Location(BaseModel):
    lat: float
    lon: float
    city: str | None
    region: str | None
    country: str | None
    country_code: str | None  # ISO 3166-1 alpha-2, upper case
    timezone: str  # IANA name, e.g. "Europe/Amsterdam"
    source: Literal["public-ip", "manual"]
    ip: IPv4Address | IPv6Address | None  # set when source is "public-ip"
    age: datetime

    @model_validator(mode="after")
    def ip_iff_public_ip(self) -> Self:
        if (self.ip is not None) != (self.source == "public-ip"):
            raise ValueError("ip is set exactly when source is 'public-ip'")
        return self


# File names


def ip_name(text: str) -> str:
    """The normalised text of an address, as used for `cache/location/public-ip/{ip}`."""
    return str(ip_address(text.strip()))


# Letters NFKD does not decompose into an ASCII base letter.
_FOLD = str.maketrans(
    {"ß": "ss", "æ": "ae", "œ": "oe", "ø": "o", "ł": "l", "đ": "d", "ð": "d", "þ": "th", "ı": "i"}
)


def slug(city: str) -> str:
    """Lower-case, ASCII-folded, runs of other characters replaced by `-`."""
    text = unicodedata.normalize("NFKD", city.lower().translate(_FOLD))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


@dataclass(frozen=True)
class Key:
    """`{country}/{city}` of a manual location: `nl/amsterdam`."""

    country: str
    city: str

    def __str__(self) -> str:
        return f"{self.country}/{self.city}"


def parse_key(text: str) -> Key:
    """Accept only `{cc}/{slug}`; this also keeps keys inside the cache."""
    country, _, city = text.partition("/")
    country = country.lower()
    if not re.fullmatch(r"[a-z]{2}", country) or not city or slug(city) != city:
        raise ValueError(f"{text!r} is not a location key like 'nl/amsterdam'")
    return Key(country, city)
