"""What a software-bound button does: actions, host macros, timing.

``Engine`` is pure logic over an output device (anything with ``emit(events)``,
normally ``uinput.VirtualDevice``) and a clock, so tests drive it with a fake
clock and a list. The service calls ``press``/``release`` when a bound button
goes down or up and ``run_due`` whenever the next scheduled step is due.

Timing follows ``model.MacroEvent``: an event, then its ``delay_ms`` before the
next one; a ``delay`` event is only the pause. Host macros may call other
host macros (``macro`` events, code = macro id).

AGENT-GUARD: the caps below are what keeps a host macro from flooding the
desktop or recursing forever; ``software.check_library`` rejects cycles when
editing, and these hold even for a hand-edited file.
"""
from __future__ import annotations

import heapq
import itertools
import os
import subprocess
import time
from dataclasses import dataclass, field

from . import codes as c

MAX_DEPTH = 8                  # nested host-macro calls
MAX_REPEATS = 100_000          # iterations of one activation (hold, toggle, count)
MAX_EVENTS = 1_000_000         # events of one activation
MIN_LOOP_MS = 10               # shortest iteration of a repeating macro
STEP_BUDGET = 1_000            # events per run before yielding to other work
RUN_BUDGET = 8                 # players per event-loop turn
YIELD_S = 0.001                # exhausted players resume on a later poll
TEXT_HOLD_MS = 3               # typing: key held, then the gap to the next key
TEXT_GAP_MS = 3
DOUBLE_CLICK_MS = 40


@dataclass(frozen=True)
class Step:
    """One macro step; mirrors model.MacroEvent (kind key/mouse/consumer/delay/macro)."""
    kind: str
    code: int = 0
    down: bool = True
    delay_ms: int = 0


def macro_steps(events) -> list[Step]:
    """``model.MacroEvent`` objects (or dicts with the same fields) -> steps."""
    out = []
    for e in events:
        fields = e if isinstance(e, dict) else vars(e)
        out.append(Step(str(fields.get("kind")), int(fields.get("code") or 0),
                        bool(fields.get("down", True)),
                        max(0, int(fields.get("delay_ms") or 0))))
    return out


def text_steps(text: str) -> list[Step]:
    """Key presses that type ``text`` on a US layout; untypable characters are skipped."""
    shift = 0xE1
    out: list[Step] = []
    for char in text:
        found = c.TEXT_KEYS.get(char)
        if found is None:
            continue
        usage, shifted = found
        if shifted:
            out.append(Step("key", shift, True))
        out += [Step("key", usage, True, TEXT_HOLD_MS), Step("key", usage, False)]
        if shifted:
            out.append(Step("key", shift, False))
        out[-1] = Step(out[-1].kind, out[-1].code, out[-1].down, TEXT_GAP_MS)
    return out


def step_event(step: Step) -> tuple[int, int, int] | None:
    """The input event of a key/mouse/consumer step (None if it has no code)."""
    if step.kind == "key":
        code = c.HID_KEYS.get(step.code)
    elif step.kind == "consumer":
        code = c.CONSUMER_KEYS.get(step.code)
    elif step.kind == "mouse":
        code = c.MOUSE_BITS.get(step.code)
    else:
        return None
    return None if code is None else (c.EV_KEY, code, 1 if step.down else 0)


def action_keys(action: dict) -> list[int]:
    """Key codes a key/consumer/mouse action holds while its button is down, in
    press order ([] for actions that hold nothing)."""
    kind = action.get("kind")
    if kind == "key":
        key = c.HID_KEYS.get(action.get("usage", 0))
        mods = [code for bit, code in c.MOD_KEYS if action.get("mods", 0) & bit]
        return mods + ([key] if key is not None and key not in mods else [])
    if kind == "consumer":
        key = c.CONSUMER_KEYS.get(action.get("usage", 0))
        return [key] if key is not None else []
    if kind == "mouse":
        return [c.MOUSE_BUTTONS[action.get("button", "left")]]
    return []


def spawn(argv: list[str]):
    """Start a program directly (never through a shell), detached from the service."""
    program = os.path.expanduser(argv[0])
    return subprocess.Popen([program, *argv[1:]], shell=False, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            close_fds=True, start_new_session=True,
                            cwd=os.path.expanduser("~"))


@dataclass(eq=False)
class _Activation:
    """One press of a bound button that is still doing something."""
    key: tuple
    action: dict
    held: list = field(default_factory=list)     # codes this press holds down
    player: "_Player | None" = None


