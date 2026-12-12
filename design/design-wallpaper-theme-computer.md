# wallpaper-theme-computer

Infrastructure: [design.md](design.md). This document has two parts: the
`wallpaper-theme-computer` interface, and `matugen_dark` and `matugen_light`, the
plugins shipped with dome-of-the-rock.

## Interface `wallpaper-theme-computer`, version 1, not a singleton

Computes a colour theme from an image and caches it. Several computers may run at once;
each produces exactly one theme, named after the plugin.

### Files

```
cache/img-themes/{hash}/{theme}/colors
```

| Part | |
|---|---|
| `{hash}` | SHA-256 of the image file's bytes, in hex. The same image under another name is computed once |
| `{theme}` | The plugin's name, for example `matugen_dark`. Plugin names are unique, so two computers never write the same path |

`colors` is one JSON object with exactly these 50 keys, the Material colour roles as
matugen 4.2 names them, each a `"#rrggbb"` string:

```
source_color        surface_tint
primary             on_primary             primary_container    on_primary_container
secondary           on_secondary           secondary_container  on_secondary_container
tertiary            on_tertiary            tertiary_container   on_tertiary_container
error               on_error               error_container      on_error_container
primary_fixed       primary_fixed_dim      on_primary_fixed     on_primary_fixed_variant
secondary_fixed     secondary_fixed_dim    on_secondary_fixed   on_secondary_fixed_variant
tertiary_fixed      tertiary_fixed_dim     on_tertiary_fixed    on_tertiary_fixed_variant
background          on_background          surface              on_surface
surface_variant     on_surface_variant     outline              outline_variant
surface_dim         surface_bright         surface_container_lowest
surface_container_low                      surface_container
surface_container_high                     surface_container_highest
inverse_surface     inverse_on_surface     inverse_primary
shadow              scrim
```

```json
{"primary": "#a8c7fa", "on_primary": "#062e6f", "surface": "#111318", "...": "..."}
```

A fixed key set is what makes computers interchangeable: a consumer's template works
with any of them.

### Std link

None. The [setter](design-wallpaper-theme-setter.md) owns the links.

### Commands

| Command | Arguments | Effect |
|---|---|---|
| `ensure` | `image: str`, absolute path | Compute and write this plugin's `colors` for the image if it is not cached yet. Then emit `computed` |

Sent to `wallpaper-theme-computer`, every running computer acts. Sent to
`wallpaper-theme-computer/matugen_dark`, only that one does.

### Events

| Event | Data | When |
|---|---|---|
| `computed` | `image`, `hash`, `theme`, `path` | In answer to `ensure`, whether the theme was just computed or already cached. `path` is the `colors` file, relative to `{root}` |

The sender of `ensure` does not need this event: its `await` returns when the file is
there. The event is for outside consumers.

### Listens

Nothing.

### Timers

None.

## Plugins `matugen_dark` and `matugen_light`

Both wrap [matugen](https://github.com/InioX/matugen), which generates Material You
colours from an image and emits these roles natively, so neither maps anything.

They are the same code with one difference: which of matugen's two modes they keep.
Each is its own module exposing `PLUGIN`, a subclass of a shared `Matugen` base that sets
`mode = "dark"` or `"light"`. Run either, or both.

### Settings

None. Both use matugen's defaults: scheme `scheme-tonal-spot`, contrast 0. A different
look is a different plugin (say `matugen_dark_vibrant`), so a theme name always means
one exact computation and a cached theme never goes stale.

### Behaviour

`ensure`:

1. Hash the image (in a thread; the file may be large).
2. If its `colors` file is missing: run
   `matugen image {image} --dry-run --json hex`. matugen 4.2 nests colours as
   `colors.{role}.{dark|light}.color`; keep the 50 roles for its own mode, write the
   file.
3. Emit `computed`.

With both plugins running, matugen runs twice per new image, once for each. That is the
price of keeping them separate.

A failed or missing `matugen` surfaces as a `core` `error` event and no `computed`. So
does output that lacks any of the 50 roles, which is what a future matugen with a
different JSON layout produces: the file fails the interface's model, nothing is
written, and the setter keeps the previous theme.

## Open

None.
