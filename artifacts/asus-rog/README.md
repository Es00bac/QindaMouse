# ASUS transport source evidence

`get-hid-handle.asm.txt` is read-only objdump output from the preserved Armoury
II native `Protocol/Interrupt/InterruptTransfer.dll` on qinda, addresses
0x10001260 through 0x100014d4 (normal and error-return blocks). The first line
records the source binary SHA256. No vendor code was executed.

- 0x100013cc-0x100013de compares HidP usage and usage page.
- 0x10001412-0x10001471 obtains output button caps, otherwise output value caps.
- 0x1000147b-0x1000147f copies the first output cap's report ID to the caller.

The companion vendor exports remain read-only at
`/mnt/storage/qindamouse-re/evidence/asus-rog/` on qinda. For Spatha, raw IL
of `SPATHALib.Functions.GetFeature` (RVA 0x20208) is authoritative for call
order: initialize ID, call HidD_GetFeature, delay, close, return the unchanged
API buffer. Folded pseudo code may move expressions across calls and must not
be used to infer their ordering.

The full vendor listings live outside git on qinda under
`/mnt/storage/qindamouse-re/evidence/asus-rog/completion-static/`.
Their exact bytes were SHA256-checked before relocation.
