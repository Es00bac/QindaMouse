> Historical quota checkpoint, superseded by [the completed integration handoff](../HANDOFF.md).

# Quota checkpoint (2026-10-17)

Full continuation remains unfinished. The user requested slower work with
9% weekly allowance remaining and reset expected by EOD Pacific. Expensive
parallel reviews were stopped. Do not automatically restart them. Work is
pushed to qinda; main remains `724f7d1`. This documentation checkpoint is on
`handoff-checkpoint-20261017`. The original handoff below is historical.

| Branch | Known checkpoint | Status / outstanding work |
|---|---|---|
| `lab` | `ca215a1` | Independent review cleared critical/major issues; final native replay evidence and two XD7 field fixtures. |
| `parity-razer` | `dedef58` | Review cleared critical/major issues; 66 full Qt tests passed, 52 targeted checks after final notes. |
| `parity-corsair` | `6b71364` | 94 full Qt tests passed; third review interrupted. |
| `parity-asus-rog` | `3f09d00` | 91 targeted checks passed; third review interrupted; full Qt rerun pending. |
| `parity-logitech` | `576fb45` | Transport freeze and receiver-discovery guard pushed; 49 family/registry checks passed. All 13 critical/major r2 findings remain open; partial codec corrections saved externally on qinda. |
| `parity-compx` | `f5b289d` | 33 family checks passed; independent re-review interrupted. |
| `parity-holtek-redragon` | `618f7fb` | 51 family/provenance checks passed; r3 completed with two critical findings: Combo modifier usages and Fire key-usage validation. Fixes/re-review pending; real hardware remains gated. |
| `parity-small-holtek` | `158dd58` | 73 full Qt tests passed; third review interrupted. |
| `parity-small-families` | `8228acb` | Areson fixes: 79 core/family checks passed. Sinowealth through `4970c9a`: 21 family checks passed. Both need renewed independent review. |
| `input-service` | `2d32946` | 103 full tests passed before packaging-only corrections. Completed r3 review has two major and one minor open findings, archived in `docs/verification/input-service-astra-r3.json`. |

Fetch branch tips before resuming; final checkpoint notes may follow these
hashes. Interrupted reviews are not passing reviews. Real family transport
and write restrictions must remain intact. Vendor firmware/updater work is
excluded. No product branch was merged into main, no package was installed,
and no hardware validation was run. QindaVenusPro remains untouched.

Next root work:

1. Fix service acquisition race for presses during clone creation, nested
   macro-call trailing-delay order, and Qt command-argument validation.
   Add focused regressions, then obtain a new independent review.
2. Obtain Areson re-review; finish historical documentation/source-note
   cleanup below the superseding audit section in `areson-oem.md`; run full
   Qt checks. All three real specs block writes, raw restore is refused,
   and read-only access does not change the active profile.
3. Merge Holtek `e4de921`/`158dd58` into small-families before validation.
4. Resolve remaining family findings/reviews, then create a separate combined
   validation branch. No combined branch exists yet. Preserve proof gates;
   clear metadata only in explicitly synthetic service fixtures as needed.
5. Update the package source pin to the combined validated snapshot.

QindaGentoo candidate branch `qindamouse-input-service-package` at `31cd1a8`
is pushed to its qinda hub. Portage image staging with `gui input-service`
passed (5.5 MiB), and the staged demo GUI rendered successfully. The recipe
currently pins input-service `44ab715`; no host installation or service
startup occurred. This candidate is not ready for release.

Evidence remains on qinda under `/mnt/storage/qindamouse-re/evidence/`.
Service r3 is in `input-service/r3/`; interrupted Holtek r3 log is
`holtek/astra-r3.log`, with worktree in
`/mnt/storage/qindamouse-re/verification-lab/holtek-r3/`.
Areson initial findings are committed as
`docs/verification/areson-astra-initial.json`.
Logitech unfinished codec patch:
`/mnt/storage/qindamouse-re/evidence/logitech/review-r2-codec-wip.patch`.
Corsair cancellation record and review evidence:
`/mnt/storage/qindamouse-re/evidence/verification-lab/reviews/`.
Keep shared proof gate `fbf31f9`, wording `c4ace01`, Qt deletion harness
`1856dac`, scoped review helper `9c088f7`, and final lab memory/register fixes
when combining branches (adapted cherry-picks can have different hashes).

---

# Original handoff (2026-10-17)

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
