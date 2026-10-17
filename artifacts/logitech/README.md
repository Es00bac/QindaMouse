# Connected native function blocks

Read-only static disassembly generated on qinda with its installed `objdump`,
using the preserved Logitech host binaries; no vendor code was executed.
Each listing begins with the source binary's SHA256.

- `dpi-decoder-connected-blocks.txt`: `objdump -d -M intel
  --start-address=0x18006c3d0 --stop-address=0x18006c530` on
  `/mnt/storage/qindamouse-re/logitech/omm/logi_nethidppio.dll`. Includes the
  loop at 0x18006c4b0–0x18006c4e1 omitted from the legacy `.complete` export.
- `surface-event-connected-blocks.txt`: `objdump -d -M intel
  --start-address=0x141dfb2f0 --stop-address=0x141dfb4c0` on
  `/mnt/storage/qindamouse-re/logitech/ghub/agent.exe`. Includes the event
  decoder through its return at 0x141dfb4bf.

These are connected-block exports with explicit address ranges, rather than
claims that an unwind-record boundary identifies an entire logical function.
The original vendor tree was left unchanged.

The full vendor listings live outside git on qinda under
`/mnt/storage/qindamouse-re/evidence/logitech/completion-static/`.
Their exact bytes were SHA256-checked before relocation.
