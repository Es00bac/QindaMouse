# QindaMouse

Configure gaming and MMO mice on Linux: button bindings, keys and media keys,
macros, DPI stages, polling rate, lighting and onboard profiles, written to the
mouse itself so they work everywhere without software running.

QindaMouse is one self-contained library and app. It talks to the kernel's
hidraw devices directly and does not need hidapi, libratbag, OpenRAZER, ckb-next
or any other tool or daemon. Each controller chip family has one driver, and
each mouse model is a data file plus an illustration, so the window adapts to
whatever is plugged in.

![Buttons page](docs/screenshots/buttons-venus-pro.png)

## Status

Early. The UtechSmart Venus Pro is verified on hardware; other mice are being
added from their vendors' Windows software. Every mouse has a support level:

| Level | Meaning |
|---|---|
| Verified | Configuration behavior independently checked against exact vendor behavior and offline comparisons; optional device checks may corroborate it. |
| Read verified | Read path verified; implemented vendor-derived writes are available. |
| Decoded | Protocol derived from vendor utilities and drivers; implemented writes are available, with a backup saved before the first write. |

Hardware tests are optional for every model. They are never a prerequisite
for configuration or protocol verification. Exact vendor behavior, source
analysis and offline comparisons are the reference; unsupported or incorrect
protocol operations are refused individually.

A mouse counts as fully supported only when everything its vendor's Windows
software does with it works here too: buttons, macros, DPI, polling,
lighting, profiles, sensor and power settings, pairing and the rest. The
list in [docs/DEVICES.md](docs/DEVICES.md) names what each mouse still
lacks (`python3 -m qindamouse.cli parity` prints the same).

## Running

Requirements: Python 3.10+, PyQt6 with QtQuick, and the QindaTK QML module for
the window. The library and the command line need only Python.

```bash
python3 -m qindamouse                 # the window: connected mice plus demo mice
python3 -m qindamouse --demo          # demo mice only; nothing touches hardware
python3 -m qindamouse.cli list        # supported mice that are connected
python3 -m qindamouse.cli read        # print a mouse's current settings
python3 -m qindamouse.cli nodes       # every hidraw device, to identify a new mouse
```

The Portage `app-misc/qindamouse` package owns the generated hidraw access
rules and launchers. Reconnect the mouse or receiver after installation.
The optional `input-service` USE flag supplies computer bindings, a host macro
library and application profiles, including its user unit, input access rules
and uinput module configuration. See [the service guide](docs/INPUT_SERVICE.md).

## Helping a mouse become verified

If you own a mouse marked *Decoded*, run

```bash
python3 -m qindamouse.cli report
```

and compare the printed settings with what the vendor software shows. Reading
never writes to the mouse. Post the report to add optional hardware
corroboration. Support labels describe evidence provenance; hardware ownership
or a write test is not required to enable an implemented vendor-derived write.

## Adding a mouse

A model whose chip family is supported needs only a JSON spec in
`qindamouse/devices/` (see [docs/DESIGN.md](docs/DESIGN.md)). A new chip family
follows [docs/PROTOCOL_WORK.md](docs/PROTOCOL_WORK.md): the protocol is decoded
from the vendor's own Windows utility for interoperability, documented in
`docs/protocols/`, and tested offline against an emulated device. Code from
other projects is never copied, and vendor software is never redistributed.

## Layout

```
qindamouse/          the library (Qt-free): specs, actions, drivers, session, CLI
qindamouse/ui/       the QindaTK window
qindamouse/devices/  one JSON spec per mouse model
qindamouse/art/      original SVG illustrations, one per body shape
docs/                design, protocols, art, devices, screenshots
tools/               generators (udev rule, device table, art) and screenshots
```

QindaMouse started as a fork of Venus Pro Config; that app's files remain at
the top level for now (see [docs/legacy/VENUS_PRO_README.md](docs/legacy/VENUS_PRO_README.md)).

## License

MIT, see [LICENSE](LICENSE).
