# artgen

Generator for the mouse illustrations in `qindamouse/art/`. Each shell is a
module in `shells/` named after its art id (`-` written as `_`); its
`build()` returns the document and `build.py` writes
`qindamouse/art/<art-id>.svg`. The app only reads the SVG files. To change a
shell, edit its module and regenerate rather than hand-editing the output.

Needs Python 3 with numpy and PyQt6 (QtGui path maths only, no window). On
Gentoo: `dev-python/numpy`, `dev-python/pyqt6`.

## Regenerate

From the repository root:

```
python3 tools/artgen/build.py                  # every shell (about 25 s)
python3 tools/artgen/build.py mmo-12-side      # one or more, by art id
python3 -m tests.test_art --render docs/art-previews
python3 -m unittest -q tests.test_core tests.test_art
```

Output is deterministic: rebuilding an unchanged module rewrites an identical
file, so `git diff` shows exactly what an edit changed.

| Shell | Module |
|---|---|
| `mmo-12-side` | `shells/mmo_12_side.py` |
| `mmo-12-side-g-shift` | `shells/mmo_12_side_g_shift.py` |
| `mmo-swappable-6` | `shells/mmo_swappable_6.py` |
| `mmo-7-side` | `shells/mmo_7_side.py` |
| `mmo-8-side` | `shells/mmo_8_side.py` |
| `mmo-9-side` | `shells/mmo_9_side.py` |
| `ergo-6` | `shells/ergo_6.py` |
| `ergo-7` | `shells/ergo_7.py` |
| `ambi-5` | `shells/ambi_5.py` |
| `sym-6` | `shells/sym_6.py` |
| `ultralight-honeycomb` | `shells/ultralight_honeycomb.py` |
| `vertical-ergo` | `shells/vertical_ergo.py` |

## How a shell is built

- `geom.py`: smooth curves through design points (centripetal Catmull-Rom),
  regions with Qt boolean ops (`&`, `|`, `-`, `grow`, `opened` to round
  corners), and the fitter that writes a region back as compact path data.
- `parts.py`: the shared look and naming: top face inset from the outline,
  the wheel channel, wheel and tread, pills, glints and rims, the side shell
  (ground shadow, wheel, skirt, main button seam), key grids and the recess
  around them, honeycomb holes, and the wheel extras (`wheel_steps` for the
  wheel up/down chevrons, `tilt_wedges`, `wheel_light`, `pod`). `GAP` (4 units)
  is the space between buttons.
- `svgw.py`: writes one file. Side views are drawn in local x 0..600 with the
  front on the left and placed in their box; a right view is the left one
  mirrored (`sx=-1`). Key caps and badges are written exactly as lines and
  arcs.

A top view goes: outline points, `face_inset` for the top face, `bed = face &
above(split)` for the button area, then each button is its part of the bed
minus the channel and its neighbours, shrunk by `GAP / 2` and rounded with
`opened()`. Element ids, tones and paint order follow `docs/ART.md`.

## Adding a shell

Copy the closest module to `shells/<art_id>.py`, change the art id, title,
outline points and parts, run `build.py <art-id>`, render the previews and
look at them, then add the shell's table to `docs/ART.md` (the tests check
the table against the file).
