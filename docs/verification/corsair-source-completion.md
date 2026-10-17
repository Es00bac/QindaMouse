# Corsair source completion — 2026-10-17

This checkpoint supersedes the trace-only restrictions in the historical
Corsair review JSON files. Exact vendor static source, disassembly, tables
and offline simulation are authoritative for these changes. No additional
model review or physical-device confirmation is required.

Sources are iCUE 4.33.138 host configuration DLLs: LegacyProtocols.dll SHA256
`903cdc5e434f812220a161bc7fe816f436101761d2ba1c02c6711543f4850ede` and iCUE.dll
`42f8146caad8f5a5814d9b4e80d312552ddce432c59c7debf934ff025cc8c45a`. Existing
decompilations were inspected through the read-only Ghidra endpoint on
qinda. The source export is retained outside git at
`qinda:/mnt/storage/qindamouse-re/evidence/corsair/completion-static/corsair-transport-static-20261017.txt`,
SHA256 `5341cc42d608e8842ba49f6345ea5479a5da9ea03accb3d6325d1a5ad7c55635`.
No vendor code, native DLL, Wine, updater or firmware image was run.

The actual transport defects were fixed:

- NXP selects P00 feature reports or P04/P05 output/input reports from USB
  string descriptor4, as `NxpHidIoBase::initProtocolVersion` at
  `0x18005edd0` does. Unsupported versions send no configuration request.
  The previous descriptor-usage inference is removed.
- Bragi reads USB string5 at `0x180bff960`. The exact parser at
  `0x1815152e0` accepts BPnn with optional R/H flags. H selects extended
  three-byte headers at `0x181537f40`/`0x181537de0`; the compact form remains
  supported. Requests no longer assume every mouse uses compact headers.
- R selects output report ID2 (`0x180c52a70`) and input report ID1
  (`0x180c51aa0`). Without R reports are unnumbered. Input/output body sizes
  come from the actual HID descriptor, matching caps use at `0x180c390b0`.
  The previous universal report ID0/64-byte assumption is removed.
- Receiver routes are validated by read-only addressed UsbPid replies. The
  bitmap is used only to detect an empty receiver; no bitmap-bit offset is
  guessed. Compact addresses1-7 and extended addresses1-32 are inspected.
  This also identifies an extended receiver's mouse at address8.
- NXP production DPI edits write only the explicitly edited stage records
  and current-stage selection. Unknown sniper mask bits and unedited
  records are preserved. Changing enabled flags/count without authoritative
  sniper state is specifically refused, with no partial write.

The standard USB string reader uses the matched hidraw node's USB parent,
checks its VID/PID, and issues GET_DESCRIPTOR only. It requires O_RDWR
because [Linux usbdev_do_ioctl](https://github.com/torvalds/linux/blob/v6.18/drivers/usb/core/devio.c)
checks write access for all USBFS ioctls, including reads. Generated udev
rules grant active-user access to the exact Corsair IDs. No interface is
claimed, detached or reset.

All33 specs have had blanket `write_verification` and `read_verification`
fields removed. Unsupported hardware-profile serialization, onboard action
records, sensor/power settings, unsupported lighting and charging-status
decoding remain explicit gaps. Bragi writes that return InvalidState stop;
the driver does not invent a host-mode transition to bypass that refusal.
The M65 axis workaround remains restricted to equal paired axes.

Host bindings also remain unavailable for this family: its opaque default
button records provide no unique evdev triggers, firmware trigger assignment
is not implemented, and there is no vendor host-mode hook. The driver marks
software macros, application profiles and their host-only actions unavailable
for parity reporting until that routing is implemented. Availability of the
generic input service alone does not establish Corsair host-action support.

The root integration owns the shared operation-specific write gate and
removal of support-label opt-in. Family test fixtures retain compatibility
with the older gate in this branch while testing explicit incorrect polling
metadata instead of a hardware-confirmation requirement. Shared descriptor
metadata/parser commit `0511284` is included as `8c16cf3`.

Validation: 79 focused tests passed: 39 Corsair, one indexed-USB-string,
27 core/registry, eight hidraw, one generated-udev and three art tests.
The source export and protocol document identify the primary evidence;
literal-byte regressions cover transport flags/IDs/sizes, unsupported protocol
selection, extended receiver address8, partial NXP stage writes, model limits,
property errors and restore ordering. `git diff --check` passed. Broad Qt
coverage is owned by the final combined integration run; it was not repeated
here. No real input/hidraw/uinput/USB node, service or vendor binary was opened
or started, and no software was installed.
