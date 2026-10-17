# Native host reference lab: final checks

On 2026-10-17, all 15 cases at snapshot `d5590c9` were regenerated with the
final physical-register initialization and compared against complete saved
JSON artifacts. Every artifact matched exactly, including instructions,
dispatches, helper calls, captures, input state and provenance. No vendor
instruction was patched or executed as a native process; no device was opened.

| Family | Cases | Captured report buffers | Encoded records |
|---|---:|---:|---:|
| Holtek |2 |3 |0 |
| Redragon |2 |2 |0 |
| Razer |4 |4 |0 |
| Logitech |4 |0 |4 |
| Corsair |3 |0 |3 |

These are sender-buffer or record traces. They do not establish complete
transactions, response/timing behavior, collection selection, receiver paths
or another model. Family tests must independently compare driver bytes to
these artifacts; provenance checks alone do not establish agreement.

The same final engine passed 5 real-instruction memory-boundary negatives:
undeclared vendor load, undeclared vendor store, hook read, helper read and
helper store were rejected without producing a trace. Both register-alias
regressions passed: a high-byte-only input survives a native full-register
read, and a native low-byte write preserves an initialized high byte.

The stdlib suite `tests.test_reference_trace tests.test_astra_review` also
passes (12 tests). The independent Astra review of the engine and all 15
cases found no findings; that review was static and did not rerun execution.

Full replay summaries are retained on qinda outside disposable scratch:
`/mnt/storage/qindamouse-re/evidence/verification-lab/final-replay-check.txt`
and `final-boundary-check.txt` beside it. Recipes, binary hashes and exact
captured bytes are committed under `lab/cases/` and `tests/fixtures/`.
