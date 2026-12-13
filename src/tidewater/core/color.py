"""Colors as `#rrggbb`, shared by color profiles and calendars."""

import re
from typing import Annotated, Any

from pydantic import AfterValidator


def rrggbb(value: Any) -> str:
    """`#rrggbb`, stored lower case."""
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise ValueError(f"{value!r} is not a color like '#a8c8ff'")
    return value.lower()


Color = Annotated[str, AfterValidator(rrggbb)]
