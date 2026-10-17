# Mouse illustrations

Each body shape is one SVG file, `qindamouse/art/<art-id>.svg`, shared by
every model with that shell (a spec names it with `"art": "<art-id>"`). The
UI paints the parsed paths with QtQuick Shapes in flat theme colours, so the
depth in these drawings comes from layered shapes in different tones, not
from gradients. All of it is original line art of generic body shapes: no
vendor photo, render or logo was traced or copied, and the logo zones are
plain geometric badges.

`qindamouse/art.py` enforces the markup rules (see `docs/DESIGN.md`, "SVG
illustrations"); `tests/test_art.py` checks the files against the tables
below. Previews: `docs/art-previews/<art-id>.png`, upper row as painted
(dark theme, cyan accent), lower row the button map. Re-render them with

```
python3 -m tests.test_art --render docs/art-previews
```

## Conventions

**Views.** One `<g id="view-<name>" data-viewbox="x y w h">` per view, all in
one shared `viewBox`:

| View | Box | Orientation |
|---|---|---|
| `top` | `0 0 300 460` | looking down, front (cable end) up; a right-handed mouse's thumb side is on the left |
| `left` | `300 0 600 460` | the left (thumb) side, front to the left |
| `right` | `900 0 600 460` | the right side, front to the right (only when that side has buttons) |

The mouse sits roughly centred in its box, at the same scale in every shell
(top views about 410 units long, side views about 550).

**Tones** (`data-tone`; buttons default to `panel`, everything else to `body`):

| Tone | Used for | Paint |
|---|---|---|
| `body` | top face, side shell | shell plastic |
| `panel` | button caps only | a step lighter (dark themes) or brighter than `body` |
| `dark` | side walls seen from above, button bed and gaps, recesses, skirt, wheel, shadows, honeycomb holes | recess colour |
| `line` | thin rims and seams that catch light | outline/highlight colour |
| `glass` | glints on the shell | white or light tint at low opacity |
| `accent` | static trim (not lighting) | theme accent |

Lighting zones carry `data-tone="dark"` as their unlit colour; the UI fills
them with the zone's colour when it is lit, and should leave zones that a
device's spec does not list in their tone. `data-stroke="0"` marks fills that
are not outlined (beds, seams, rims, glints, shadows, holes); everything else
gets the theme's thin outline.

**Paint order** (document order): ground shadow or underglow, the wheel
behind the shell (side views), shell, top face, button bed, rims and glints,
buttons, button details (wheel tread), lighting zones. A zone that sits under
the mouse (underglow) comes first.

**Shell part ids** (not bindable; never `btn-`/`zone-`):

| Id | Part |
|---|---|
| `shadow` | ground shadow |
| `shell` | silhouette (side walls in the top view) |
| `face`, `flank` | top surface; the steep thumb side of a vertical mouse |
| `bed` | dark area under the main buttons; shows as the gaps between them |
| `skirt` | dark base band in side views |
| `wheel`, `tread` | wheel behind the shell (side views); tread on the wheel button (top) |
| `well-*` | recess around a button or key cluster |
| `rim-*`, `seam-*` | edge highlights; parting lines (`seam-button` is the main button's edge) |
| `glint-*` | glass highlights |
| `trim-*` | accent trim |
| `holes-*` | honeycomb holes, one path per area |
| `plate`, `hub` | swappable side plate and its centre |

**Buttons** are `btn-<button id>`, one closed shape matching the visible key
cap (that shape is the hover and click area), at least 4 units from any other
button in its view (the test fails below 2). Shared ids mean the same thing in
every shell: `btn-left`, `btn-right`, `btn-middle` (wheel click), `btn-dpi-up`,
`btn-dpi-down`, `btn-dpi` (single DPI cycle), `btn-back`, `btn-forward`,
`btn-side-<n>`. A button that appears again on the right side takes a `-right`
suffix (`btn-back-right`).

**Side key numbering.** Grids are numbered along rows, top row first, front
to back within a row: `btn-side-1` is top-front. Two staggered columns
alternate front, rear, front, ... from the top. A ring starts at the top-front
key and runs clockwise as seen in the left view.

**Zones** are `zone-<zone id>`, one element per view (several subpaths are
fine). Common ids: `zone-logo` (palm badge), `zone-strip` (side strip),
`zone-side` (side key backlight), `zone-underglow` (light under the base).

## Adding a shell

Copy the closest file, keep its layer order and shared ids, and change the
shapes; if an editor touched the file, make sure no `transform`, `style` or
`class` attributes are left. Add a `### <art-id>` section below with the id in
backticks and a row per button and zone, then run
`python3 -m unittest tests.test_art` and look at the rendered preview.

## Shells

### `mmo-12-side`

Right-handed MMO with a 3 x 4 side grid, a fire key along the left button,
DPI up/down behind the wheel and a profile button on the palm.

| View | Element | What it is |
|---|---|---|
| top | `btn-left` | left button |
| top | `btn-right` | right button |
| top | `btn-fire` | fire key, the narrow key along the outer edge of the left button |
| top | `btn-middle` | wheel click |
| top | `btn-dpi-up` | DPI up, first key behind the wheel |
| top | `btn-dpi-down` | DPI down, second key behind the wheel |
| top | `btn-profile` | profile switch on the palm, just behind the buttons |
| top | `zone-logo` | hexagon badge on the palm |
| left | `btn-side-1` | grid row 1, front |
| left | `btn-side-2` | grid row 1, middle |
| left | `btn-side-3` | grid row 1, rear |
| left | `btn-side-4` | grid row 2, front |
| left | `btn-side-5` | grid row 2, middle |
| left | `btn-side-6` | grid row 2, rear |
| left | `btn-side-7` | grid row 3, front |
| left | `btn-side-8` | grid row 3, middle |
| left | `btn-side-9` | grid row 3, rear |
| left | `btn-side-10` | grid row 4, front |
| left | `btn-side-11` | grid row 4, middle |
| left | `btn-side-12` | grid row 4, rear |

### `mmo-12-side-g-shift`

Wide right-handed MMO (long, flat body) with a 3 x 4 grid of leaning keys, a
ring-finger G-shift button right of the right button, a tilting wheel, and a
DPI switch and a mode-switch key below the wheel.

| View | Element | What it is |
|---|---|---|
| top | `btn-left` | left button |
| top | `btn-right` | right button |
| top | `btn-g-shift` | G-shift, the long ring-finger key along the right edge |
| top | `btn-middle` | wheel click |
| top | `btn-tilt-left` | wheel tilt left, the slim key left of the wheel |
| top | `btn-tilt-right` | wheel tilt right, the slim key right of the wheel |
| top | `btn-dpi` | DPI switch below the wheel |
| top | `btn-profile` | mode switch (profile), the small key below the DPI switch |
| top | `zone-logo` | diamond badge on the palm |
| left | `zone-side` | backlight ring around the side grid |
| left | `btn-side-1` | grid row 1, front |
| left | `btn-side-2` | grid row 1, middle |
| left | `btn-side-3` | grid row 1, rear |
| left | `btn-side-4` | grid row 2, front |
| left | `btn-side-5` | grid row 2, middle |
| left | `btn-side-6` | grid row 2, rear |
| left | `btn-side-7` | grid row 3, front |
| left | `btn-side-8` | grid row 3, middle |
| left | `btn-side-9` | grid row 3, rear |
| left | `btn-side-10` | grid row 4, front |
| left | `btn-side-11` | grid row 4, middle |
| left | `btn-side-12` | grid row 4, rear |

### `mmo-swappable-6`

Right-handed MMO with a round swappable side plate carrying six keys around a
hub, and two arrow-shaped DPI keys behind the wheel.

| View | Element | What it is |
|---|---|---|
| top | `btn-left` | left button |
| top | `btn-right` | right button |
| top | `btn-middle` | wheel click |
| top | `btn-dpi-up` | DPI up, the up arrow behind the wheel |
| top | `btn-dpi-down` | DPI down, the down arrow below it |
| top | `zone-logo` | round badge on the palm |
| left | `btn-side-1` | ring, top front (11 o'clock) |
| left | `btn-side-2` | ring, top rear (1 o'clock) |
| left | `btn-side-3` | ring, rear (3 o'clock) |
| left | `btn-side-4` | ring, bottom rear (5 o'clock) |
| left | `btn-side-5` | ring, bottom front (7 o'clock) |
| left | `btn-side-6` | ring, front (9 o'clock) |

### `mmo-7-side`

Right-handed MMO with seven long side keys in two staggered columns: the
front column is one key taller.

| View | Element | What it is |
|---|---|---|
| top | `btn-left` | left button |
| top | `btn-right` | right button |
| top | `btn-middle` | wheel click |
| top | `btn-dpi-up` | DPI up, first key behind the wheel |
| top | `btn-dpi-down` | DPI down, second key behind the wheel |
| top | `zone-logo` | chevron badge on the palm |
| left | `btn-side-1` | front column, top |
| left | `btn-side-2` | rear column, top |
| left | `btn-side-3` | front column, second |
| left | `btn-side-4` | rear column, second |
| left | `btn-side-5` | front column, third |
| left | `btn-side-6` | rear column, bottom |
| left | `btn-side-7` | front column, bottom |

### `ergo-7`

Classic right-handed ergonomic gaming mouse: a tilting wheel with a wedge at
each side, DPI up/down and a profile key behind it, two thumb buttons under
the left button's edge, a sniper button ahead of them by the thumb tip, a
palm badge and a light strip along the thumb side.

| View | Element | What it is |
|---|---|---|
| top | `btn-left` | left button |
| top | `btn-right` | right button |
| top | `btn-middle` | wheel click |
| top | `btn-tilt-left` | wheel tilt left, the wedge left of the wheel |
| top | `btn-tilt-right` | wheel tilt right, the wedge right of the wheel |
| top | `btn-dpi-up` | DPI up, first key behind the wheel |
| top | `btn-dpi-down` | DPI down, second key behind the wheel |
| top | `btn-profile` | profile (mode) key, the small round key behind the DPI keys |
| top | `zone-logo` | triangle badge on the palm |
| left | `btn-forward` | forward, the front thumb button |
| left | `btn-back` | back, the rear thumb button |
| left | `btn-sniper` | sniper (DPI shift), the oval key at the front of the thumb area |
| left | `zone-strip` | light strip along the lower thumb side |

### `ambi-5`

Symmetric ambidextrous mouse with thumb buttons on both sides and one DPI
cycle button behind the wheel. The right view mirrors the left one.

| View | Element | What it is |
|---|---|---|
| top | `btn-left` | left button |
| top | `btn-right` | right button |
| top | `btn-middle` | wheel click |
| top | `btn-dpi` | DPI cycle, the round key behind the wheel |
| top | `zone-logo` | ring badge on the palm |
| left | `btn-forward` | left side, front thumb button |
| left | `btn-back` | left side, rear thumb button |
| right | `btn-forward-right` | right side, front thumb button |
| right | `btn-back-right` | right side, rear thumb button |

### `ultralight-honeycomb`

Lightweight six-button mouse with a perforated shell (holes on the palm and
the rear of the thumb side), light under the base and a small palm badge.

| View | Element | What it is |
|---|---|---|
| top | `zone-underglow` | glow ring around the base |
| top | `btn-left` | left button |
| top | `btn-right` | right button |
| top | `btn-middle` | wheel click |
| top | `btn-dpi` | DPI cycle behind the wheel |
| top | `zone-logo` | small hexagon badge at the rear of the palm |
| left | `zone-underglow` | glow on the desk under the mouse |
| left | `btn-forward` | front thumb button |
| left | `btn-back` | rear thumb button |

### `vertical-ergo`

Vertical (handshake grip) mouse. From above, the steep thumb side is the dark
flank left of the ridge and the buttons sit on the face sloping down to the
right: left button next to the ridge, right button outside it, the wheel
between them.

| View | Element | What it is |
|---|---|---|
| top | `btn-left` | left button, next to the ridge |
| top | `btn-right` | right button, outer part of the face |
| top | `btn-middle` | wheel click, between the two buttons |
| top | `btn-dpi` | DPI cycle behind the wheel |
| left | `btn-forward` | front thumb button, above the thumb rest |
| left | `btn-back` | rear thumb button |
