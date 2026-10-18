"""``python3 -m qindamouse.service``: the QindaMouse input service.

It does on Linux what the vendors' Windows software does on the host: for
every connected supported mouse that has software bindings
(``software.py``), it plays host macros, types text, starts programs and
follows the focused application's profile.

- evdev mice: the event nodes that carry a bound button's code (``triggers``)
  are grabbed (EVIOCGRAB) and cloned into a uinput device with the same
  capabilities; everything is forwarded to the clone except the bound
  buttons, whose presses run their actions on one shared "QindaMouse
  virtual input" device. Nodes without a bound button stay untouched, so
  pointer motion only passes through the service when a pointer button is
  bound.
- host-mode mice (``Driver.software_steps``): the service runs
  ``software_steps(True)`` behind the write gate, reads the hidraw input
  reports through ``Driver.parse_input``, and ``software_steps(False)`` on
  exit.

Hotplug is a sysfs poll; a changed binding file is reloaded. On exit,
signals and exceptions everything is released: actions stopped, held keys
and buttons let go, grabs released, uinput devices destroyed, host mode left.
The status goes to ``input.status`` for the window's Device page.

AGENT-GUARD: only mice ``registry.match`` returns are touched (it never
returns bootloaders), and only their own event nodes (``evdev.find_inputs``).
Command actions are started without a shell (``engine.spawn``).
"""
from __future__ import annotations

import argparse
import errno
import logging
import os
import select
import signal
import sys
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__, registry
from . import software as sw
from .driver import DriverError, NotSupported, WriteBlocked
from .input import codes as c
from .input import engine as eng
from .input import evdev, focus, status, uinput
from .session import DeviceEntry, MouseSession, SessionError, _xdg
from .transport import TransportError

log = logging.getLogger("qindamouse.service")

RESCAN_S = 2.0
RELOAD_S = 1.0
FOCUS_POLL_S = 1.0
APP_HISTORY = 12


@dataclass(eq=False)
class Source:
    """One grabbed event node and its clone."""
    info: evdev.InputInfo
    node: evdev.EventNode
    clone: uinput.VirtualDevice
    frame: list = field(default_factory=list)
    scan: tuple | None = None          # an MSC_SCAN waiting for the key it describes
    dropping: bool = False             # after SYN_DROPPED, until the next SYN_REPORT
    down: set = field(default_factory=set)        # observed physical key state
    suppressed: set = field(default_factory=set)  # held across a binding transition
    pending: deque = field(default_factory=deque)  # timestamped kernel events


@dataclass(eq=False)
class Mouse:
    key: str
    spec: object
    node: object
    config: sw.SoftwareConfig = field(default_factory=sw.SoftwareConfig)
    mtime: int | None = None
    state: str = "idle"
    detail: str = ""
    mode: str = "evdev"
    sources: dict = field(default_factory=dict)      # devnode -> Source
    codes: dict = field(default_factory=dict)        # key code -> button id
    bindings: dict = field(default_factory=dict)     # button id -> action (focus applied)
    library: dict = field(default_factory=dict)      # host macro id -> steps
    app: object = None                               # the AppProfile in effect
    passthrough: dict = field(default_factory=dict)  # button -> (Source, code) pressed unbound
    unneeded: set = field(default_factory=set)       # event nodes checked: no bound code
    active: set = field(default_factory=set)         # buttons whose action is running
    session: MouseSession | None = None              # host mode / onboard profile switching
    pressed: set = field(default_factory=set)        # host mode: buttons down
    saved_profile: int | None = None                 # onboard profile before an app switched it
    note: str = ""                                   # last onboard profile switching problem
    retry_at: float = 0.0                            # transient setup/access failure only


