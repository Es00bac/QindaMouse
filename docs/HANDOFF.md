# Handoff (2026-10-17)

## User policy correction and active test build

The user's later clarification supersedes earlier hardware/trace/review
requirements for every mouse: vendor utilities and drivers are authoritative;
hardware ownership/testing, native execution of every path and additional
model reviews are not prerequisites. No subagents or external model workers.

Support labels no longer impose hardware-confirmation opt-in. Missing native
trace metadata in this branch is informational rather than a model-wide gate.
Established Venus Pro writes and implemented vendor-derived configuration
paths are available. Specific unknown/incorrect encodings remain refused;
removed or unimplemented transactions still require implementation, not a
physical mouse. See AGENTS.md, DESIGN.md and VERIFICATION.md for the policy.

This is the small-families test build, not the final integration of all family
branches. Previous review findings and integration work remain outstanding;
neither hardware testing nor Astra is a condition for completing that work.

Claude's session hit its limit; Codex continues from here.

## On main (tested, 261 tests passing at 4d56459, docs-only commits since)
- Windows-parity core: spec `settings`, `factory`, `windows`, `layers`;
  driver `operations`/`features`/`factory_config`/`software_steps`/`parse_input`;
  `qindamouse/parity.py`, `cli parity`, parity column in `docs/DEVICES.md`.
- Beken family merged: Mad Catz M.M.O. 7+, Attack Shark R1/X3 (127 models).
- `docs/VERIFICATION.md` (how protocols are verified without the mice) and
  `lab/astra_review.py` (second-model review with GPT 6 Astra via
  `codex exec -m gpt-6-astra -s read-only`).
- Firmware updates are out of scope (see VERIFICATION.md): do not examine
  update images, bootloaders or updater checks.

## Branches with unfinished work (pushed to the hub, not merged)
Each ends with a "WIP: stopped ..." commit: untested; run the suite in
`docs/PROTOCOL_WORK.md` before merging, and merge `parity-small-holtek` into
`parity-small-families` first.

| Branch | Commits ahead of main | Scope |
|---|---|---|
| parity-holtek-redragon | 3 | Redragon macros and full RDCfg parity, reference traces |
| parity-asus-rog | 3 | Armoury parity, Spatha wheel fix, protocol doc rewrite in progress |
| parity-compx | 4 | ATK/VXE/Pulsar/Delux settings, lights, pairing, new art rows |
| parity-logitech | 2 | G-shift via layers, HID++ restructuring, LGS/G HUB evidence |
| parity-small-families | 5 | Venus Pro/XD7/M913 (areson), Venus MMO (holtek), Model O/GXT 970 (sinowealth) |
| parity-small-holtek | 2 | Venus MMO parity (merge into parity-small-families) |
| input-service | 1 | evdev/uinput service for host-side features |

Not started (empty branches): `parity-corsair`, `parity-razer`, `lab`
(the emulation lab in VERIFICATION.md), `parity-small-sinowealth`.

Briefs: `docs/PROTOCOL_WORK.md` (rules, parity deliverables) and
`docs/VERIFICATION.md` (fact tables, evidence, lab cases, Astra review).
Evidence exports live on qinda under `/mnt/storage/qindamouse-re/evidence/`.
