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

Normal regeneration uses only the committed geometry:

```
python3 tools/artgen/build.py
python3 tools/artgen/gallery.py --render-existing artifacts/illustrations-20261017
QT_QPA_PLATFORM=offscreen python3 -m unittest tests.test_art tests.test_art_models
```

The authoring tools use the system PyQt6, NumPy and Pillow packages. They are
development dependencies; loading the shipped artwork does not import Pillow
or NumPy. Follow the repository's Portage installation policy.

`import_models.py --build` is a separate reference-authoring operation. It
requires the private cache paths recorded in `catalogue.json`; reviewed source
choices and control coordinates live in `reviewed.py`. Do not use an automatic
gallery filename match as evidence of a model variant or an emitter location.
Where a controller slot has no established physical actuator, keep it in the
configuration inspector and document it rather than inventing a visible key.
