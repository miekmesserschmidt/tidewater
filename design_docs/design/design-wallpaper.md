tidewater — wallpaper and colors
================================

This document adds two components to tidewater (`design.md`, referred to as
§n). They follow the shared rules of §1–§3 except where section 1 below says
otherwise, and are described with the same headings as §4–§6.

```
tidewater-wallpaper set ──► std/wallpaper ──► tidewater-wallpaper-colors ──► std/color-profile
                                                        ▲
                         tidewater-wallpaper-colors profile set ──► std/color-profile-name
```

- `tidewater-wallpaper` records which image is the wallpaper. It is a tool,
  not a daemon: nothing about a wallpaper goes stale.
- `tidewater-wallpaper-colors` computes color profiles from the wallpaper by
  running external commands, and keeps `std/color-profile` pointing at the
  selected profile of the current wallpaper.

Neither sets the desktop's wallpaper or applies colors. Consumers do that:
they watch `std/wallpaper` and `std/color-profile` with `tidewater-monitor`,
exactly like weather consumers.

```sh
tidewater-monitor ~/.local/state/tidewater/std/wallpaper | while read -r p; do swww img "$p"; done
tidewater-monitor ~/.local/state/tidewater/std/color-profile | while read -r _; do reload-theme; done
```


1. Changes to the shared design
===============================

## 1.1 Files

| path | owner | content |
|---|---|---|
| `std/wallpaper` | wallpaper | → the image, an absolute path |
| `cache/color-profile-name` | wallpaper-colors | file |
| `std/color-profile-name` | wallpaper-colors | → `../cache/color-profile-name` |
| `cache/color-profile-of-wallpaper/{image}/{profile}` | wallpaper-colors | file |
| `std/color-profile-of-wallpaper` | wallpaper-colors | → `../cache/color-profile-of-wallpaper/{image}/{selected profile}` |
| `std/color-profile` | wallpaper-colors | → `color-profile-of-wallpaper` |

`std/wallpaper` is the one exception to rules 2 and 4 of §1.2: it points at a
file the user owns, outside `{root}`, which is an image and not JSON. The link
is therefore absolute. Every other new file follows all rules of §1.2.

## 1.2 Daemon loop

§3.2 allows zero or one watched endpoint. It becomes **zero or more**: a
change of any of them is checked with the daemon's one *input changed*
predicate. `tidewater-wallpaper-colors` watches two.

## 1.3 Settings

`config.toml` gains a `[wallpaper-colors]` table and an array of
`[[wallpaper-colors.profile]]` tables (§6 below). `tidewater-wallpaper` has no
settings.

## 1.4 Package

```
tidewater/
  wallpaper/          cli.py
  wallpaper_colors/   schema.py  computer.py  refresh.py  cli.py
```

`computer.py` plays the role of `provider.py`: it runs a profile computer and
returns the daemon's pydantic model. There is no HTTP.


2. tidewater-wallpaper
======================

## Files

```
{root}/std/wallpaper      → /absolute/path/to/image
```

## Commands

```
tidewater-wallpaper set {image}
tidewater-wallpaper show
```

`set` makes `std/wallpaper` an absolute link to `{image}` (made absolute
first), atomically (rule 3). It fails if `{image}` is not a readable regular
file. It does not check the image format; a profile computer that cannot read
the image fails in `tidewater-wallpaper-colors`.

`show` prints the path `std/wallpaper` points at, and fails if there is none.

If the image is moved or deleted later, `std/wallpaper` dangles. Consumers and
`tidewater-wallpaper-colors` treat that as "no wallpaper".

## Daemon

None.


3. tidewater-wallpaper-colors
=============================

## Files

```
{root}/cache/color-profile-name
{root}/std/color-profile-name             → ../cache/color-profile-name
{root}/cache/color-profile-of-wallpaper/{image}/{profile}
{root}/std/color-profile-of-wallpaper     → ../cache/color-profile-of-wallpaper/{image}/{selected}
{root}/std/color-profile                  → color-profile-of-wallpaper
```

