from datetime import datetime
from ipaddress import IPv4Address, IPv6Address

from pydantic import BaseModel


class PublicIp(BaseModel):
    ipv4: IPv4Address | None
    ipv6: IPv6Address | None
    age: datetime