class _Player:
    """Plays steps (a host macro, typed text, rapid fire) with its timing."""

    def __init__(self, engine: "Engine", steps: list[Step], *, mode: str = "once",
                 count: int = 1, library=None, owner: _Activation | None = None):
        self.engine = engine
        self.root = steps
        self.mode = mode
        self.count = max(1, int(count)) if mode == "count" else 1
        self.library = library or {}
        self.owner = owner
        self.stack: list[list] = [[steps, 0, 0]]   # frame: [steps, index, return delay]
        self.iteration = 0
        self.emitted = 0
        self.held: dict[int, int] = {}           # code -> presses not yet released
        self.running = True
        self.loop_start = engine.clock()
        self.due = self.loop_start

    def _again(self) -> bool:
        self.iteration += 1
        if self.iteration >= MAX_REPEATS or self.emitted >= MAX_EVENTS:
            return False
        if self.mode in ("hold", "toggle"):
            return True
        return self.iteration < self.count

    def run(self, now: float) -> None:
        budget = STEP_BUDGET
        frame: list = []
        while self.running and budget > 0:
            if not self.stack:
                if not self._again():
                    self.engine._out(frame, self)
                    self.stop()
                    return
                self.stack = [[self.root, 0, 0]]
                elapsed = (now - self.loop_start) * 1000
                self.loop_start = max(now, self.loop_start + MIN_LOOP_MS / 1000)
                if elapsed < MIN_LOOP_MS:
                    self.engine._out(frame, self)
                    self._schedule(self.loop_start)
                    return
            top = self.stack[-1]
            steps, index = top[0], top[1]
            if index >= len(steps):
                self.stack.pop()
                if top[2] > 0:      # the macro call's trailing delay follows the child
                    self.engine._out(frame, self)
                    base = self.due if now - self.due < 0.002 else now
                    self._schedule(base + top[2] / 1000)
                    return
                continue
            top[1] = index + 1
            step = steps[index]
            budget -= 1
            delay_ms = step.delay_ms
            if step.kind == "macro":
                macro = self.library.get(step.code)
                if macro is not None and len(self.stack) < MAX_DEPTH:
                    # Event-then-delay: the call's delay is applied when the
                    # child's frame pops, not before the child starts.
                    self.stack.append([macro, 0, delay_ms])
                    delay_ms = 0
            elif step.kind != "delay":
                event = step_event(step)
                if event is not None:
                    if self.emitted >= MAX_EVENTS:
                        self.engine._out(frame, self)
                        self.stop()
                        return
                    if step.down or self.held.get(event[1]):
                        frame.append(event)
                        count = self.held.get(event[1], 0) + (1 if step.down else -1)
                        if count > 0:
                            self.held[event[1]] = count
                        else:
                            self.held.pop(event[1], None)
                        self.emitted += 1
            if delay_ms > 0:
                self.engine._out(frame, self)
                base = self.due if now - self.due < 0.002 else now
                self._schedule(base + delay_ms / 1000)
                return
        self.engine._out(frame, self)
        if self.running:
            self._schedule(now + YIELD_S)

    def _schedule(self, when: float) -> None:
        self.due = when
        self.engine._at(when, self)

    def stop(self) -> None:
        """Stop now, releasing whatever this playback still holds."""
        if not self.running:
            return
        self.running = False
        if self.held:
            self.engine._out([(c.EV_KEY, code, 0) for code, count in sorted(self.held.items())
                              for _ in range(count)], self)
            self.held.clear()
        if self.owner is not None and self.owner.player is self:
            self.owner.player = None
            self.engine._finished(self.owner)


