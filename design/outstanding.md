# Outstanding interfaces

Interfaces a desktop environment needs that are not designed yet. Each would get its
own `design-{interface}.md` in the same shape as the others: an interface, and one
plugin wrapping an existing tool.

Designed so far: location, weather, wallpaper, wallpaper-theme-setter,
wallpaper-theme-computer, theme, network, wifi, bluetooth, display, audio, power,
session, idle, lock, brightness, notifications, keyboard, mouse, touchpad, media,
timezone.

## Needed for a usable desktop

| Interface | What it covers | Likely first backend |
|---|---|---|
| `storage` | Removable drives: list, mount, unmount, eject | UDisks2 through `udisksctl` |
| `clipboard` | Current content, history, copy | `wl-clipboard`, `cliphist` |
| `screenshot` | Capture screen, output, window or region to a file | `grim`, `slurp` |

## Applying the theme

[theme](design-theme.md) announces `std/theme/colors`; these apply it. Each is
non-singleton in spirit (one per application family) and listens to `theme changed`.

| Interface | Applies to | Likely backend |
|---|---|---|
| `theme-gtk` | GTK 3/4 colours, dark or light preference | Generated CSS, `gsettings` |
| `theme-terminal` | Terminal colours | Generated config for `foot`, `kitty`, `alacritty` |
| `theme-compositor` | Border and accent colours | `hyprctl keyword` |
| `theme-locker` | Lock screen colours | Generated `hyprlock` config |
| `theme-cursor-icons-fonts` | Cursor theme and size, icon theme, fonts | `gsettings`, `hyprctl setcursor` |

## Time and appearance

| Interface | What it covers | Likely first backend |
|---|---|---|
| `sun` | Sunrise and sunset for `std/location`; the trigger for dark and light themes | `astral`, offline |
| `night-light` | Colour temperature by time of day | `hyprsunset`, `wlsunset` |
| `dark-mode` | Dark or light, by hand or by sun; sends `use` to the theme setter | None: logic only, listens to `sun` |

## Less urgent

| Interface | What it covers | Likely first backend |
|---|---|---|
| `workspaces` | Workspaces and windows, focused window title, for bars | Hyprland event socket |
| `tray` | System tray icons (StatusNotifierItem) | A tray host such as `waybar`'s; or none, left to the bar |
| `default-apps` | Default application per file type and URL scheme | `xdg-mime` |
| `autostart` | Programs to start with the session | systemd user units |
| `printers` | Printers and print queues | CUPS (`lpstat`) |
| `privacy` | Is the camera or microphone in use, screen being shared | PipeWire nodes (`pw-dump`) |
| `updates` | System updates available | Distribution-specific |
| `polkit-agent` | Asking for the admin password when a program needs it | A polkit agent; probably outside dome-of-the-rock |
| `secrets` | A keyring for applications | `gnome-keyring` or KeePassXC; outside dome-of-the-rock. [wifi](design-wifi.md) deliberately does not need it |

## Open

1. **Which of these are in scope at all.** `polkit-agent`, `secrets` and `tray` are
   long-running UI services rather than state to keep in files, and may not belong in
   dome-of-the-rock.
