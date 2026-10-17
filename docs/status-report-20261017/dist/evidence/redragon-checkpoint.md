# Redragon checkpoint — 2026-10-17

Work paused at the user’s quota-conservation request. Source changes through `4a5f4d4` are pushed; no further fixes, reviews or broad tests were started after that request.

Independent Astra r3 completed immediately before cancellation. Its canonical JSON and Markdown are preserved beside this file. Two critical findings remain: Combo permits modifier HID usages in its ordinary-key byte, and Fire keyboard targets do not yet enforce the evidenced 104-usage conversion domain. Three minor documentation/provenance findings and one unsupported-macro decoder note also remain. The full hardware read/write/backup/restore/reset proof restrictions remain in place.

Last validation: 89 combined fast tests passed before the final inactive-effect guard; the 40 family tests passed after that guard. The earlier full offscreen UI suite passed 11 tests. No real device access occurred. Native fixtures prove isolated builder outputs under their declared initial state; the nonzero stack-tail case demonstrates that the final macro-report byte is unspecified by the observed clear operation.

Resume with the preserved r3 findings, focused regressions, and another independent review after fixes. Do not remove hardware restrictions on the strength of isolated builder fixtures.
