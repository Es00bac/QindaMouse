# Device connection verification — 2026-10-18

The wired **Razer Basilisk V3 (1532:0099)** now connects automatically through
the installed QindaMouse application as the regular desktop user. Firmware
1.2, live 1600 DPI, 1000 Hz, five X/Y stages, 26 normal/Hypershift bindings and
wheel settings read successfully. USB/HID generation
`15/0003:1532:0099.002E` remained unchanged: no replug or USB reset was needed.
Physical verification sent GET commands only and preserved the user's settings.
The updated desktop window was opened on the connected mouse.

## Changes

- Added the original wired V3, separately from V3 Pro, using its exact Synapse
  client. The configuration channel is interface 3, Consumer usage, report ID 0
  with a 90-byte feature body. Native controls cover current-profile button/key
  bindings and Hypershift, DPI/X/Y, polling and wheel settings.
- Audited all six Razer definitions against their original clients. They now
  select the configuration feature capability and prefer the vendor interface
  instead of requiring a Mouse input collection. Other models retain their
  documented codec scope; descriptor selection does not unlock guessed writes.
- Shared discovery distinguishes physical mice with empty/duplicate serials,
  refreshes stable receivers for pairing/wake, detects late access/descriptor
  readiness, retries failed opens and status reads, and reopens reused hidraw
  paths after a new USB/HID generation. Temporary scan failures retain sessions.
- Configuration operations share a physical-device process/thread mutex.
  Short writes fail without resending; input draining is bounded; USB poll
  hangup/error events report disconnection. Optional input setup retries late
  permissions. Clean Basilisk snapshots also refresh after a hardware profile
  change while staged edits remain intact.
- Added the wired V3's own measured manual top/side/base SVG. The catalogue now
  has 128 distinct model illustrations; earlier 127-model gallery receipts stay
  historical.

The [protocol document](../protocols/razer-basilisk-v3.md),
[source spans and hashes](basilisk-v3-source.json),
[other Razer collection audit](razer-collections-20261018.json), and
[connection policy](../USB_CONNECTIONS.md) describe the implementation.
Original sources are archived on qinda under
`/mnt/storage/qindamouse-re/basilisk-host-20261018/`; artwork originals also
reside in the existing private reference cache. No Astra or other model worker
was launched for this work.

## Verification

| Check | Result / evidence |
|---|---|
| Final source suites | **530 passed**, including all bundled protocol families, native reference fixtures, hotplug/access/generation cases, input service and model geometry. [Log](../../artifacts/detection-20261018/current-offline-checks.log) |
| GUI integration | Earlier combined run passed 540 checks, including 23 QML GUI regressions. Later backend behavior is covered in the final source suite; the final installed GUI was also rendered against the real mouse. [Integration log](../../artifacts/detection-20261018/offline-suite.log) |
| Vendor framing | Eight complete packet fixtures execute only the three original pure framing methods in an isolated Node VM. Full vendor bundles/installers do not execute. Payload inputs and original source hashes are recorded separately. |
| Staged package | All **353 runtime source files** match; 128 specs and 128 selected SVGs; required launchers/rules/service payload present. [Receipt](../../artifacts/detection-20261018/staged-package-payload.json) |
| Installed package | All **353 runtime source files** match the tested snapshot. [Receipt](../../artifacts/detection-20261018/package-payload.json) |
| Regular-user device read | Installed `/usr/share/qindamouse` modules, read/write ACL, interface 3, unchanged USB generation, GET commands only. User bindings/serial omitted. [Receipt](../../artifacts/detection-20261018/installed-device-read.json) / [reproducer](../../artifacts/detection-20261018/verify_connected_basilisk.py) |
| Installed GUI | Connected Basilisk, live DPI/polling and wheel controls, no staged changes. [Screenshot](../../artifacts/detection-20261018/installed-basilisk-performance.png) |
| Artwork | Own wired V3 manual geometry, cap joint, thumb trigger and underside switch. [Preview](../../artifacts/detection-20261018/basilisk-illustration.png) |
| Overlay metadata | `pkgcheck scan --exit error` passed. Python 3.15/VCS visibility and redundant slash-strip advisories are nonblocking. [Log](../../artifacts/detection-20261018/pkgcheck-r4.log) |
| Normal Portage selection | The synchronized standard overlay resolves r4 with `gui,input-service,-test`, without a temporary overlay or keyword override. [Log](../../artifacts/detection-20261018/default-portage-check.log) |

## Portage delivery

Installed `app-misc/qindamouse-0.1.0_p20261017-r4`, with `gui input-service -test`
and Python 3.14, pins runtime **a183188157d8325ca465e4b452e89780a80c8782**.
The optional ebuild test phase was disabled; the explicit source suites above
provide validation. The staged image is 26.5 MiB. Portage installed every
runtime/system file and accepted the exact r4 keyword through its configuration
tools. Other pending host configuration updates were left untouched.

r3's first regular-user check exposed a post-install guard bug: EAPI 7+ supplies
an empty live `EROOT`, so comparison with `/` skipped the access refresh. r4
corrects that guard and retains r3 for historical reproduction. The package
reloads and refreshes attached supported USB parents and their hidraw/input
children; no manual device chmod or replug is required. The optional service
remains disabled/inactive. [Install log](../../artifacts/detection-20261018/portage-install-r4.log)

Overlay master **331254a0b464647dcb24956914c636a692f998ad** publishes the recipes
and package handoff on qinda. Desktop profiles and delivery metadata are
unchanged. Source work is preserved on `fix/hotplug-basilisk-20261018` and the
matching qinda checkout; the runtime pin is immutable.

This establishes connection handling and the implemented controls. Complete
RGB/profile serialization, macros, calibration and advanced assignments remain
named codec gaps. They are independent of hardware ownership or confirmation;
specific unsupported operations remain refused. Existing opaque bindings and
other onboard slots are preserved.
