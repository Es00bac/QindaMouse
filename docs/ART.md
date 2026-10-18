# Mouse illustrations

Every shipped model now selects its own SVG in `qindamouse/art/<model-id>.svg`.
The model catalogue is [ART_MODELS.md](ART_MODELS.md). These illustrations follow
measured manufacturer product renders, native configuration assets and official
manuals: silhouettes, cap joints, grips, honeycomb and lighting locations remain
specific to the referenced mouse. Genuine shell variants may share a measurement;
they retain separate model selections and control maps.

The UI paints editable vector paths in theme colours. No photograph is embedded
or loaded at runtime. The authoring catalogue records source URLs or vendor
resource paths, SHA-256 hashes, crops, rotations and control coordinates. Original
reference files remain in the private evidence archive on qinda. The thirteen
older generic drawings below are retained as compatibility fixtures; no current
device selects them.

`qindamouse/art.py` enforces the markup rules (see `docs/DESIGN.md`, "SVG
illustrations"); `tests/test_art.py` checks the files against the catalogue
tables. The [review gallery](../artifacts/illustrations-20261017/index.html)
contains the original 127 models: the upper row shows the illustration and the
lower row shows its control map. The newly added wired Basilisk V3 has its own
[three-view preview](../artifacts/detection-20261018/basilisk-illustration.png),
bringing the current catalogue to 128. Generate a fresh gallery with

```
python3 tools/artgen/gallery.py --render-existing artifacts/illustrations-current
```

Omit `--render-existing` to regenerate the SVGs from the committed measurements
first. Neither command needs the original reference files or network access.
The historical fixture previews remain in `docs/art-previews`; render those with

```
python3 -m tests.test_art --render docs/art-previews
```

## Conventions

**Views.** Model overviews can retain a documented three-quarter projection when
a true orthographic source is unavailable. “Thumb controls” may be a cropped
detail of that projection; it never substitutes another model’s flank. Underside
switch diagrams without a clean base reference use the model’s own perimeter
and omit unsubstantiated feet. Their limitations are recorded in the catalogue.
Custom view names provide alternate moulds for controller families.

One `<g id="view-<name>" data-viewbox="x y w h">` per view, all in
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
every shell: `btn-left`, `btn-right`, `btn-middle` (wheel click),
`btn-wheel-up` and `btn-wheel-down` (front/rear sectors of the actual wheel in model artwork; legacy drawings use chevrons), `btn-tilt-left`, `btn-tilt-right`,
`btn-dpi-up`, `btn-dpi-down`, `btn-dpi` (single DPI cycle), `btn-profile`,
`btn-scroll-mode`, `btn-back`, `btn-forward`, `btn-sniper` and `btn-dpi-target`
(thumb DPI shift keys), `btn-side-<n>`. A button that appears again on the
right side takes a `-right` suffix (`btn-back-right`). Shells carry optional
buttons that not every model has; a spec lists the ones its mouse has and the
UI draws the others as plain shell.

**Control overlays.** `data-overlay="1"` identifies a transparent resting input
region. Hover and selection tint the real cap or actuator without drawing an
extra visible key. Scroll, tilt and five-direction controls use separate sectors
of the actual actuator. Input regions keep at least two view units apart.

**Side key numbering.** Follow the physical legends and the existing protocol
indices. The reviewed four-column MMO grids number each column bottom-to-top
(front column 1, 2, 3; rear 10, 11, 12). Spatha has six irregular thumb keys plus
two upper-left keys. M.M.O. 7+ has a thumb wheel and five-direction actuator.
The tables below describe only the historical generic fixtures.

**Zones** are `zone-<zone id>`, one element per view (several subpaths are
fine). Common ids: `zone-logo` (palm badge), `zone-wheel` (light stripe on the
wheel, drawn over `btn-middle`), `zone-dpi` (DPI indicator LED), `zone-strip`
(side strip), `zone-side` (side light or key backlight), `zone-base` (light
along the base edge), `zone-underglow` (light under the base), `zone-receiver` (the
wireless receiver's light, a small dongle drawn beside the mouse in the top view).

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
| top | `btn-wheel-up` | wheel up, the chevron above the wheel |
| top | `btn-wheel-down` | wheel down, the chevron below the wheel |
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
| top | `btn-wheel-up` | wheel up, the chevron above the wheel |
| top | `btn-wheel-down` | wheel down, the chevron below the wheel |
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
| top | `btn-wheel-up` | wheel up, the chevron above the wheel |
| top | `btn-wheel-down` | wheel down, the chevron below the wheel |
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
| top | `btn-wheel-up` | wheel up, the chevron above the wheel |
| top | `btn-wheel-down` | wheel down, the chevron below the wheel |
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

### `mmo-8-side`

Large right-handed MMO in the ROG Spatha mould: a thumb panel with two long
keys along its top edge over six keys in three rows of two, one DPI key
behind the wheel, a lit wheel, a palm badge and a side light along the thumb
rest.

| View | Element | What it is |
|---|---|---|
| top | `btn-left` | left button |
| top | `btn-right` | right button |
| top | `btn-middle` | wheel click |
| top | `btn-wheel-up` | wheel up, the chevron above the wheel |
| top | `btn-wheel-down` | wheel down, the chevron below the wheel |
| top | `btn-dpi` | DPI key behind the wheel |
| top | `zone-logo` | triangle badge on the palm |
| top | `zone-wheel` | light stripe on the wheel |
| left | `btn-side-1` | long key along the top of the panel, front (forward) |
| left | `btn-side-2` | long key along the top of the panel, rear (back) |
| left | `btn-side-3` | key block row 1, front |
| left | `btn-side-4` | key block row 1, rear |
| left | `btn-side-5` | key block row 2, front |
| left | `btn-side-6` | key block row 2, rear |
| left | `btn-side-7` | key block row 3, front |
| left | `btn-side-8` | key block row 3, rear |
| left | `zone-side` | light strip along the thumb rest |

### `mmo-9-side`

Right-handed MMO in the Trust GXT 970 mould: a screwed-on 3 x 3 thumb plate,
a thumb rest flaring out at the rear left, DPI up/down behind the wheel, a
palm badge and underglow.

| View | Element | What it is |
|---|---|---|
| top | `zone-underglow` | glow ring around the base |
| top | `btn-left` | left button |
| top | `btn-right` | right button |
| top | `btn-middle` | wheel click |
| top | `btn-wheel-up` | wheel up, the chevron above the wheel |
| top | `btn-wheel-down` | wheel down, the chevron below the wheel |
| top | `btn-dpi-up` | DPI up, first key behind the wheel |
| top | `btn-dpi-down` | DPI down, second key behind the wheel |
| top | `zone-logo` | pentagon badge on the palm |
| left | `zone-underglow` | glow on the desk under the mouse |
| left | `btn-side-1` | plate row 1, front |
| left | `btn-side-2` | plate row 1, middle |
| left | `btn-side-3` | plate row 1, rear |
| left | `btn-side-4` | plate row 2, front |
| left | `btn-side-5` | plate row 2, middle |
| left | `btn-side-6` | plate row 2, rear |
| left | `btn-side-7` | plate row 3, front |
| left | `btn-side-8` | plate row 3, middle |
| left | `btn-side-9` | plate row 3, rear |

### `ergo-6`

Right-handed ergonomic body (the Razer DeathAdder, ROG Gladius II, Pulsar
Xlite and ATK X1 class): two thumb buttons under the left button's edge, an
optional DPI key behind the wheel and an optional DPI target key at the front
of the thumb area; a lit wheel, a DPI LED, a palm badge and underglow.

| View | Element | What it is |
|---|---|---|
| top | `zone-underglow` | glow ring around the base |
| top | `btn-left` | left button |
| top | `btn-right` | right button |
| top | `btn-middle` | wheel click |
| top | `btn-wheel-up` | wheel up, the chevron above the wheel |
| top | `btn-wheel-down` | wheel down, the chevron below the wheel |
| top | `btn-dpi` | DPI key behind the wheel (optional) |
| top | `zone-wheel` | light stripe on the wheel |
| top | `zone-dpi` | DPI indicator LED behind the DPI key |
| top | `zone-logo` | shield badge on the palm |
| top | `zone-receiver` | light of the wireless receiver, drawn as a small dongle beside the mouse |
| left | `zone-underglow` | glow on the desk under the mouse |
| left | `btn-forward` | front thumb button |
| left | `btn-back` | rear thumb button |
| left | `btn-dpi-target` | DPI target (DPI shift) key at the front of the thumb area, optional |

### `ergo-7`

Classic right-handed ergonomic gaming mouse: a tilting, lit wheel with a
wedge at each side, and behind it a scroll-mode key, DPI up/down and a
profile key; two thumb buttons under the left button's edge, a sniper button
ahead of them by the thumb tip, a palm badge and a light strip along the
thumb side.

| View | Element | What it is |
|---|---|---|
| top | `btn-left` | left button |
| top | `btn-right` | right button |
| top | `btn-middle` | wheel click |
| top | `btn-wheel-up` | wheel up, the chevron above the wheel |
| top | `btn-wheel-down` | wheel down, the chevron below the wheel |
| top | `btn-tilt-left` | wheel tilt left, the wedge left of the wheel |
| top | `btn-tilt-right` | wheel tilt right, the wedge right of the wheel |
| top | `btn-scroll-mode` | scroll-mode key, first key behind the wheel |
| top | `btn-dpi-up` | DPI up, behind the scroll-mode key |
| top | `btn-dpi-down` | DPI down, behind DPI up |
| top | `btn-profile` | profile (mode) key, the small round key behind the DPI keys |
| top | `zone-logo` | triangle badge on the palm |
| top | `zone-wheel` | light stripe on the wheel |
| left | `btn-forward` | forward, the front thumb button |
| left | `btn-back` | back, the rear thumb button |
| left | `btn-sniper` | sniper (DPI shift), the oval key at the front of the thumb area |
| left | `zone-strip` | light strip along the lower thumb side |

### `ambi-5`

Symmetric ambidextrous mouse with thumb buttons on both sides, a tilting, lit
wheel and one DPI cycle button behind it, a palm badge and a base light along
the bottom edge (ROG Strix Impact II front light). The right view mirrors the
left one.

| View | Element | What it is |
|---|---|---|
| top | `btn-left` | left button |
| top | `btn-right` | right button |
| top | `btn-middle` | wheel click |
| top | `btn-wheel-up` | wheel up, the chevron above the wheel |
| top | `btn-wheel-down` | wheel down, the chevron below the wheel |
| top | `btn-tilt-left` | wheel tilt left, the wedge left of the wheel |
| top | `btn-tilt-right` | wheel tilt right, the wedge right of the wheel |
| top | `btn-dpi` | DPI cycle, the round key behind the wheel |
| top | `zone-logo` | ring badge on the palm |
| top | `zone-wheel` | light stripe on the wheel |
| left | `btn-forward` | left side, front thumb button |
| left | `btn-back` | left side, rear thumb button |
| left | `zone-base` | base light along the bottom edge |
| right | `btn-forward-right` | right side, front thumb button |
| right | `btn-back-right` | right side, rear thumb button |
| right | `zone-base` | base light along the bottom edge |

### `sym-6`

Symmetric lightweight esports body with a solid shell (the VXE R1, ATK F1 and
A9, Pulsar X2, Delux and Fantech Aria XD7 class): two left thumb buttons, an
optional DPI key behind the wheel (specs of mice with the DPI key underneath
may leave it out), a DPI indicator LED and a palm badge.

| View | Element | What it is |
|---|---|---|
| top | `btn-left` | left button |
| top | `btn-right` | right button |
| top | `btn-middle` | wheel click |
| top | `btn-wheel-up` | wheel up, the chevron above the wheel |
| top | `btn-wheel-down` | wheel down, the chevron below the wheel |
| top | `btn-dpi` | DPI key behind the wheel (optional) |
| top | `zone-dpi` | DPI indicator LED behind the DPI key |
| top | `zone-logo` | bar badge on the palm |
| top | `zone-receiver` | light of the wireless receiver, drawn as a small dongle beside the mouse |
| left | `btn-forward` | front thumb button |
| left | `btn-back` | rear thumb button |

### `ultralight-honeycomb`

Lightweight six-button mouse with a perforated shell (holes on the palm and
the rear of the thumb side), light under the base and a small palm badge.

| View | Element | What it is |
|---|---|---|
| top | `zone-underglow` | glow ring around the base |
| top | `btn-left` | left button |
| top | `btn-right` | right button |
| top | `btn-middle` | wheel click |
| top | `btn-wheel-up` | wheel up, the chevron above the wheel |
| top | `btn-wheel-down` | wheel down, the chevron below the wheel |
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
| top | `btn-wheel-up` | wheel up, the chevron above the wheel |
| top | `btn-wheel-down` | wheel down, the chevron below the wheel |
| top | `btn-dpi` | DPI cycle behind the wheel |
| left | `btn-forward` | front thumb button, above the thumb rest |
| left | `btn-back` | rear thumb button |

### `mmo-16-side`

Redragon Legend and Legend2: sixteen side keys in four columns, with the
shared top controls. RDCfg maps side keys 13–16 to button records 20–23.

| View | Element | What it is |
|---|---|---|
| top | `btn-left` | left |
| top | `btn-right` | right |
| top | `btn-fire` | fire |
| top | `btn-middle` | middle |
| top | `btn-wheel-up` | wheel up |
| top | `btn-wheel-down` | wheel down |
| top | `btn-dpi-up` | dpi up |
| top | `btn-dpi-down` | dpi down |
| top | `btn-profile` | profile |
| top | `zone-logo` | logo |
| left | `btn-side-1` | side 1 |
| left | `btn-side-2` | side 2 |
| left | `btn-side-3` | side 3 |
| left | `btn-side-4` | side 4 |
| left | `btn-side-5` | side 5 |
| left | `btn-side-6` | side 6 |
| left | `btn-side-7` | side 7 |
| left | `btn-side-8` | side 8 |
| left | `btn-side-9` | side 9 |
| left | `btn-side-10` | side 10 |
| left | `btn-side-11` | side 11 |
| left | `btn-side-12` | side 12 |
| left | `btn-side-13` | side 13 |
| left | `btn-side-14` | side 14 |
| left | `btn-side-15` | side 15 |
| left | `btn-side-16` | side 16 |
