# Computer bindings and application profiles

The Buttons page can bind a physical button either on the mouse or on the
computer. Computer bindings support keys, mouse and media buttons, text using
a US keyboard layout, direct program arguments, and host macros. The Macros
page keeps the host library separately from the mouse's onboard slots. Host
macros can call another host macro; recursive calls are refused.

Application profiles match a Wayland application id or X11 window class,
case-insensitively, with `*` and `?` wildcards. Bindings inherit the
all-applications choices. A profile can also select an onboard mouse profile
without any host bindings. That operation is a hardware write and follows the
same protocol checks as Apply. When focus leaves the app,
the service restores the original onboard profile; a failed restore stays
pending and is retried. Without a working focus source, only all-applications
bindings apply.

Host bindings run on the base button layer. Trigger allocation reserves keys
emitted by every onboard layer, profile, and macro. If an application-only
binding needs to replace an onboard action such as DPI switching, first give
that button an all-applications computer binding. This defines its behavior
outside that app. A macro or button edit that makes a trigger ambiguous must
be resolved before Apply. Hardware changes needed to create a trigger appear
in the normal Apply plan; saving an already reachable host binding does not
write to the mouse.

## Portage package

The candidate recipe lives in `packaging/gentoo/app-misc/qindamouse/`.
`USE=gui` installs the QindaTK window; `USE=input-service` installs the
per-user service, its launcher, uinput module configuration and input access
rules. All files are owned by Portage. Installing the package does not start
the service or change a mouse.

After installing that optional service component through the qindaqt overlay,
reconnect the mouse and reboot. Enable it in your graphical session:

```sh
systemctl --user enable --now qindamouse-service.service
qindamouse-service --status
```

The desktop session must export `DISPLAY`/`XAUTHORITY` for X11 or the Wayland
environment used by the focus source to the user service manager. The unit
starts and stops with `graphical-session.target`. It runs as the signed-in
user, never as root. The Device page reports input, focus and profile errors.

The optional access rule grants the active desktop user access to uinput and
the event nodes under the supported USB ids. Receiver sibling keyboard/media
interfaces share that USB parent; they are needed when a mouse emits trigger
keys there. The service grabs only matching mouse event nodes whose key
capabilities contain a configured trigger, and clones the other events.

Event nodes need read/write access. Normal playback writes only virtual
devices. If a press overlaps acquisition, the service cancels acquisition and
finishes uncertain key releases on the original event node before retrying.
This prevents a release hidden by the grab from stranding a desktop key.
A boundary click can pass through natively when cancellation races input;
it does not also execute its computer binding. The service waits while a
button remains held during clone creation.

Before a binding/focus transition, reload, unplug or shutdown, the service
releases held output. Physically held keys crossing a binding transition stay
suppressed until release. Overflow recovery reconciles native key state but
never replays a newly discovered mapped press. Playback yields to the event
loop and has depth, iteration and per-activation event limits. Programs are
started directly with an argument list and no shell. Bad configuration reloads
leave the last working configuration active and report the error.

## Offline validation

`tests/test_input_service.py` uses pipes, temporary files, fake ioctl responses
and explicit fake sessions. It never opens a real input or hidraw device.
UI workflows are covered by `tests/test_ui_software.py` with demo/fake sessions.
Desktop focus and hotplug implementations are exercised through offline
stand-ins. These tests activate no real devices or desktop services. Protocol
verification and feature availability do not require physical-device tests
or another model review. See `verification/input-service-completion.md` for
the current checkpoint; the older review JSON files are historical evidence.
