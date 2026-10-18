# Automatic device connections

QindaMouse discovers supported mice from kernel HID descriptors and USB parents.
It chooses each protocol's configuration collection, independently of pointer,
keyboard and consumer input collections. USB IDs, report capabilities and vendor
interface preferences come from the device definitions and original utilities.
An unknown device ID still requires a source-backed definition; it never receives
a guessed chipset protocol. Known bootloader IDs are excluded before matching.

The GUI and optional input service track physical identity separately from
serial strings and hidraw names. Two identical mice with empty or duplicated
serials remain separate. A reused hidraw path with a new USB/HID generation
reopens the connection. Scans include descriptor readiness and access changes,
and periodically reprobe stable receivers so pairing or wake does not require
USB re-enumeration. Temporary discovery failures retain working sessions.
Failed opens retry with bounded backoff; live status recovers after transient
failures. Source setup failures caused by late event/uinput access also retry.

Protocol operations are serialized per physical USB parent across threads and
QindaMouse processes. Reply caches are generation-specific and expire. Short
writes fail clearly without resending them; continuous input draining is bounded;
USB hangup/error poll events are disconnects rather than empty timeouts.

Portage installs the generated access rules. New devices receive udev desktop
session ACLs automatically. After an upgrade, the package also reloads the rules
and refreshes attached supported USB parents and their hidraw/input children.
With `USE=input-service`, it loads the packaged uinput configuration immediately
when the running kernel supports it. There is no blanket USB reset, detach,
manual chmod, world-writable device rule or global autosuspend change.

The input service remains optional. Enable it in the application or with
`systemctl --user enable --now qindamouse-service.service` when host bindings
are wanted. Installing the package does not enable it or discard GUI edits.

For the wired [Basilisk V3](protocols/razer-basilisk-v3.md), clean snapshots also
refresh after the hardware onboard-profile button changes slots. Staged edits
are retained; discarding them loads the new slot. Writes verify the onboard slot
again before sending settings. Physical verification uses read commands only;
offline source analysis and emulation establish write codecs without hardware
confirmation or an experimental opt-in requirement.

Regression coverage lives in `tests/test_discovery.py`, `tests/test_channel.py`,
`tests/test_hidraw.py`, `tests/test_input_service.py`, the per-family protocol
suites, and the exact Razer source/fixture receipts under `docs/verification/`.