- `{image}` is the first 16 hex digits of the SHA-256 of the image's content.
  The same image under another name or path shares a directory; an edited
  image gets a new one.
- `{profile}` is a profile name from the settings: lower case, `[a-z0-9-]+`.
- *Selected* is the name in `cache/color-profile-name`. When that file does not
  exist, the selected profile is the first active profile in the settings.
- `std/color-profile` is what consumers read. It is created pointing at
  `color-profile-of-wallpaper` if it does not exist, and is not changed
  afterwards. The indirection is the one of `std/location` (design §5): it
  leaves room for a profile that does not come from the wallpaper (a fixed
  theme) without changing consumers.
- Directories of images no longer used are not removed; deleting them is safe.

## Profile computers

A profile is computed by an external command, configured per profile (see
Settings). The contract:

- The command is an argv list, run without a shell. Every `{image}` in it is
  replaced by the absolute path of the image; if there is none, the path is
  appended as the last argument. The image path is also in `$TIDEWATER_IMAGE`.
- It must exit 0 within its `timeout` and print one JSON object to stdout:

  ```json
  {"mode": "dark",
   "colors": {"primary": "#a8c8ff", "on_primary": "#05305f", "...": "..."},
   "palettes": {"primary-0": "#000000", "primary-10": "#001a41", "...": "...",
                "error-0": "#000000", "error-10": "#410002", "...": "..."}}
  ```

- Anything it writes to stderr goes to the daemon's log.
- A non-zero exit, a timeout, or output that does not validate is a failure
  of that profile (rule 5: nothing is written for it).

A shell pipeline is configured as `["sh", "-c", "…", "sh", "{image}"]`, with
the image as `$1` inside the script.

## Schema

Colors are the Material Design 3 color roles, in snake_case, as `#rrggbb`
(upper case is accepted and stored lower case).

```python
Color = Annotated[str, AfterValidator(rrggbb)]  # "#a8c8ff"


class MaterialColors(BaseModel):
    model_config = ConfigDict(extra="allow")  # extra roles must be colors too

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


PALETTES = ("primary", "secondary", "tertiary", "error", "neutral", "neutral_variant")
TONES = (0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 99, 100)


class Palettes(BaseModel):  # keys "{palette}-{tone}": "primary-40"
    model_config = ConfigDict(extra="allow")  # extra tones must be colors too
    # one required Color per palette in PALETTES and tone in TONES:
    # "primary-0" … "primary-100", …, "neutral_variant-0" … "neutral_variant-100"


class ComputerOutput(BaseModel):  # what a profile computer prints
    mode: Literal["light", "dark"]
    colors: MaterialColors
    palettes: Palettes


class ColorProfile(BaseModel):  # cache/color-profile-of-wallpaper/{image}/{profile}
    name: str  # the profile
    mode: Literal["light", "dark"]
    colors: MaterialColors
    palettes: Palettes
    image: str  # {image}: content hash
    wallpaper: str  # path of the image when computed
    command: list[str]  # the command, as configured
    age: datetime


class ProfileName(BaseModel):  # cache/color-profile-name
    name: str
    age: datetime
```

Extra roles (`primary_fixed`, `source_color`, …) are kept as long as they are
colors, so tools that produce more roles fit without filtering.

`palettes` are the six Material Design 3 tonal palettes: each palette's color
at a tone from 0 (black) to 100 (white), keyed `{palette}-{tone}`. The 13
standard tones are required; extra tones (matugen also gives 5, 15, 25, 35
and 98) are kept as colors. The roles in `colors` are picked from these
palettes; a consumer that needs a shade no role names (a border one step
lighter, a chart series) takes it from here.

## Commands

```
tidewater-wallpaper-colors refresh [--profile NAME] [--image PATH] [--force]
```

Without `--profile` and `--image` (rule 6):

1. The image is the target of `std/wallpaper`. Fails if there is none.
2. Ensure `cache/color-profile-name` and `std/color-profile-name` (the first
   active profile when the file does not exist yet).
3. Compute the selected profile and every active profile.
4. If the selected profile succeeded: repoint `std/color-profile-of-wallpaper`
   to it and ensure `std/color-profile`.