class Engine:
    """Runs the actions of software-bound buttons on an output device."""

    def __init__(self, out, clock=time.monotonic, run_program=spawn, log=None):
        self.out = out
        self.clock = clock
        self.run_program = run_program
        self.log = log or (lambda text: None)
        self._queue: list = []
        self._seq = itertools.count()
        self._active: dict[tuple, _Activation] = {}
        self._toggled: dict[tuple, _Player] = {}
        self.children: list = []
        self._held: dict[int, dict[object, int]] = {}

    # -- scheduling ----------------------------------------------------------------
    def _at(self, when: float, player: _Player) -> None:
        heapq.heappush(self._queue, (when, next(self._seq), player))

    def next_due(self) -> float | None:
        while self._queue and not self._queue[0][2].running:
            heapq.heappop(self._queue)
        return self._queue[0][0] if self._queue else None

    def run_due(self, now: float | None = None) -> None:
        now = self.clock() if now is None else now
        budget = RUN_BUDGET
        while budget and self._queue and self._queue[0][0] <= now:
            budget -= 1
            when, _, player = heapq.heappop(self._queue)
            if player.running and player.due == when:
                player.run(now)

    def _out(self, events, owner=None) -> None:
        """A release can only release a press owned by the same activation."""
        frame = []
        for event in events:
            kind, code, value = event
            if kind != c.EV_KEY:
                frame.append(event)
                continue
            held = self._held.setdefault(code, {})
            if value:
                first = not held
                held[owner] = held.get(owner, 0) + 1
                if first:
                    frame.append(event)
            elif held.get(owner, 0):
                held[owner] -= 1
                if not held[owner]:
                    del held[owner]
                if not held:
                    frame.append(event)
            if not held:
                self._held.pop(code, None)
        if frame:
            self.out.emit(frame)

    def busy(self) -> bool:
        return bool(self._active) or any(p.running for p in self._toggled.values())

    # -- buttons ---------------------------------------------------------------------
    def press(self, key: tuple, action: dict, library: dict | None = None) -> None:
        """A bound button went down. ``library``: host macro id -> list of Step."""
        library = library or {}
        kind = action.get("kind")
        if kind == "host-macro" and action.get("mode") == "toggle":
            running = self._toggled.pop(key, None)
            if running is not None and running.running:
                running.stop()
                return
        current = self._active.get(key)
        if current is not None:
            playing = current.player
            if playing is not None and playing.running and playing.mode in ("once", "count"):
                return                        # one playback per button at a time
            self.release(key)
        activation = _Activation(key, action)
        held = action_keys(action)
        if held:
            activation.held = held
            self._out([(c.EV_KEY, code, 1) for code in held], activation)
        elif kind == "scroll":
            axis, step = c.SCROLL[action.get("dir", "up")]
            self._out([(c.EV_REL, axis, step)])
        elif kind == "double-click":
            self._play(activation, [Step("mouse", 1, True), Step("mouse", 1, False,
                                                               DOUBLE_CLICK_MS),
                                    Step("mouse", 1, True), Step("mouse", 1, False)])
        elif kind == "fire":
            interval = max(2, int(action.get("interval_ms", 40)))
            count = int(action.get("count", 3))
            clicks = [Step("mouse", 1, True, interval // 2),
                      Step("mouse", 1, False, interval - interval // 2)]
            self._play(activation, clicks, mode="hold" if count == 0 else "count",
                       count=max(1, count))
        elif kind == "text":
            self._play(activation, text_steps(action.get("text", "")))
        elif kind == "command":
            argv = list(action.get("argv") or ())
            if argv:
                try:
                    self.children.append(self.run_program(argv))
                    self.log(f"started {argv[0]}")
                except (OSError, ValueError) as exc:
                    self.log(f"cannot start {argv[0]}: {exc}")
        elif kind == "host-macro":
            steps = library.get(action.get("macro", 0))
            if steps is None:
                self.log(f"host macro {action.get('macro')} does not exist")
            else:
                mode = action.get("mode", "once")
                player = self._play(activation, steps, mode=mode,
                                    count=action.get("count", 1), library=library)
                if mode == "toggle" and player is not None:
                    self._toggled[key] = player
                    activation.player = None      # a toggle outlives its press
                    player.owner = None
        if activation.held or activation.player is not None:
            self._active[key] = activation

    def _play(self, activation: _Activation, steps, **kwargs) -> _Player | None:
        if not steps:
            return None
        player = _Player(self, list(steps), owner=activation, **kwargs)
        activation.player = player
        player.run(self.clock())
        return player

    def release(self, key: tuple) -> None:
        """The button went up: let go of what it holds; a ``hold`` macro or an
        endless rapid fire stops, a once/count macro and typing carry on."""
        activation = self._active.get(key)
        if activation is None:
            return
        if activation.held:
            self._out([(c.EV_KEY, code, 0) for code in reversed(activation.held)], activation)
            activation.held = []
        player = activation.player
        if player is not None and player.mode == "hold":
            player.stop()
        if activation.player is None:
            self._active.pop(key, None)

    def _finished(self, activation: _Activation) -> None:
        if not activation.held and self._active.get(activation.key) is activation:
            self._active.pop(activation.key, None)

    def stop(self, prefix=None) -> None:
        """Stop every activation (of keys starting with ``prefix``) and release
        what they hold."""
        def mine(key):
            return prefix is None or key[:len(prefix)] == tuple(prefix)
        for key in [k for k in self._toggled if mine(k)]:
            self._toggled.pop(key).stop()
        for key in [k for k in self._active if mine(k)]:
            activation = self._active.pop(key)
            if activation.player is not None:
                activation.player.owner = None
                activation.player.stop()
            if activation.held:
                self._out([(c.EV_KEY, code, 0) for code in reversed(activation.held)], activation)

    def reap(self) -> None:
        """Forget programs that have exited (so none stays a zombie)."""
        self.children = [p for p in self.children if p.poll() is None]
