# lab: second-model review
Reviewer: gpt-6-astra (Codex, read-only), 2026-10-17.
No current critical or major correctness/provenance defects identified. Review was static and read-only; reported replay and regression passes were not independently rerun.
## Findings
- **none** : No findings.
## Confirmed
- Register alias fix confirmed in VendorTrace.java:209–241 against installed Ghidra 12.1.4 sources: physical base storage is zeroed before inputs, overlapping inputs use descending width then lexical name order, and subsequent uninitialized reads throw.
- Both register regressions use genuine instructions: Logitech MOV RSI,RCX at 0x18006d299 exercises CH→RCX; Holtek MOV CL,[ESI+0x58] at 0x41016f exercises preservation of CH. Their assertions target the reported failures without patching instructions.
- Earlier memory fixes remain intact: Ghidra vendor stores and helper writes reach BoundedBank.setChunk; incomplete RAM reads, undeclared stores, address overflow and executable-image overlays are rejected.
- All five permitted binary SHA256 values and all 15 case hashes match. Independent JSON inspection confirms consistent ABI, observation contracts, declared hooks, helper metadata and dispatch counts across nine captured report buffers and seven records.
- Saved bytes and capture addresses agree with static host-instruction inspection under the declared initial state. Corsair’s three cases and Logitech’s four remain record-only; Naga Pro’s four, Holtek’s two and Redragon’s two capture complete report buffers. Documentation preserves the distinction between provenance validation, driver agreement and transport coverage.

Reviewed trace-engine snapshot: `d5590c9`. Later changes only select review inputs more precisely and clarify the README. Actual final-engine replay and boundary checks are recorded in `lab-run-checks.md`; the reviewer did not rerun them.