With `--profile`, `--image` or both: compute that profile (default: every
active one) for that image (default: `std/wallpaper`) into the cache only.

A profile is not run again when its file already exists for this image and
was computed with the same `command`; `--force` runs it anyway. Computing an
unchanged wallpaper is therefore cheap, and switching back to a previous
wallpaper is instant.

Exit status 0 when every requested profile succeeded. Exit 1 otherwise, with
every failure on stderr; the profiles that succeeded are still written and,
if the selected one is among them, `std/` still follows.

```
tidewater-wallpaper-colors profile list
```

Prints one line per configured profile: name, `active` or `inactive`, and `*`
for the selected one.

```
tidewater-wallpaper-colors profile set {name}
```

Writes `cache/color-profile-name` and ensures `std/color-profile-name`. Fails
if `{name}` is not a configured profile. It does not compute anything; the
daemon reacts to the change, or run `refresh`. A selected profile need not be
active: `refresh` always computes the selected one.

## Daemon

| | |
|---|---|
| refresh | `tidewater-wallpaper-colors refresh` |
| watch | `std/wallpaper`, `std/color-profile-name` |
| cadence | 0 (off) |

Input changed: `{image}/{selected}` of the current wallpaper and selection
differs from the one `std/color-profile-of-wallpaper` points at. Checking it
hashes the wallpaper, which takes milliseconds for an image of a few MB.

A missing `std/wallpaper` is waited for (§3.2 step 5): logged once, with no
retry every minute. Changing the settings
(a profile's command) takes effect on the next refresh: restart the daemon, or
run `refresh --force`.

## Settings

```toml
[wallpaper-colors]
refresh-cadence = 0            # minutes; 0 = only when the wallpaper or selection changes

[[wallpaper-colors.profile]]
name = "matugen-dark"
command = ["sh", "-c", "matugen image \"$1\" --dry-run --json hex --source-color-index 0 | tidewater-matugen-to-color-schema --mode dark", "sh", "{image}"]
active = true                  # default true
timeout = 60                   # seconds; default 60

[[wallpaper-colors.profile]]
name = "matugen-light"
command = ["sh", "-c", "matugen image \"$1\" --dry-run --json hex --source-color-index 0 | tidewater-matugen-to-color-schema --mode light", "sh", "{image}"]
active = false
```

`tidewater-matugen-to-color-schema [--mode dark|light]` reads matugen's
`--json hex` output on stdin and prints the profile computer output above:
the roles and palette tones of one mode (default: the mode matugen ran in),
validated. It exits 1 with the reason on stderr when the input is not matugen
output or lacks a required role or tone.

Profile names must be unique. Without `[[wallpaper-colors.profile]]` the two
matugen profiles above are used (both active; `matugen-dark` is then the
selected one by default). `profile = []` turns them off; `refresh` then fails
with "no color profiles configured".


4. Decisions to review
======================

These were open in the brainstorm and are settled above; each is easy to
change before implementation.

- **`std/wallpaper` links to the user's file** instead of copying the image
  into `cache/`. A copy would survive the original being moved, at the cost of
  disk space and of an extra copy step in `set`.
- **No built-in profile computer.** tidewater only runs commands. For
  matugen, `tidewater-matugen-to-color-schema` converts its output (see
  below). Checked against matugen 4.2.0 (nixpkgs, December 2026): its JSON has
  one object per role and palette tone with a color per mode
  (`.colors.primary.dark.color`, `.palettes.error["10"].color`), and it needs
  `--source-color-index 0` to run without a terminal. It provides all 37 roles
  and 13 extra ones, and 18 tones per palette.
- **`refresh` options instead of positional arguments.** The brainstorm's
  `refresh {profile} {image}` is ambiguous when only one is given.
- **`profile list` instead of `profile --list`**, so `profile` is a group of
  subcommands like `list` and `set`.
- **Selected profile when nothing is set: the first active one.**
- **Partial failure:** a failing inactive or non-selected profile does not
  stop `std/` from following the selected one, but the exit status is 1.