class Service:
    def __init__(self, config_dir: Path | None = None, data_dir: Path | None = None, *,
                 status_dir: Path | None = None, sys_root: Path = Path("/sys"),
                 dev_root: Path = Path("/dev"), match=None, signature=None,
                 open_event=evdev.EventNode, create_device=uinput.VirtualDevice,
                 open_focus=None, session_factory=MouseSession, clock=time.monotonic,
                 wall=time.time, run_program=eng.spawn):
        self.config_dir = config_dir or _xdg("XDG_CONFIG_HOME", ".config")
        self.data_dir = data_dir or _xdg("XDG_DATA_HOME", ".local/share")
        self.status_dir = status_dir
        self.sys_root, self.dev_root = sys_root, dev_root
        self.match = match or registry.match
        self.signature = signature or self._signature
        self.open_event = open_event
        self.create_device = create_device
        self.open_focus = open_focus or focus.open_tracker
        self.session_factory = session_factory
        self.clock, self.wall = clock, wall
        self.run_program = run_program
        self.mice: dict[str, Mouse] = {}
        self.actions: uinput.VirtualDevice | None = None
        self.engine: eng.Engine | None = None
        self.uinput_state = "unused"
        self.tracker = None
        self.focus_detail = ""
        self.app_ids: tuple = ()
        self.recent: deque = deque(maxlen=APP_HISTORY)
        self.poller = select.poll()
        self.handlers: dict[int, object] = {}
        self.stopping = False
        self.reload_all = False
        self.started = wall()
        self._nodes_sig = None
        self._probe_due = 0.0
        self._settings_mtime = None
        self._next = {"rescan": 0.0, "reload": 0.0, "status": 0.0, "focus": 0.0}
        self._wake = None

    # -- the loop --------------------------------------------------------------------
    def run(self) -> int:
        old = {}
        read_fd, write_fd = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        self._wake = read_fd
        self._watch(read_fd, self._drain_wake)
        previous_wakeup = signal.set_wakeup_fd(write_fd)
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            old[sig] = signal.signal(sig, self._on_signal)
        try:
            self.start()
            while not self.stopping:
                self.step()
            return 0
        finally:
            try:
                self.shutdown()
            finally:
                signal.set_wakeup_fd(previous_wakeup)
                for sig, handler in old.items():
                    signal.signal(sig, handler)
                os.close(read_fd)
                os.close(write_fd)

    def _on_signal(self, signum, frame) -> None:
        if signum == signal.SIGHUP:
            self.reload_all = True
        else:
            self.stopping = True

    def _drain_wake(self) -> None:
        try:
            while os.read(self._wake, 64):
                pass
        except BlockingIOError:
            pass

    def start(self) -> None:
        try:
            self.tracker, self.focus_detail = self.open_focus()
        except Exception as exc:          # a broken focus source must not stop the service
            self.tracker, self.focus_detail = None, f"focus tracking unavailable: {exc}"
        if self.tracker is not None and self.tracker.fileno() is not None:
            self._watch(self.tracker.fileno(), self._on_focus)
        self._refresh_focus()
        self.rescan(force=True)
        self.write_status()

    def step(self, max_wait: float | None = None) -> None:
        for mouse in list(self.mice.values()):
            if any(source.pending for source in mouse.sources.values()):
                self._on_source(mouse)
        now = self.clock()
        due = [t for t in self._next.values()]
        if self.engine is not None and self.engine.next_due() is not None:
            due.append(self.engine.next_due())
        wait = max(0.0, min(due) - now)
        if max_wait is not None:
            wait = min(wait, max_wait)
        if any(source.pending for mouse in self.mice.values() for source in mouse.sources.values()):
            wait = 0
        try:
            ready = self.poller.poll(int(wait * 1000 + 0.999))
        except InterruptedError:
            ready = []
        for fd, _ in ready:
            handler = self.handlers.get(fd)
            if handler is not None:
                handler()
        now = self.clock()
        if self.engine is not None:
            self.engine.run_due(now)
            self.engine.reap()
        if now >= self._next["focus"]:
            self._next["focus"] = now + FOCUS_POLL_S
            if self.tracker is not None and self.tracker.fileno() is None:
                self._on_focus()
        if now >= self._next["rescan"]:
            self._next["rescan"] = now + RESCAN_S
            self.rescan()
        if now >= self._next["reload"] or self.reload_all:
            self._next["reload"] = now + RELOAD_S
            self.check_reload()
        if now >= self._next["status"]:
            self.write_status()

    def _watch(self, fd: int, handler) -> None:
        self.handlers[fd] = handler
        self.poller.register(fd, select.POLLIN | select.POLLERR | select.POLLHUP)

    def _unwatch(self, fd: int) -> None:
        if self.handlers.pop(fd, None) is not None:
            try:
                self.poller.unregister(fd)
            except (KeyError, ValueError):
                pass

    # -- mice ----------------------------------------------------------------------------
    @staticmethod
    def _signature():
        return registry.connection_signature()

    def rescan(self, force: bool = False) -> None:
        try:
            signature = self.signature()
        except OSError as exc:
            log.warning("device topology scan failed: %s",exc)
            return
        if signature != self._nodes_sig or force or self.clock()>=self._probe_due:
            try:
                found = self.match()
            except Exception as exc:       # sysfs or a receiver probe failed
                log.warning("device scan failed: %s", exc)
                found = None
            if found is not None:
                self._nodes_sig = signature
                self._probe_due = self.clock()+registry.PROBE_TTL_S
                wanted = {f"{s.id}:{os.fsdecode(n.path)}": (s, n) for s, n in found}
                for key in [k for k,m in self.mice.items() if k not in wanted or
                            m.node.connection_key != wanted[k][1].connection_key]:
                    self.detach(key, unplugged=True)
                for key, (spec, node) in wanted.items():
                    if key not in self.mice:
                        self.mice[key] = Mouse(key, spec, node)
                        log.info("found %s at %s", spec.name, os.fsdecode(node.path))
                        self.load(self.mice[key])
        for mouse in self.mice.values():           # event nodes appear after hidraw nodes
            if mouse.retry_at and self.clock()>=mouse.retry_at:
                self.load(mouse)
            if mouse.mode == "evdev" and mouse.codes:
                self._sync_sources(mouse)

    def check_reload(self) -> None:
        settings = self._mtime(self.config_dir / "settings.json")
        gate_changed = settings != self._settings_mtime
        self._settings_mtime = settings
        everything, self.reload_all = self.reload_all, False
        for mouse in list(self.mice.values()):
            mtime = self._mtime(sw.path(self.config_dir, mouse.spec.id))
            if gate_changed and mouse.session is not None:
                mouse.session.refresh_gate()
            if everything or mtime != mouse.mtime or gate_changed:
                self.load(mouse)
            elif mouse.note:
                self._apply_focus(mouse)

    @staticmethod
    def _mtime(path: Path) -> int | None:
        try:
            return path.stat().st_mtime_ns
        except OSError:
            return None

    def load(self, mouse: Mouse) -> None:
        """(Re)read the mouse's software bindings and set up what they need."""
        mouse.mtime = self._mtime(sw.path(self.config_dir, mouse.spec.id))
        try:
            config, warnings = sw.load(self.config_dir, mouse.spec.id)
        except (ValueError, TypeError, OverflowError, RecursionError) as exc:
            config, warnings = sw.SoftwareConfig(), [f"unreadable software configuration: {exc}"]
        for text in warnings:
            log.warning("%s: %s", mouse.spec.name, text)
        if warnings:
            mouse.note = "invalid software configuration: " + "; ".join(warnings)
            if mouse.state == "idle":
                mouse.state, mouse.detail = "error", mouse.note
            return                      # retain this mouse's last known-good config
        self._quiesce(mouse)
        mouse.retry_at=0.0
        mouse.config = config
        mouse.note = ""
        mouse.unneeded.clear()
        mouse.library = {mid: eng.macro_steps(m.events) for mid, m in config.macros.items()}
        if not config.bound():
            if any(app.profile is not None for app in config.apps):
                self._close_sources(mouse)
                if mouse.mode == "host":
                    self._stop_host(mouse)
                mouse.mode = "evdev"
                mouse.codes = {}
                mouse.state, mouse.detail = "active", "following application onboard profiles"
                self._apply_focus(mouse, force=True)
                return                 # profile-only rules need neither uinput nor grabs
            self._teardown(mouse)
            mouse.state, mouse.detail, mouse.codes = "idle", "no software bindings", {}
            return
        if not self._ensure_actions():
            self._teardown(mouse)
            mouse.state = "denied" if self.uinput_state in ("denied", "missing") else "error"
            mouse.detail = {"denied": f"no permission to create virtual input devices "
                                      f"({uinput.PATH})",
                            "missing": f"{uinput.PATH} does not exist (uinput module)"}.get(
                self.uinput_state, self.uinput_state)
            mouse.retry_at=self.clock()+registry.PROBE_TTL_S
            return
        if sw.host_mode(mouse.spec):
            mouse.mode = "host"
            self._close_sources(mouse)
            if mouse.session is None or mouse.state != "active":
                self._start_host(mouse)
        else:
            mouse.mode = "evdev"
            mouse.codes = {code: button for button, found in config.triggers.items()
                           if button in config.bound() for code in found}
            if not mouse.codes:
                self._teardown(mouse)
                mouse.state = "error"
                mouse.detail = "no bound button sends a code QindaMouse can recognise"
                return
            self._sync_sources(mouse)
        self._apply_focus(mouse, force=True)

    def _ensure_actions(self) -> bool:
        if self.actions is not None:
            return True
        try:
            self.actions = self.create_device("QindaMouse virtual input",
                                              uinput.actions_capabilities(),
                                              phys=f"{uinput.PHYS_PREFIX}:actions")
        except OSError as exc:
            denied = exc.errno in (errno.EACCES, errno.EPERM)
            self.uinput_state = "denied" if denied else (
                "missing" if exc.errno == errno.ENOENT else f"error: {exc.strerror or exc}")
            log.error("cannot create the virtual input device: %s", exc)
            return False
        self.uinput_state = "ok"
        self.engine = eng.Engine(self.actions, self.clock, self.run_program, log.info)
        return True

    def _sync_sources(self, mouse: Mouse) -> None:
        """Grab the event nodes that carry a bound button's code; let go of the rest."""
        wanted = set(mouse.codes)
        infos = {i.devnode: i for i in evdev.find_inputs(mouse.node.path, self.sys_root,
                                                          self.dev_root)
                 if (not i.key_bits or i.key_bits & wanted) and i.devnode not in mouse.unneeded}
        for devnode in [d for d in mouse.sources if d not in infos]:
            self._close_source(mouse, mouse.sources.pop(devnode))
        problems = []
        for devnode, info in infos.items():
            if devnode in mouse.sources:
                continue
            problem = self._open_source(mouse, info, wanted)
            if problem:
                problems.append(problem)
        if mouse.sources:
            mouse.state = "active"
            mouse.detail = f"{len(set(mouse.codes.values()))} buttons run by QindaMouse"
        elif problems:
            mouse.state = "denied" if any("ermission" in p for p in problems) else "waiting"
            mouse.detail = problems[0]
        else:
            mouse.state, mouse.detail = "waiting", "its event nodes have not appeared yet"

    def _open_source(self, mouse: Mouse, info: evdev.InputInfo, wanted: set) -> str:
        try:
            node = self.open_event(info.devnode)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EPERM):
                return f"no permission to read/write {info.devnode} (install the udev rule)"
            return f"cannot open {info.devnode}: {exc.strerror or exc}"
        try:
            caps = node.capabilities()
            if not caps.keys() & wanted:
                node.close()
                mouse.unneeded.add(info.devnode)
                return ""
            held = node.keys_down() & caps.keys()
            if held:
                node.close()               # grabbing now would strand those presses
                return f"waiting for {info.devnode}'s buttons to be released"
            bus, vendor, product, version = node.device_id()
            clone = self.create_device(node.name() or info.name or "mouse", caps,
                                       bustype=bus, vendor=vendor, product=product,
                                       version=version,
                                       phys=f"{uinput.PHYS_PREFIX}:{info.phys or info.devnode}")
        except OSError as exc:
            node.close()
            return f"cannot clone {info.devnode}: {exc.strerror or exc}"
        try:
            # Clone creation may take long enough for native input. Check
            # again before grabbing, while releases still reach the desktop.
            node.read_timed()
            if node.keys_down() & caps.keys():
                node.close()
                clone.close()
                return f"waiting for {info.devnode}'s buttons to be released"
            node.grab()
        except OSError as exc:
            clone.close()
            node.close()
            return str(exc)
        # Any key activity at the grab boundary belongs to an uncertain
        # original/clone owner. Abort this acquisition. A key released during
        # the grab may already be up in the kernel while the desktop still
        # holds its pre-grab press: finish that release on the original node.
        try:
            boundary = node.read_timed()
            held = node.keys_down() & caps.keys()
            changed = {event[3] for event in boundary if event[2] == c.EV_KEY}
            if any(event[2:4] == (c.EV_SYN, c.SYN_DROPPED) for event in boundary):
                changed = caps.keys()     # lost history: reconcile every possible owner
            if changed or held:
                node.handoff_releases(changed | held)
                node.close()          # releases the grab; the desktop sees the release
                clone.close()
                return f"waiting for {info.devnode}'s buttons to be released"
        except OSError as exc:
            node.close()
            clone.close()
            return f"cannot clone {info.devnode}: {exc.strerror or exc}"
        source = Source(info, node, clone)
        source.pending.extend(boundary)   # retain motion and partial frames after the grab
        mouse.sources[info.devnode] = source
        self._watch(node.fileno(), lambda: self._on_source(mouse, source))
        log.info("%s: grabbed %s (%s)", mouse.spec.name, info.devnode, info.name)
        return ""

    def _close_source(self, mouse: Mouse, source: Source) -> None:
        self._quiesce(mouse)            # any source may have started a held host action
        for button, (src, code) in list(mouse.passthrough.items()):
            if src is source:
                del mouse.passthrough[button]
        self._unwatch(source.node.fileno())
        try:
            source.node.ungrab()
        finally:
            try:
                source.clone.close()       # releases what it held, then UI_DEV_DESTROY
            finally:
                source.node.close()

    def _close_sources(self, mouse: Mouse) -> None:
        for devnode in list(mouse.sources):
            try:
                self._close_source(mouse, mouse.sources.pop(devnode))
            except OSError as exc:
                log.warning("%s: closing %s: %s", mouse.spec.name, devnode, exc)

    def _quiesce(self, mouse: Mouse) -> None:
        """Stop what the mouse's buttons are doing (before its bindings change)."""
        if self.engine is not None:
            self.engine.stop((mouse.key,))
        for source in mouse.sources.values():
            try:
                self._flush(source)
                source.clone.emit([(c.EV_KEY, code, 0) for code in sorted(source.clone.held)])
            except OSError:
                pass
            source.suppressed.update(source.down)
        mouse.passthrough.clear()
        mouse.active.clear()

    def _teardown(self, mouse: Mouse) -> None:
        self._close_sources(mouse)
        if mouse.saved_profile is not None:
            if self._switch_profile(mouse, mouse.saved_profile):
                mouse.saved_profile = None
        if mouse.saved_profile is None:
            self._stop_host(mouse)

    def detach(self, key: str, unplugged: bool = False) -> None:
        mouse = self.mice.pop(key, None)
        if mouse is None:
            return
        log.info("%s: %s", mouse.spec.name, "unplugged" if unplugged else "released")
        try:
            self._quiesce(mouse)
        finally:
            self._close_sources(mouse)
            if not unplugged and mouse.saved_profile is not None:
                self._switch_profile(mouse, mouse.saved_profile)
            self._stop_host(mouse, unplugged)

    # -- events --------------------------------------------------------------------------
    def _read_source(self, mouse: Mouse, source: Source) -> None:
        try:
            source.pending.extend(source.node.read_timed())
        except OSError as exc:
            log.info("%s: %s", mouse.spec.name, exc)
            mouse.sources.pop(source.info.devnode, None)
            self._close_source(mouse, source)
            self._next["rescan"] = 0.0

    def _on_source(self, mouse: Mouse, source: Source | None = None) -> None:
        # Merge timestamped streams, including unread siblings, before emitting
        # any mapped action. Refill each head before choosing the next event.
        for src in list(mouse.sources.values()):
            if not src.pending:
                self._read_source(mouse, src)
        for _ in range(4096):
            ready = [src for src in mouse.sources.values() if src.pending]
            if not ready:
                return
            src = min(ready, key=lambda item: (item.pending[0][:2], item.info.devnode))
            event = src.pending.popleft()
            self._process_events(mouse, src, [event[2:]])
            if not src.pending:
                self._read_source(mouse, src)

    def _process_events(self, mouse: Mouse, source: Source, events) -> None:
        for ev_type, code, value in events:
            if source.dropping:            # events were lost: resync at the next frame
                if ev_type == c.EV_SYN and code == c.SYN_REPORT:
                    source.dropping = False
                    self._resync(mouse, source)
                continue
            if ev_type == c.EV_SYN:
                if code == c.SYN_DROPPED:
                    source.dropping, source.frame, source.scan = True, [], None
                elif code == c.SYN_REPORT:
                    self._flush(source)
                else:
                    source.frame.append((ev_type, code, value))
                continue
            if ev_type == c.EV_MSC and code == c.MSC_SCAN:
                if source.scan:
                    source.frame.append(source.scan)
                source.scan = (ev_type, code, value)
                continue
            button = mouse.codes.get(code) if ev_type == c.EV_KEY else None
            was_down = self._button_down(mouse, button) if button is not None else False
            code_was_down = code in source.down
            if ev_type == c.EV_KEY and value != 2:
                (source.down.add if value else source.down.discard)(code)
            if ev_type == c.EV_KEY and code in source.suppressed:
                if not value:
                    source.suppressed.discard(code)
                source.scan = None
                continue
            if ev_type == c.EV_KEY and code in mouse.codes:
                source.scan = None         # the scan code belongs to the bound button
                is_down = self._button_down(mouse, button)
                if value != 2 and was_down != is_down:
                    for pending in mouse.sources.values():
                        self._flush(pending)
                    self._button(mouse, button, is_down, source, code)
                continue
            if ev_type == c.EV_KEY and value != 2 and bool(value) == code_was_down:
                source.scan = None         # snapshot/queued duplicate physical transition
                continue
            if source.scan:
                source.frame.append(source.scan)
                source.scan = None
            if ev_type == c.EV_KEY and value == 2 and source.clone.caps.repeat:
                continue                   # the clone repeats held keys itself
            source.frame.append((ev_type, code, value))

    def _flush(self, source: Source) -> None:
        if source.scan:
            source.frame.append(source.scan)
            source.scan = None
        frame, source.frame = source.frame, []
        if frame:
            source.clone.emit(frame)

    def _resync(self, mouse: Mouse, source: Source) -> None:
        """After SYN_DROPPED: make the clone and the bound buttons match the keys
        the device really holds now."""
        try:
            down = source.node.keys_down()
        except OSError:
            return
        source.down = down & source.clone.caps.keys()
        source.suppressed.intersection_update(source.down)
        for button in set(mouse.active) | set(mouse.passthrough):
            if not self._button_down(mouse, button):
                self._button(mouse, button, False, source, None)
        # Recover native presses. Lost mapped presses never replay a host action.
        for code in sorted(source.down - source.suppressed):
            button = mouse.codes.get(code)
            if button is not None and button not in mouse.bindings and \
                    button not in mouse.passthrough:
                self._button(mouse, button, True, source, code)
        self._flush(source)
        wanted = source.down - set(mouse.codes) - source.suppressed
        wanted |= {code for src, code in mouse.passthrough.values() if src is source}
        releases = [(c.EV_KEY, code, 0) for code in sorted(source.clone.held - wanted)]
        presses = [(c.EV_KEY, code, 1) for code in sorted(wanted - source.clone.held)]
        source.clone.emit(releases + presses)

    @staticmethod
    def _button_down(mouse: Mouse, button: str) -> bool:
        return any(mouse.codes.get(code) == button for source in mouse.sources.values()
                   for code in source.down - source.suppressed)

    def _button(self, mouse: Mouse, button: str, down: bool, source: Source | None,
                code: int | None) -> None:
        key = (mouse.key, button)
        if down:
            action = mouse.bindings.get(button)
            if action is None and source is not None and code is not None:
                source.frame.append((c.EV_KEY, code, 1))      # unbound here: as it was
                mouse.passthrough[button] = (source, code)
            elif action is not None and self.engine is not None:
                mouse.active.add(button)
                self.engine.press(key, action, mouse.library)
            return
        through = mouse.passthrough.pop(button, None)
        if through is not None:
            src, held = through
            if src is source:
                src.frame.append((c.EV_KEY, held, 0))
            else:
                src.clone.emit([(c.EV_KEY, held, 0)])
        elif button in mouse.active:
            mouse.active.discard(button)
            if self.engine is not None:
                self.engine.release(key)

    # -- host mode (Driver.software_steps / parse_input) -----------------------------
    def _start_host(self, mouse: Mouse) -> None:
        self._stop_host(mouse)
        session = self.session_factory(self.config_dir, self.data_dir)
        try:
            session.connect(DeviceEntry(mouse.spec, mouse.node))
        except Exception as exc:          # permission, transport, read failure
            mouse.state, mouse.detail = "error", f"cannot open the mouse: {exc}"
            mouse.retry_at=self.clock()+registry.PROBE_TTL_S
            return
        try:
            session.run_software_steps(True)
        except WriteBlocked as exc:
            session.disconnect()
            mouse.state = "blocked"
            mouse.detail = str(exc)
            return
        except (DriverError, SessionError, TransportError, OSError) as exc:
            session.disconnect()
            mouse.state, mouse.detail = "error", f"cannot enter host mode: {exc}"
            return
        mouse.session, mouse.pressed = session, set()
        self._watch(session.driver.transport.fileno(), lambda: self._on_report(mouse))
        mouse.state = "active"
        mouse.detail = "host mode: the mouse reports its buttons to QindaMouse"
        log.info("%s: host mode on", mouse.spec.name)

    def _stop_host(self, mouse: Mouse, unplugged: bool = False) -> None:
        session, mouse.session = mouse.session, None
        if session is None or session.driver is None:
            return
        try:
            self._unwatch(session.driver.transport.fileno())
        except (TransportError, AttributeError):
            pass
        try:
            if mouse.mode == "host" and not unplugged:
                session.run_software_steps(False)
                log.info("%s: host mode off", mouse.spec.name)
        except Exception as exc:          # the mouse may be gone already
            log.warning("%s: leaving host mode: %s", mouse.spec.name, exc)
        finally:
            session.disconnect()
            mouse.pressed = set()

    def _on_report(self, mouse: Mouse) -> None:
        session = mouse.session
        if session is None:
            return
        while True:
            try:
                report = session.driver.transport.read(64, 0)
            except (TransportError, OSError) as exc:
                log.info("%s: %s", mouse.spec.name, exc)
                self._quiesce(mouse)
                self._stop_host(mouse, unplugged=True)
                mouse.state, mouse.detail = "error", str(exc)
                self._next["rescan"] = 0.0
                return
            if not report:
                return
            state = session.driver.parse_input(bytes(report))
            if not state:
                continue
            for button, pressed in state.items():
                if pressed and button not in mouse.pressed:
                    mouse.pressed.add(button)
                    self._host_button(mouse, button, True)
                elif not pressed and button in mouse.pressed:
                    mouse.pressed.discard(button)
                    self._host_button(mouse, button, False)

    def _host_button(self, mouse: Mouse, button: str, down: bool) -> None:
        """In host mode a reported button without a software binding does what its
        firmware binding would, when that is something the computer can do."""
        if button not in mouse.bindings and down and mouse.session is not None:
            fallback = mouse.session.device_config.profile().buttons.get(button)
            if fallback and fallback.get("kind") != "disabled" and \
                    sw.check_action(fallback) is None and self.engine is not None:
                mouse.active.add(button)
                self.engine.press((mouse.key, button), fallback, mouse.library)
                return
        self._button(mouse, button, down, None, None)

    # -- focus and per-application profiles ------------------------------------------
    def _on_focus(self) -> None:
        try:
            changed = self.tracker.dispatch()
        except OSError as exc:
            log.warning("focus tracking stopped: %s", exc)
            self._close_tracker(f"focus tracking unavailable: {exc}")
            changed = True
        if changed:
            self._refresh_focus()

    def _close_tracker(self, why: str) -> None:
        if self.tracker is not None:
            fd = self.tracker.fileno()
            if fd is not None:
                self._unwatch(fd)
            self.tracker.close()
        self.tracker, self.focus_detail = None, why

    def _refresh_focus(self) -> None:
        ids: tuple = ()
        if self.tracker is not None:
            try:
                ids = tuple(self.tracker.focused())
            except OSError as exc:
                self._close_tracker(f"focus tracking unavailable: {exc}")
        if ids == self.app_ids:
            return
        self.app_ids = ids
        if ids and not any("qindamouse" in i.casefold() for i in ids):
            label = ids[-1]
            if label in self.recent:
                self.recent.remove(label)
            self.recent.appendleft(label)
        for mouse in self.mice.values():
            self._apply_focus(mouse)

    def _apply_focus(self, mouse: Mouse, force: bool = False) -> None:
        app = sw.app_for(mouse.config, self.app_ids) if mouse.config.apps else None
        changed = app is not mouse.app
        if not force and not changed and not mouse.note:
            return
        bindings = sw.bindings_for(mouse.config, app)
        if changed or bindings != mouse.bindings:
            self._quiesce(mouse)
        mouse.app = app
        mouse.bindings = bindings
        target = app.profile if app is not None and app.profile is not None else None
        if target is not None:
            self._switch_profile(mouse, target, remember=True)
        elif mouse.saved_profile is not None:
            if self._switch_profile(mouse, mouse.saved_profile):
                mouse.saved_profile = None

    def _switch_profile(self, mouse: Mouse, index: int, remember: bool = False) -> bool:
        """Select an onboard profile through the driver, behind the gate."""
        session = mouse.session
        if session is None:
            session = self.session_factory(self.config_dir, self.data_dir)
            try:
                session.connect(DeviceEntry(mouse.spec, mouse.node))
            except Exception as exc:
                mouse.note = f"cannot switch onboard profiles: {exc}"
                return False
            mouse.session = session
        session.refresh_gate()
        try:
            live = session.driver.status().get("active_profile")
            if live is None:
                live = session.driver.read().active_profile
            if type(live) is not int or not 0 <= live < len(session.device_config.profiles):
                raise DriverError("the mouse reports an invalid active profile")
            session.device_config.active_profile = live
            session.staged = session.device_config.copy()
            current = live
            if current == index:
                mouse.note = ""
                return True
            if not 0 <= index < len(session.device_config.profiles):
                mouse.note = "cannot switch onboard profiles: no such profile"
                return False
            if remember and mouse.saved_profile is None:
                mouse.saved_profile = current
            session.select_profile(index)
            session.commit(save_software=False)
            mouse.note = ""
            log.info("%s: onboard profile %d", mouse.spec.name, index + 1)
            return True
        except WriteBlocked as exc:
            session.discard()
            mouse.note = str(exc)
        except (NotSupported, SessionError, DriverError, TransportError, OSError) as exc:
            session.discard()
            mouse.note = f"cannot switch onboard profiles: {exc}"
        return False

    # -- status and shutdown ---------------------------------------------------------
    def status(self) -> dict:
        devices = []
        for mouse in self.mice.values():
            devices.append({
                "id": mouse.spec.id, "name": mouse.spec.name,
                "node": os.fsdecode(mouse.node.path), "state": mouse.state,
                "detail": mouse.detail, "mode": mouse.mode, "note": mouse.note,
                "app": mouse.app.app if mouse.app is not None else "",
                "nodes": sorted(mouse.sources)})
        return {"pid": os.getpid(), "version": __version__, "state": "running",
                "started": self.started, "updated": self.wall(), "uinput": self.uinput_state,
                "focus": {"source": getattr(self.tracker, "source", ""),
                          "label": getattr(self.tracker, "label", ""),
                          "available": self.tracker is not None, "detail": self.focus_detail,
                          "app": list(self.app_ids), "recent": list(self.recent)},
                "devices": devices}

    def write_status(self) -> None:
        self._next["status"] = self.clock() + status.HEARTBEAT_S
        try:
            status.write(self.status(), self.status_dir)
        except OSError as exc:
            log.warning("cannot write the status file: %s", exc)

    def shutdown(self) -> None:
        """Release everything; every step runs even if an earlier one fails."""
        try:
            if self.engine is not None:
                self.engine.stop()
        finally:
            for key in list(self.mice):
                try:
                    self.detach(key)
                except Exception as exc:
                    log.warning("releasing %s: %s", key, exc)
            try:
                if self.actions is not None:
                    self.actions.close()
            finally:
                self.actions = self.engine = None
                if self.tracker is not None:
                    self._close_tracker("")
                data = self.status()
                data["state"] = "stopped"
                try:
                    status.write(data, self.status_dir)
                except OSError:
                    pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="qindamouse.service",
                                     description="QindaMouse input service")
    parser.add_argument("--status", action="store_true",
                        help="print the running service's status and exit")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)
    if args.status:
        data = status.read()
        if not status.alive(data):
            print("The QindaMouse input service is not running.")
            return 1
        focus_info = data.get("focus", {})
        print(f"running (pid {data['pid']}); virtual input: {data.get('uinput')}; "
              f"focus: {focus_info.get('label') or focus_info.get('detail')}")
        for d in data.get("devices", ()):
            print(f"  {d['name']}: {d['state']} - {d['detail']}"
                  + (f" ({d['note']})" if d.get("note") else ""))
        return 0
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(levelname)s %(message)s", stream=sys.stderr)
    return Service().run()


if __name__ == "__main__":
    raise SystemExit(main())
