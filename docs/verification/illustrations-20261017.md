# Model illustration verification — 2026-10-17

All 127 device definitions select their own model SVG. The drawings use 222
measured reference surfaces from 163 original files: native vendor utility
assets, official product galleries and manufacturer manuals. Every reference
hash matches its archived file on qinda. The complete sources, crops, rotations
and control maps are indexed in [ART_MODELS.md](../ART_MODELS.md).

The implementation is commit `a2d6f3e29f1283bd3725cf5a5e9f260f8fe7313b`, on
`illustrations/model-20261017` and `finish/integration-20261017`. The integration
continues the combined protocol/input-service candidate; main remains unchanged.

## Visual review

The [searchable gallery](../../artifacts/illustrations-20261017/index.html)
contains 127 full-size previews and six contact sheets. Its upper row shows
the theme-painted illustration; its lower row identifies the selectable
controls. The [manifest](../../artifacts/illustrations-20261017/manifest.json)
records the final SVG and measurement-catalogue hashes.

Shells retain their measured proportions, cap joints, grips, honeycomb,
markings and light surfaces. Spatha uses its irregular six-key thumb cluster
and two upper-left keys. G600 retains its three finger caps; M.M.O. 7+ retains
its modular frame, thumb wheel and five-direction actuator. Naga models use
their own manuals and detachable plates. Wired Venus and Venus Pro have
separate shells. Both actual M800/M900 moulds are selectable for the shared
Delux controller definitions. Genuine shell-family variants may share a
measurement while retaining individual SVGs and control maps.

These are editable vector illustrations measured from documented projections,
not CAD dimensions. A photographed three-quarter view remains in that
projection. Where no clean flank exists, the thumb view enlarges the same
model's real edge; where a base photograph is unavailable, a switch diagram
uses the model's perimeter and omits unestablished feet. No reference bitmap
is embedded or loaded by the application.

Seven Redragon controller Sniper slots and wired Venus's pending profile
record have no separately established cap in the source render. They remain
configurable in the inspector, without an invented actuator. Eleven models
use a separate lighting selector swatch for an emitting surface absent from
the reference. Each exception is named in the catalogue and manifest.

## Validation

| Check | Result | Evidence |
|---|---|---|
| Offline library, driver and artwork regression suites | 543 tests passed | [Log](../../artifacts/illustrations-20261017/offline-checks.log) |
| Current QML GUI suites | 23 tests passed, including every device demo, outline clicks and alternate-shell selection | [Log](../../artifacts/illustrations-20261017/gui-checks.log) |
| Final artwork geometry and model coverage | 14 tests passed after the final keypad adjustments | [Log](../../artifacts/illustrations-20261017/art-checks.log) |
| Original reference archive | All 163 files match their SHA-256 records | [Receipt](../../artifacts/illustrations-20261017/source-integrity.json) |
| Device settings comparison | All 127 match the integration baseline after excluding artwork fields | [Receipt](../../artifacts/illustrations-20261017/settings-integrity.json) |
| Regeneration without reference files or network | Representative complex models reproduce identical SVG bytes; final G600/Venus Pro layouts checked again | [Initial](../../artifacts/illustrations-20261017/regeneration-checks.log), [final](../../artifacts/illustrations-20261017/final-regeneration-checks.log) |
| Portage phases through private image installation | Passed; 25.9 MiB image, 348 matching runtime files and all required launchers/rules/service files | [Stage log](../../artifacts/illustrations-20261017/portage-stage.log), [payload](../../artifacts/illustrations-20261017/package-payload.json) |
| Staged runtime smoke checks | All 127 model drawings load, CLI parity returns its expected codes, Venus Pro demo renders | [CLI](../../artifacts/illustrations-20261017/package-cli-smoke.log), [GUI](../../artifacts/illustrations-20261017/package-gui-smoke.log), [screenshot](../../artifacts/illustrations-20261017/packaged-venus-pro.png) |
| Overlay metadata on qinda | `pkgcheck scan --exit error` passed; existing VCS-visibility and Python 3.15 compatibility advisories remain | [Log](../../artifacts/illustrations-20261017/pkgcheck.log) |

The geometry checks require every input cap to be one closed shape, separated
from other inputs by at least two view units, and inside its view box. They
also check physical-control coverage, model-specific source records, MMO key
numbering, underside controls, alternate moulds and view-scoped callout bounds.
Regression cases cover writable background removal, a closed curve with one
corner and nested lighting-rim holes.

Protocol codes, driver indices, actions, defaults, capabilities and support
semantics are unchanged from `d355224`. The artwork work used offline source
analysis, local vector rendering and demo interfaces; it sent no mouse writes.

## Package candidate

Overlay commit `b157d780fdd1720970ba4c47e78567ac70b6b913` adds
`app-misc/qindamouse-0.1.0_p20261017-r2`, pinning runtime commit `a2d6f3e`.
Earlier recipes remain intact. The optional package remains outside delivery
metadata and desktop profiles. No host merge or service activation occurred.

Portage ran `manifest clean unpack prepare configure compile install` with
`PORTDIR_OVERLAY=~/work_space/QindaGentoo-qindamouse-finish`,
`PORTAGE_TMPDIR=/var/tmp/qindamouse-illustrations-20261017` and
`USE="gui input-service -test"`. The ebuild test phase was disabled; the explicit
source suites above provide the test results. The image is under
`portage/app-misc/qindamouse-0.1.0_p20261017-r2/image` in that temporary root.
The [payload comparison](../../artifacts/illustrations-20261017/verify_package.py)
can be rerun with source-checkout and image-directory arguments. Smoke checks
set `PYTHONPATH` to the image's `usr/share/qindamouse` from outside the source
checkout and use isolated XDG directories for the GUI.

## Reproduction

```
python3 tools/artgen/build.py
python3 tools/artgen/gallery.py --render-existing artifacts/illustrations-20261017
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software python3 -m unittest -v tests.test_art tests.test_art_models
```

Normal regeneration uses the committed measurement catalogue. Original
reference re-import is an explicit authoring operation and requires the private
cache. Original web/manual files are archived at
`qinda:/mnt/storage/qindamouse-re/art-20261017/reference-cache/`; native vendor
files retain their catalogue paths below `/mnt/storage/qindamouse-vendor/`.
