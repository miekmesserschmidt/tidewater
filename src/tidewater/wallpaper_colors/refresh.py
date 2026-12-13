import asyncio
import logging
import os
from dataclasses import dataclass
from pathlib import Path

from tidewater.core.config import ColorProfileSettings, WallpaperColorsSettings
from tidewater.core.errors import MissingFileError, RefreshError
from tidewater.core.files import now, point_link, read_json, write_json
from tidewater.core.paths import Paths
from tidewater.wallpaper.cli import current_wallpaper
from tidewater.wallpaper_colors import computer
from tidewater.wallpaper_colors.schema import ColorProfile, ProfileName, image_hash

log = logging.getLogger(__name__)


def selected(paths: Paths, settings: WallpaperColorsSettings) -> str:
    """The name in cache/color-profile-name, else the first active profile."""
    if not settings.profile:
        raise RefreshError("no color profiles configured")
    try:
        name = read_json(paths.color_profile_name_file, ProfileName).name
    except MissingFileError:
        active = [p for p in settings.profile if p.active]
        if not active:
            raise RefreshError(
                "no active color profile; run tidewater-wallpaper-colors profile set NAME"
            ) from None
        return active[0].name
    if settings.get(name) is None:
        raise RefreshError(
            f"the selected profile {name} is not configured; "
            "run tidewater-wallpaper-colors profile set NAME"
        )
    return name


def _cached(paths: Paths, image: str, profile: ColorProfileSettings) -> bool:
    """Computed before for this image, with the same command."""
    try:
        cached = read_json(paths.color_profile_file(image, profile.name), ColorProfile)
    except RefreshError:
        return False
    return cached.command == list(profile.command)


def _ensure_name(paths: Paths, name: str) -> None:
    if not paths.color_profile_name_file.exists():
        write_json(paths.color_profile_name_file, ProfileName(name=name, age=now()))
    point_link(paths.color_profile_name_link, paths.color_profile_name_file)


async def refresh(
    paths: Paths,
    settings: WallpaperColorsSettings,
    *,
    profile: str | None = None,
    image: Path | None = None,
    force: bool = False,
) -> list[str]:
    """Compute profiles for an image; returns the names computed (not taken from the cache).

    Without `profile` and `image`: the wallpaper, every active profile and the
    selected one, and std/ follows the selected one (rule 6). Otherwise the
    cache only.
    """
    default = profile is None and image is None
    if not settings.profile:
        raise RefreshError("no color profiles configured")
    path = image.expanduser().resolve() if image is not None else current_wallpaper(paths)

    chosen: str | None = None
    if profile is not None:
        wanted = [settings.get(profile)]
        if wanted[0] is None:
            raise RefreshError(f"no profile named {profile}")
    else:
        wanted = [p for p in settings.profile if p.active]
        if default:
            chosen = selected(paths, settings)
            _ensure_name(paths, chosen)
            if chosen not in {p.name for p in wanted}:
                wanted.append(settings.get(chosen))

    digest = image_hash(path)
    todo = [p for p in wanted if force or not _cached(paths, digest, p)]
    results = await asyncio.gather(*(computer.run(p, path) for p in todo), return_exceptions=True)

    # Everything is computed; from here on there is no await (core/daemon.py).
    age = now()
    errors = []
    for settings_, result in zip(todo, results, strict=True):
        if isinstance(result, asyncio.CancelledError):
            raise result
        if isinstance(result, RefreshError):
            errors.append(str(result))
            continue
        if isinstance(result, BaseException):
            errors.append(f"profile {settings_.name}: {result!r}")
            continue
        write_json(
            paths.color_profile_file(digest, settings_.name),
            ColorProfile(
                name=settings_.name,
                mode=result.mode,
                colors=result.colors,
                palettes=result.palettes,
                image=digest,
                wallpaper=str(path),
                command=list(settings_.command),
                age=age,
            ),
        )
    if chosen is not None:
        file = paths.color_profile_file(digest, chosen)
        if file.exists():
            point_link(paths.color_profile_of_wallpaper_link, file)
            # Created once, like std/location: it leaves room for profiles that
            # do not come from the wallpaper.
            if not os.path.lexists(paths.color_profile_link):
                point_link(paths.color_profile_link, paths.color_profile_of_wallpaper_link)
    if errors:
        raise RefreshError("; ".join(errors))
    return [p.name for p in todo]


def set_profile(paths: Paths, settings: WallpaperColorsSettings, name: str) -> None:
    """Select a profile; computes nothing."""
    if settings.get(name) is None:
        configured = ", ".join(p.name for p in settings.profile) or "none"
        raise RefreshError(f"no profile named {name} (configured: {configured})")
    write_json(paths.color_profile_name_file, ProfileName(name=name, age=now()))
    point_link(paths.color_profile_name_link, paths.color_profile_name_file)


@dataclass(frozen=True)
class Listed:
    name: str
    active: bool
    selected: bool


def list_profiles(paths: Paths, settings: WallpaperColorsSettings) -> list[Listed]:
    try:
        chosen = selected(paths, settings)
    except RefreshError:
        chosen = None
    return [Listed(p.name, p.active, p.name == chosen) for p in settings.profile]


def input_changed(paths: Paths, settings: WallpaperColorsSettings) -> bool:
    """`{image}/{selected}` differs from what std/color-profile-of-wallpaper points at."""
    try:
        path = current_wallpaper(paths)
        chosen = selected(paths, settings)
    except RefreshError:
        return False
    try:
        pointed = Path(os.readlink(paths.color_profile_of_wallpaper_link))
    except OSError:
        return True
    return pointed.parts[-2:] != (image_hash(path), chosen)
