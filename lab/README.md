# Host configuration reference traces

`reference_trace.py` regenerates protocol bytes by executing a vendor's
**host report-builder instructions in Ghidra's p-code emulator**. It never
starts the vendor executable, imports a QindaMouse driver, opens a device,
or supplies an operating system or network to emulated code. The only
executed native process is the already-installed Ghidra analysis tool.

Update images, bootloaders, update modes, updater checks and firmware
execution are excluded. Only isolated host configuration functions belong
in this lab. A case must cite the static evidence establishing its entry,
ABI, inputs, helpers and capture point.

## Regenerating a trace on qinda

Use the already-installed `/opt/ghidra` and Python; install nothing. From a
QindaMouse checkout on qinda:

```
python3 lab/reference_trace.py lab/cases/holtek.json active-profile-3-commit \
  --output tests/fixtures/holtek/active-profile-3-commit.json
python3 lab/reference_trace.py lab/cases/holtek.json active-profile-3-commit \
  --check tests/fixtures/holtek/active-profile-3-commit.json
```

The runner checks the vendor binary's SHA256 before and after the run. The
manifest uses absolute paths on qinda; vendor files remain read-only and
outside git. Ghidra projects, JVM temporary files and logs live beneath
`/mnt/storage/qindamouse-re/verification-lab/` and each run removes its own
temporary directory. Override `--scratch` only with another dot-free path
beneath `/mnt/storage/qindamouse-re/`. Never use qinda's `/tmp`.

On a machine without Ghidra or vendor files, check fixture provenance with:

```
python3 lab/reference_trace.py lab/cases/holtek.json active-profile-3-commit \
  --validate tests/fixtures/holtek/active-profile-3-commit.json
python3 -m unittest -q tests.test_reference_trace
```

On qinda, `python3 lab/check_memory_boundaries.py` runs five deliberate
negative cases against the real host instructions: missing RAM for vendor
loads, vendor stores, hook reads, helper reads and helper stores. Each must
fail without generating a fixture. Instruction bytes are never patched.

`--validate` checks the saved metadata and bytes against the case; it does
not rerun the emulator. `--check` reruns the vendor function and compares
the whole regenerated artifact, including recorded emulator version.

## Case format

`lab/cases/<family>.json` has `version: 1`, `scope: "host-report-builder"`,
`family`, `source` and `cases`. `source` contains the absolute `binary`, its
`sha256` and a description establishing that it is host configuration code.
Each case contains:

- `id`, semantic `inputs`, and `evidence` citations;
- `bits`: 32 or 64 (little-endian x86), `entry` and `stop` addresses;
- `registers`: starting register values; physical register storage is zeroed
  before applying inputs, so partial-register writes preserve other bytes.
  Wider inputs are applied first, then narrower aliases; equal widths use
  lexical name order. JSON object order never changes execution. Addresses
  and integers may be decimal numbers or `0x` strings;
- `memory`: ordered `{address, size?, data?}` regions. Each is zero-filled,
  then its optional hexadecimal `data` is copied at the start. Later
  entries can patch earlier object/stack allocations. Declared memory is
  the complete writable address set for both p-code and helper writes;
  stores cannot silently allocate additional pages. Total allocation is
  limited to 16 MiB, and spans cannot wrap the ABI's address space.
  Program image bytes come from Ghidra's PE loader;
  initialization or execution that changes executable image bytes fails;
- `execution`: half-open `[start, end)` instruction intervals. Reaching any
  other instruction address fails, except explicit hooks, stubs and stop.
  `max_steps` bounds instruction/helper dispatches (default 100,000);
- `hooks`: capture boundaries intercepted before executing device code,
  with `at`, `kind` (`feature`, `output`, or `record`), `buffer`, `length`, and an
  `evidence` citation. Use `record` for an internal field/record writer rather
  than a HID sink. The hook captures bytes from emulated RAM and returns
  their length, or the specified `return` value. `stack_pop` defaults to
  zero for cdecl and x64; set it for a callee-cleanup ABI;
  hook captures use the historical JSON array name `reports`; their `kind`
  distinguishes an encoded record from a HID report buffer. A record hook
  does not establish transport or complete transaction proof;
- `stubs`: only documented `memset`, `memcpy`, or pure `return` helpers.
  Memory stubs take `dest`, `length` and `value`/`src`. A return stub must
  not replace packet construction or a checksum. It may skip stack-cookie
  validation or return a known deterministic acknowledgement. Every call
  and returned value is recorded in the fixture;
- optional `observations`: `{id, kind: "record", address, length}` captures
  where `address` is a selector object, such as `{"value": "0x10001003"}`
  or `{"reg": "RAX"}`, rather than a scalar address;
  a final encoder buffer at `stop`, useful for a pure record encoder before
  caller-managed transport. `address` is a selector object, such as
  `{"value": "0x10001003"}` or `{"reg": "RAX"}`, rather than a scalar.
  This is a record trace, not a complete HID report trace;
- optional `expected_reports`: fail if the sink is reached a different
  number of times.

A selector such as `buffer`, `dest` or `return` is one of `{value: number}`,
`{reg: "RDX"}`, `{stack: byte_offset, size?: bytes}` or
`{memory: address, size?: bytes}`. Stack and memory selectors read a
little-endian scalar; their default width is the ABI pointer size. The
stack offset is measured at the intercepted function's entry, including
the return address. Thus x86 cdecl
`hid_send_feature_report(handle, buffer, length)` uses offsets 8 and 12.

An initial sentinel return address placed on the emulated stack may be the
case's stop address. No instructions execute at stop. Calls into unknown
code, uninitialized RAM reads, unsupported p-code, unexpected report counts
and instruction-budget exhaustion fail the run and produce no fixture.
RAM reads use strict initialized-span checks, with fatal exceptions for
missing bytes; returning false from a Ghidra fault handler is insufficient.

## What a fixture proves

Each committed `tests/fixtures/<family>/<case>.json` records the binary
SHA256, a canonical SHA256 of the complete case definition, the exact
semantic inputs, entry/stop addresses, Ghidra version, language, instruction
count, helper calls and captured bytes. Generation is deterministic and
does not contain a timestamp. Driver tests can compare encoded records or
complete planned reports with these bytes without loading vendor code.

A fixture proves only its traced path and inputs. It does not establish a
device's USB identity, model capacities, factory defaults or all alternate
branches. Static evidence remains `static` until a corresponding case has
run. A partially captured record does not establish framing or transport
ordering. CIL/.NET and JavaScript builders are not handled by this native
p-code runner; keep such work explicitly pending rather than inventing a
native trace or relabeling copied constants.

`astra_review.py` independently reviews the driver, specs, protocol notes,
tests and exact host-configuration evidence. Pass `--vendor` for each
permitted configuration path. Its read-only prompt explicitly excludes
firmware and updater material and checks that trace claims are truthful.
