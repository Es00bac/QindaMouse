# Final integration evidence

These logs and demo screenshots validate runtime snapshot
`fad8004bded5dc5eb9d4000b89887abe599d3b21`. See the
[completion report](../../docs/verification/completion-20261017.md) for exact
commands, scope and limitations.

- `combined-offline-final.log`: 484 passing core/family/service tests.
- `legacy-and-discovery-final.log`: 49 passing discovery/legacy regressions.
- `combined-ui-final.log`: 22 passing current GUI tests, including every model.
- `portage-stage.log`: private image staging; no host installation.
- `package-payload.json`: staged runtime/source byte comparison and payload.
- `package-cli-smoke.log`: imports and parity CLI from the image.
- `package-gui-smoke.log` and `packaged-venus-lighting.png`: image-only demo.
- `legend-buttons.png` and `spatha-performance.png`: source demo renders.

Only completed final runs are counted. Earlier superseded runs are preserved
outside git at
`qinda:/mnt/storage/qindamouse-re/evidence/integration-20261017/superseded/`.
Vendor disassembly remains in the family's separate evidence directory.

The Portage log removes terminal colour escapes and trailing whitespace and
expands progress carriage returns for readable diffs. The unchanged raw log
is preserved at `integration-20261017/portage-stage.raw.log` in the evidence
directory on qinda, SHA-256
`cc70bb9f589f9509d768f6a29b653033bc70bd3d5bc773f13810b940098867c2`.
