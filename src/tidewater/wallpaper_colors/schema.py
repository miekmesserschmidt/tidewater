import hashlib
import re
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, create_model, model_validator


def rrggbb(value: Any) -> str:
    """`#rrggbb`, stored lower case."""
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise ValueError(f"{value!r} is not a color like '#a8c8ff'")
    return value.lower()


Color = Annotated[str, AfterValidator(rrggbb)]


def _extras_are_colors(model: BaseModel) -> None:
    extra = model.__pydantic_extra__ or {}
    for name, value in extra.items():
        try:
            extra[name] = rrggbb(value)
        except ValueError as e:
            raise ValueError(f"{name}: {e}") from None


class MaterialColors(BaseModel):
    """The Material Design 3 color roles; extra roles are kept, as colors."""

    model_config = ConfigDict(extra="allow")

    primary: Color
    on_primary: Color
    primary_container: Color
    on_primary_container: Color
    secondary: Color
    on_secondary: Color
    secondary_container: Color
    on_secondary_container: Color
    tertiary: Color
    on_tertiary: Color
    tertiary_container: Color
    on_tertiary_container: Color
    error: Color
    on_error: Color
    error_container: Color
    on_error_container: Color
    background: Color
    on_background: Color
    surface: Color
    on_surface: Color
    surface_variant: Color
    on_surface_variant: Color
    surface_dim: Color
    surface_bright: Color
    surface_container_lowest: Color
    surface_container_low: Color
    surface_container: Color
    surface_container_high: Color
    surface_container_highest: Color
    inverse_surface: Color
    inverse_on_surface: Color
    inverse_primary: Color
    outline: Color
    outline_variant: Color
    shadow: Color
    scrim: Color
    surface_tint: Color

    @model_validator(mode="after")
    def extras_are_colors(self) -> Self:
        _extras_are_colors(self)
        return self


PALETTES = ("primary", "secondary", "tertiary", "error", "neutral", "neutral_variant")
TONES = (0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 99, 100)  # the Material Design 3 tones


class _Palettes(BaseModel):
    model_config = ConfigDict(
        extra="allow", validate_by_alias=True, validate_by_name=True, serialize_by_alias=True
    )

    @model_validator(mode="after")
    def extras_are_colors(self) -> Self:
        _extras_are_colors(self)
        return self


# The tonal palettes, keyed `{palette}-{tone}`: "primary-40", "neutral_variant-90".
# The tones of TONES are required; other tones (matugen adds 5, 15, …) are kept as colors.
Palettes = create_model(
    "Palettes",
    __base__=_Palettes,
    **{
        f"{palette}_{tone}": (Color, Field(alias=f"{palette}-{tone}"))
        for palette in PALETTES
        for tone in TONES
    },
)


class ComputerOutput(BaseModel):
    """What a profile computer prints."""

    mode: Literal["light", "dark"]
    colors: MaterialColors
    palettes: Palettes


class ColorProfile(BaseModel):
    """cache/color-profile-of-wallpaper/{image}/{profile}"""

    name: str  # the profile
    mode: Literal["light", "dark"]
    colors: MaterialColors
    palettes: Palettes
    image: str  # {image}: content hash
    wallpaper: str  # path of the image when computed
    command: list[str]  # the command, as configured
    age: datetime


class ProfileName(BaseModel):
    """cache/color-profile-name"""

    name: str
    age: datetime


def image_hash(path: Path) -> str:
    """`{image}`: the first 16 hex digits of the SHA-256 of the content."""
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()[:16]
