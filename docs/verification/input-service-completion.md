# Input service checkpoint — 2026-10-17

The continuation includes the r3 repairs already committed as `5813fae`
(nested macro call timing), `be8a2b5` (clone-creation acquisition check),
`05ff9bb` (Qt program argument validation) and `dc7a5f7` (host-side parity
credit). The r3 JSON is a historical review of an earlier revision, not a
list of current prerequisites. No additional model review or physical-device
confirmation is required for protocol verification or enabling configuration.

The follow-up found and repaired a remaining acquisition case: a press can
reach the original desktop before a grab and release during that grab. A
post-grab key snapshot then reports no held key, although the original
desktop still owns its press. Acquisition now checks again after clone
creation and cancels on any key activity at the grab boundary. Cancellation
finishes releases on the original event node, including a physical release
racing the ungrab itself. Motion from a successful acquisition is retained.

The recovery uses the Linux input core's documented implementation, not
assumptions about a virtual clone releasing a different device's press:

- [`input_get_disposition`, Linux v6.18](https://github.com/torvalds/linux/blob/v6.18/drivers/input/input.c)
  filters duplicate key states. Recovery primes a key while grabbed, ungrabs,
  then primes and releases it again so the final release cannot be discarded
  because a physical release cleared the kernel bitmap during ungrab.
- [`evdev_grab`, `evdev_ungrab` and `evdev_write`, Linux v6.18](https://github.com/torvalds/linux/blob/v6.18/drivers/input/evdev.c)
  provide exclusive delivery and inject events into the original input
  device. Ungrabbing alone does not resynchronize other evdev clients.

Event-node read/write access is therefore required; the installed input
uaccess rule already supplies both. These recovery writes cancel uncertain
boundary presses. Input racing cancellation can pass through as a native
tap, and does not also run the configured host action. Routine playback
continues to write only the uinput devices. No test in this continuation
opened a real input, uinput or hidraw node.

Configuration loading now reports recursive/missing macro calls and invalid
application profile indices instead of accepting them silently. Bad reloads
retain the last working configuration. Unknown action kinds and malformed
numeric parameters are caught inside Qt slots, as program argument errors
already were.

Bundled production families currently use evdev triggers. Driver-specific
`software_steps`/`parse_input` hooks are available and tested with an offline
driver, but no vendor host-mode protocol is invented or advertised by those
hooks. Host macros and application profiles also work through the evdev
path, so absence of a vendor-specific hook is not itself a parity gap.

The three gate regressions now name synthetic unresolved trigger, host-mode
and profile records. They test specific protocol refusal and retry after a
protocol fix, rather than requiring denial solely because a device carries
the `decoded` support label. Root integration owns the shared write-policy
and packaging changes; this branch does not merge unrelated worktrees.

Validation at `dccfd70`:

- 122 offline tests passed across `test_input_service`, `test_core`,
  `test_hidraw`, `test_udev`, `test_art`, `test_session`, `test_staging` and
  `test_macro_draft`. The input-service module accounts for 53 of those tests.
- 27 offscreen QML tests passed across `test_ui` (excluding the all-model demo
  sweep), `test_ui_software` and `test_qml_ui`. These include excessive/NUL
  program arguments, invalid action kinds, nonnumeric/infinite/NaN Qt
  parameters, host-only Apply, focus profiles, macros and service diagnostics.
- Two legacy Widgets modules, `test_ui_staged` and `test_ui_rgb`, could not
  import because this machine's installed PyQt6 lacks `QtTest`. No software
  installation was attempted. Their import failures are separate from the
  27 completed QML test cases.
- The full model demo sweep progressed through Asus, ATK and Corsair before
  being stopped to avoid duplicating the final combined integration UI run.
  Its partial run is not counted as completed coverage. Root integration
  owns that final combined run and the shared-policy UI fixture updates.
- `git diff --check` passed. No real services, focus connections, vendor
  programs, firmware updates or physical input/hidraw/uinput nodes were used.
