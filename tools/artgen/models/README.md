# Model artwork sources

`catalogue.json` records the measured silhouettes, explicit per-model control
positions and reference provenance used by `model_art.py`. Drawings share
wheel/key construction helpers; they do not inherit a generic mouse body.

Original vendor utility images and downloaded product reference photos stay
outside git, in the artwork reference cache and on qinda. The committed data
contains product geometry and hashes, with source paths/URLs for inspection.
SVG output contains native, editable paths only. It never embeds a bitmap.

Keep control identities separate from visual placement. Changing a physical
button's view must not alter its driver index, code or binding semantics.
Scroll-up/down are sectors of the actual wheel, not extra invented case keys.
Use underside views for underside controls. Keypad numbering follows the
specific manufacturer's physical labels rather than a universal row order.
