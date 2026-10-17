# Combined integration validation — 2026-10-17

The Claude/GLM family continuations, emulation lab and input service are
integrated on `finish/integration-20261017`, based on main `724f7d1`.
The final runtime pin is `fad8004bded5dc5eb9d4000b89887abe599d3b21`.
Subsequent commits only add the package recipe, documentation, generated
device-guide wording and this validation evidence.

The source branch is preserved at `qinda:~/git/QindaMouse.git`. The matching
overlay branch is `finish/qindamouse-package-20261017` at
`qinda:~/git/QindaGentoo.git`, containing
`app-misc/qindamouse-0.1.0_p20261017-r1`. Main is unchanged and no package
has been installed or service activated by this continuation.

## Final checks

All tests used synthetic transports, existing captures, or demo devices.
No real hidraw, event or uinput node was opened. No vendor application was
run natively or under Wine, and no firmware/updater work was performed.

| Check | Result | Evidence |
|---|---|---|
| Combined core, input service, transport, reference fixtures and every family | 484 tests passed, 5.212 s | [Offline log](../../artifacts/verification-20261017/combined-offline-final.log) |
| Receiver discovery and legacy Venus protocol/session/macro regressions | 49 tests passed, 0.162 s | [Supplemental log](../../artifacts/verification-20261017/legacy-and-discovery-final.log) |
| Current QindaMouse GUI and software bindings | 22 tests passed, 397.717 s; includes all 127 model definitions and their pages | [GUI log](../../artifacts/verification-20261017/combined-ui-final.log) |
| Portage phases through install into a private image | Passed with `gui input-service -test`; 7.2 MiB image | [Portage log](../../artifacts/verification-20261017/portage-stage.log) |
| Image payload | All runtime source files, 127 specs, QML/art, legacy codecs and required launchers/configuration match | [Payload receipt](../../artifacts/verification-20261017/package-payload.json) |
| Staged CLI imports and parity commands | Passed from `/var/tmp`, outside the source checkout; checks expected success/gap return codes | [CLI smoke log](../../artifacts/verification-20261017/package-cli-smoke.log) |
| Staged GUI | Demo Venus Pro lighting rendered and visually inspected | [Screenshot](../../artifacts/verification-20261017/packaged-venus-lighting.png), [log](../../artifacts/verification-20261017/package-gui-smoke.log) |
| Syntax, generated files and whitespace | Ebuild syntax and `git diff --check` passed; device table and udev rules match their generators | Source/overlay recipes and generated files |

Total: 533 offline tests plus 22 current GUI tests, all passing. Negative
service fixtures intentionally log malformed-config, permission and scan
errors; those expected messages are followed by a passing test result.
`tests.test_astra_review` only exercises the historical helper's argument
validation and scoping; it launches no model process.

The two historical Widgets suites `test_ui_staged` and `test_ui_rgb` cannot
import with this host's PyQt6 because QtTest is absent. They are not included
in the passing totals. The current QML suites pass. `pkgcheck` is not
installed; recipe syntax and actual Portage image staging were checked
without installing additional software.

## Reproducing the source checks

Run these from the source root with
`QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software`:

```sh
python3 -m unittest -q \
  tests.test_core tests.test_hidraw tests.test_udev tests.test_art \
  tests.test_input_service tests.test_reference_trace tests.test_astra_review \
  tests.test_usbstrings tests.test_driver_areson tests.test_driver_areson_oem \
  tests.test_driver_asus_rog tests.test_driver_beken tests.test_driver_compx \
  tests.test_driver_corsair tests.test_driver_holtek \
  tests.test_driver_holtek_redragon tests.test_driver_logitech \
  tests.test_driver_razer tests.test_driver_sinowealth

python3 -m unittest -v tests.test_registry_transport_pending \
  tests.test_areson_protocol_offline tests.test_session tests.test_macro_draft

python3 -m unittest -v tests.test_ui tests.test_ui_software
```

The package was staged through Portage with the new overlay worktree in
`PORTDIR_OVERLAY` and `PORTAGE_TMPDIR=/var/tmp/qindamouse-finish-20261017`,
running `manifest clean unpack prepare configure compile install`.
The ebuild's optional test phase was disabled; the explicit source suites
above provide the reported test results. The private image is under
`portage/app-misc/qindamouse-0.1.0_p20261017-r1/image` in that temporary root.
Smoke tests set `PYTHONPATH` to its `usr/share/qindamouse` and isolated XDG
configuration/data/cache directories. They do not use the installed launchers
or touch a physical device.

## Scope and known limits

Feature-scoped gates preserve supported writes while rejecting concrete
unknown encodings. The [handoff](../HANDOFF.md) summarizes the integrated
repairs. [DEVICES.md](../DEVICES.md) remains the model-by-model parity record:
127 audited models, one at full Windows parity, 126 with named gaps. This is
a validated integration candidate, not a claim that all vendor features are
implemented. Firmware updates remain excluded by design.

- Redragon reads exact vendor-defined fields and keeps unread state unknown.
  Its snapshots identify themselves as partial and non-restorable. Unknown
  macro bodies, grouped setting companions and type-4 lighting headers are
  never synthesized. Browser host dispatch and OS pointer speed remain gaps.
- CompX receiver effects, Holtek complete button/macro Apply, specific
  Logitech codecs/defaults/LS2 pairing, Corsair hardware-profile and
  host-trigger serialization, and ASUS Spatha five-minute sleep retain
  specific refusals or named gaps.
- Razer's implemented path is wired Naga Pro polling, with exact feature
  descriptor sizing, correlated replies, checksums, bounded polling and no
  mutating resend. Other model/operation codecs remain unavailable.
- Input-service acquisition cancels uncertain grab-boundary presses and
  completes releases on the original event node. A press racing cancellation
  can pass as a native tap; it never also runs its configured host action.
  See the [service completion report](input-service-completion.md).

Missing physical hardware, a native trace of every path or another model
review is never a reason to disable the implemented paths or postpone
integration. Vendor evidence stays outside git on qinda under
`/mnt/storage/qindamouse-re/evidence/`. Family reports link the exact exports
and fixture comparisons:
[small families](small-families-resolution.json),
[Redragon](redragon-field-read-resolution.json),
[CompX](compx-controller-resolution.json),
[Logitech](logitech-review-response.md),
[ASUS](asus-rog-review-response.md),
[Corsair](corsair-source-completion.md), and
[Razer protocol](../protocols/razer.md).

The user authorized workers for this continuation. Three Sol workers and one
Luna documentation worker were used, with no Astra, external model reviews
or delegated worker fan-out. Archived review documents describe prior work;
they do not impose a new review requirement.
