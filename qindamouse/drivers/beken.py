"""Beken driver: BK3633 mice (Mad Catz M.M.O. 7+, Attack Shark R1 and X3).

The protocol is docs/protocols/beken.md. It was decoded from the Mad Catz
H.U.D. 1.0.38 (.NET 8: the mcz.allinone.devices MOJO7 plugin and its native
MOJO7/Api/hiddriver.dll) and from AttackShark.exe 1.0.0.2 and X3.exe, which
are built on the same "5 Profile-BK3633" HID library: the same report ids,
lengths, checksums, read request, key functions and notifications.

Everything is a feature report on the vendor collection (usage page 0x000b,
usage 0). A record is ``[id, length, head, body..., sum hi, sum lo]`` padded
to ``length`` bytes; ``head`` is the profile number (1-based) or the macro id
and the sum is the 16-bit sum of the body. Long records go in chunks
``[id, 4 + n, head, chunk, n bytes]``. Rate and profile records carry values
followed by their complements. To read a record the host sends
``A0 id length 00 head``, polls feature A0 until its byte 1 is 1 and reads
feature ``id``. The mouse reports ``03 <model id> <type> b3 b4`` on the 0x000a
collection of the same interface: DPI stage, battery, profile and write
acknowledgements (type 0x50, b3 = 0 accepted).

Models differ only in data (spec ``driver``): key table length and slots, the
key and macro dialect, the DPI encoding of the sensor record, the packing of
the lighting record, the read path, the write order and pacing, and the model
id that tells Attack Shark mice apart behind their shared receiver.

Unknown firmware records. Every record is read whole and kept raw in
``self.records``; ``plan`` patches only the fields a change owns (buttons,
DPI, rate, lighting, macros and the spec's ``settings``, each of which names
its record and byte) and writes the record back with the rest, such as the
shift layer, unchanged. A key the driver would not write back identically
reads as ``{"kind": "default"}`` and is rewritten only when its owner rebinds
it.

Do not send: feature ``10 08 00 ..`` (Mad Catz Update.exe enters the BK3633
bootloader with it), anything to the bootloader id (``registry.BOOTLOADERS``)
and receiver pairing; see the protocol document.
"""
from __future__ import annotations

from .. import actions as act
from ..diff import diff
from ..driver import Driver, DriverError, NotSupported, WriteStep, register
from ..model import DpiConfig, DpiStage, Macro, MacroEvent, MouseConfig, ProfileConfig, ZoneState
from ..transport import TransportError

REQUEST = 0xA0           # feature: prepare a record for reading
NOTICE = 0x03            # input: notifications and write acknowledgements
SENSOR, LIGHT, RATE, WAKE, KEYS, MACRO, PROFILE_DATA, VERSION, PROFILE, KEYS_FN = (
    0x04, 0x05, 0x06, 0x07, 0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x18)
NAMES = {SENSOR: "sensor", LIGHT: "lighting", RATE: "rate", WAKE: "wake", KEYS: "keys",
         MACRO: "macro", PROFILE: "profile", KEYS_FN: "shift keys"}
CHUNK = 60               # payload bytes per report of a split record
ATTEMPTS = 10            # the vendor libraries send a record up to ten times

# Notice types (byte 2): hiddriver.dll 0x10002630, H.U.D. DeviceService.WndProc,
# AttackShark.exe 0x496710, X3.exe 0x4132d0. Byte 1 is the model id.
T_DPI, T_BATTERY, T_ACK, T_LEVEL, T_PROFILE = 0x10, 0x40, 0x50, 0x60, 0x80
# Model ids of the Attack Shark Software pages (AttackShark.exe 0x4137b0); the
# firmware version's high byte is the same id (0x498b55).
MODEL_IDS = {0x85: "X6", 0x4D: "X3", 0x10: "R1", 0x55: "X11", 0x4E: "X3 MAX", 0xB1: "X1",
             0xBE: "X11 PRO", 0x01: "X3 PRO", 0x03: "V5 SE", 0x07: "X11 SE", 0x02: "X8 SE",
             0x06: "X8 Plus", 0x08: "X8 PRO", 0x04: "G3", 0x0E: "G3 PRO", 0xE5: "V3 PRO",
             0x24: "V6", 0xEA: "V3"}

# Key functions shared by both vendors (H.U.D. DriverApi.BUTTON_FUNCTION_TABLE;
# the Attack Shark picker tables 0x4eba08 / X3.exe 0x41c4a8 map onto the same codes).
F_OFF = 0x01
MOUSE = {0x02: "left", 0x03: "right", 0x04: "middle", 0x05: "back", 0x06: "forward"}
F_DOUBLE, F_FIRE = 0x07, 0x08
SCROLL = {0x09: "up", 0x0A: "down", 0x0B: "left", 0x0C: "right"}
DPI = {0x0D: "cycle", 0x0E: "up", 0x0F: "down"}
F_AIM, F_SHORTCUT, F_MACRO, F_WINDOWS = 0x10, 0x11, 0x12, 0x14
# Fixed media, browser and system functions as the HID consumer usages they name.
CONSUMER = {0x15: 0x0183, 0x16: 0x00B6, 0x17: 0x00B5, 0x18: 0x00CD, 0x19: 0x00B7,
            0x1A: 0x00E2, 0x1B: 0x00E9, 0x1C: 0x00EA, 0x1D: 0x0192, 0x1E: 0x018A,
            0x1F: 0x022A, 0x20: 0x0225, 0x21: 0x0224, 0x22: 0x0226, 0x23: 0x0194,
            0x24: 0x0227, 0x25: 0x0223, 0x26: 0x0221}
F_RATE = 0x28
PROFILE_OPS = {0x34: "cycle", 0x35: "up", 0x36: "down"}
LGUI = 0xE3
# Per-model key dialect (spec ``driver["keys"]``): the H.U.D. writes "Disable" as
# 00 00 00 (KeyAssignPageViewModel .cctor), the Attack Shark tools as 01 00 00.
DIALECT = {"disabled": F_OFF, "windows_key": False}

# Attack Shark R1 (PAW3311): sensor code per UI value v = 1..280, where DPI is 50 v up
# to 10000 and 100 (v - 100) above (AttackShark.exe tables 0x4eb674 and 0x4eb4e4).
PAW3311_CODES = bytes.fromhex(
    "01020304050608090a0b0c0e0f1011121315161718191b1c1d1e1f20222324252627292a2b2c2d2f30"
    "31323334363738393a3b3d3e3f40414344454647484a4b4c4d4e4f51525354555758595a5b5c5e5f60"
    "61626365666768696b6c6d6e6f70727374757677797a7b7c7d7f8081828384868788898a8b8d8e8f90"
    "919394959697989a9b9c9d9e9fa1a2a3a4a5a7a8a9aaabacaeafb0b1b2b3b5b6b7b8b9bbbcbdbebfc0"
    "c2c3c4c5c6c7c9cacbcccdcfd0d1d2d3d4d6d7d8d9dadbdddedfe0e1e3e4e5e6e7e8eaeb7677797a7b"
    "7c7d7f8081828384868788898a8b8d8e8f90919394959697989a9b9c9d9e9fa1a2a3a4a5a7a8a9aaab"
    "acaeafb0b1b2b3b5b6b7b8b9bbbcbdbebfc0c2c3c4c5c6c7c9cacbcccdcfd0d1d2d3")

# Lighting modes per codec. Mad Catz LIGHT_MODE: 0 off, 1 on, 2 breathing, 3 spectrum
# cycling (enum Neon), 4 colourful breathing (enum ColorLoop). Attack Shark: 0 off,
# 1 static, 2 breathing, 3 neon, 4 colour breathing, 5/6 static/breathing in the DPI
# stage colour (kept as "custom").
LIGHT_MODES = {"mcz": {0: "off", 1: "steady", 2: "breathing", 3: "cycle", 4: "neon"},
               "packed": {0: "off", 1: "steady", 2: "breathing", 3: "neon", 4: "cycle"}}

# Macros: [loop, 3 reserved, repeat, name (20), entries used, 50 x (attr, key)].
LOOPS = {0: "count", 1: "toggle", 2: "hold"}
MACRO_LINK = 0xFE        # (next macro id, FE): the macro continues in that record
MACROS = {
    # MOJO7 MacroModel.ToStruct: key attr 01/81, delays as own entries in 25/50/100 ms
    "mcz": {"mouse": {0x01: 0xF0, 0x02: 0xF1, 0x04: 0xF2, 0x08: 0xF3, 0x10: 0xF4},
            "units": {1: 25, 2: 50, 3: 100}, "entries": 49, "name": 20, "inline": False},
    # AttackShark.exe 0x4974b0/0x499af0: the delay rides in attr (10 ms, low bit set),
    # extensions in 50/100/200 ms, F6 a delay of its own, no name on the mouse
    "jxc": {"mouse": {0x01: 0xF1, 0x02: 0xF2, 0x04: 0xF3, 0x10: 0xF4, 0x08: 0xF5},
            "units": {1: 50, 2: 100, 3: 200}, "entries": 50, "name": 0, "inline": True},
}
PURE_DELAY = 0xF6


def checksum(body: bytes) -> bytes:
    """The 16-bit sum of a record body, high byte first."""
    total = sum(body) & 0xFFFF
    return bytes((total >> 8, total & 0xFF))


def record(report_id: int, length: int, head: int, body: bytes) -> bytes:
    """``[id, length, head, body, sum]`` zero-padded to ``length`` bytes."""
    out = bytes((report_id, length, head)) + bytes(body) + checksum(body)
    if len(out) > length:
        raise DriverError(f"record {report_id:02x} is {len(out)} bytes, the report {length}")
    return out.ljust(length, b"\0")


def split(report_id: int, head: int, payload: bytes, size: int,
          full_last: bool = False) -> list[bytes]:
    """``[id, 4 + n, head, chunk, n bytes]`` reports of ``size`` bytes, 60 payload bytes each.

    The length byte of the last chunk counts its own bytes; ``full_last`` gives it
    0x40 like the others (the Attack Shark tools on the cable).
    """
    reports = []
    for index, start in enumerate(range(0, len(payload), CHUNK)):
        part = payload[start:start + CHUNK]
        n = CHUNK if full_last else len(part)
        reports.append((bytes((report_id, 4 + n, head, index)) + part).ljust(size, b"\0"))
    return reports


def complement(*values: int) -> bytes:
    """Each value followed by its complement (rate, profile and wake records)."""
    return b"".join(bytes((v & 0xFF, ~v & 0xFF)) for v in values)


def request(report_id: int, length: int, head: int = 0) -> bytes:
    """The 8-byte feature report that prepares a record for reading."""
    return bytes((REQUEST, report_id, length, 0, head, 0, 0, 0))


def notice(report: bytes) -> tuple[int, int, int, int] | None:
    """``(model id, type, b3, b4)`` of a notification input report, or None."""
    if len(report) < 5 or report[0] != NOTICE:
        return None
    return report[1], report[2], report[3], report[4]


def acknowledgement(report: bytes) -> int | None:
    """The status byte of a write acknowledgement (0 accepted), or None."""
    if len(report) < 4 or report[0] != NOTICE or report[2] != T_ACK:
        return None
    return report[3]


def query(transport, report_id: int, length: int, head: int = 0,
          settle_ms: int = 100) -> bytes:
    """Prepare a record with A0, wait until the mouse has it, then read it.

    hiddriver.dll 0x10002b10 and AttackShark.exe 0x499220: the request (up to
    five times), feature A0 until its byte 1 is 1, then the record itself
    (the Query* exports wait 200 ms before reading it).
    """
    for attempt in range(5):
        try:
            transport.send_feature(request(report_id, length, head))
            transport.sleep(settle_ms)
            break
        except TransportError:
            transport.sleep(100)
            if attempt == 4:
                raise
    for _ in range(2):
        ready = bytes(transport.get_feature(REQUEST, 8))
        transport.sleep(100)
        if len(ready) > 1 and ready[1] == 1:
            break
    else:
        raise DriverError(f"the mouse did not prepare record 0x{report_id:02x}")
    transport.sleep(200)
    reply = bytes(transport.get_feature(report_id, length))
    if len(reply) < 3 or reply[0] != report_id:
        raise DriverError(f"record 0x{report_id:02x} read failed")
    return reply


# --- key records: [function, b1, b2] ------------------------------------------------------

def encode_action(action: dict, dialect: dict | None = None) -> tuple[int, int, int]:
    """The key record for an action other than a macro (see ``BekenDriver.encode_key``)."""
    d = {**DIALECT, **(dialect or {})}
    action = act.normalize(action)
    kind = action["kind"]
    if kind == "disabled":
        return d["disabled"], 0, 0
    if kind == "mouse":
        return next(f for f, b in MOUSE.items() if b == action["button"]), 0, 0
    if kind == "double-click":
        return F_DOUBLE, 0, 0
    if kind == "fire":
        if action != act.make("fire"):
            raise NotSupported("the fire record holds no rate; the firmware uses its own")
        return F_FIRE, 0, 0
    if kind == "scroll":
        return next(f for f, s in SCROLL.items() if s == action["dir"]), 0, 0
    if kind == "dpi" and action["op"] in DPI.values():
        return next(f for f, o in DPI.items() if o == action["op"]), 0, 0
    if kind == "dpi" and action["op"] == "shift":
        # H.U.D. SetKeyAssignItem: b1 0 = 50s up to 12750, b1 1 = 100s up to 25500
        dpi = action["dpi"]
        if dpi % 50 == 0 and 50 <= dpi <= 12750:
            return F_AIM, 0, dpi // 50
        if dpi % 100 == 0 and 12800 <= dpi <= 25500:
            return F_AIM, 1, dpi // 100
        raise NotSupported(f"an aim DPI of {dpi} cannot be stored")
    if kind == "key":
        if d["windows_key"] and action["usage"] == LGUI and not action["mods"]:
            return F_WINDOWS, 0, 0
        if action["mods"] & ~0x0F:
            raise NotSupported("key records take left Ctrl, Shift, Alt and Win only")
        return F_SHORTCUT, action["mods"], action["usage"]
    if kind == "consumer":
        function = next((f for f, u in CONSUMER.items() if u == action["usage"]), None)
        if function is None:
            raise NotSupported(f"no key function sends consumer usage 0x{action['usage']:03x}")
        return function, 0, 0
    if kind == "polling-cycle":
        return F_RATE, 0, 0
    if kind == "profile" and action["op"] in PROFILE_OPS.values():
        return next(f for f, o in PROFILE_OPS.items() if o == action["op"]), 0, 0
    raise NotSupported(f"Beken key records cannot do {act.describe(action)}")


def decode_action(function: int, b1: int, b2: int, dialect: dict | None = None) -> dict | None:
    """The action a key record holds, or None when the driver would not write it back."""
    d = {**DIALECT, **(dialect or {})}
    if function in MOUSE:
        action = act.make("mouse", button=MOUSE[function])
    elif function == d["disabled"]:
        action = act.make("disabled")
    elif function == F_DOUBLE:
        action = act.make("double-click")
    elif function == F_FIRE:
        action = act.make("fire")
    elif function in SCROLL:
        action = act.make("scroll", dir=SCROLL[function])
    elif function in DPI:
        action = act.make("dpi", op=DPI[function])
    elif function == F_AIM and b1 in (0, 1) and b2:
        action = act.make("dpi", op="shift", dpi=b2 * (100 if b1 else 50))
    elif function == F_WINDOWS:
        action = act.make("key", usage=LGUI, mods=0)
    elif function == F_SHORTCUT:
        action = act.make("key", usage=b2, mods=b1)
    elif function in CONSUMER:
        action = act.make("consumer", usage=CONSUMER[function])
    elif function == F_RATE:
        action = act.make("polling-cycle")
    elif function in PROFILE_OPS:
        action = act.make("profile", op=PROFILE_OPS[function])
    else:
        return None
    try:
        return action if encode_action(action, d) == (function, b1, b2) else None
    except (DriverError, NotSupported):
        return None


# --- macros ---------------------------------------------------------------------------------

def _delays(ms: int, units: dict[int, int]) -> list[tuple[int, int]]:
    """Delay entries ``(count, unit key)`` for ``ms`` (the smallest unit that holds it)."""
    out = []
    while ms >= min(units.values()) // 2:
        for key, unit in units.items():
            if ms <= 255 * unit or key == max(units):
                count = min(255, round(ms / unit))
                break
        out.append((count, key))
        ms -= count * units[key]
    return out


def encode_macro(macro: Macro, mode: str, count: int, dialect: str) -> bytes:
    """A macro record body (126 bytes) in the model's dialect."""
    d = MACROS[dialect]
    entries: list[tuple[int, int]] = []
    pending = 0                                  # a delay before the first event
    for e in macro.events:
        if e.kind == "delay":
            if entries:
                entries += _delays(e.delay_ms, d["units"])
            else:
                pending += e.delay_ms
            continue
        if e.kind == "key" and 0x04 <= e.code <= 0xE7:
            key = e.code
        elif e.kind == "mouse" and e.code in d["mouse"]:
            key = d["mouse"][e.code]
        else:
            raise NotSupported(f"these macros cannot hold {e.kind} event {e.code}")
        if pending:
            entries += _delays(pending, d["units"]) if not d["inline"] else \
                [(min(255, max(1, round(pending / 10))), PURE_DELAY)]
            pending = 0
        release = 0 if e.down else 0x80
        if not d["inline"]:
            entries.append((0x01 | release, key))       # the H.U.D. always writes 1
            entries += _delays(e.delay_ms, d["units"])
        elif e.delay_ms <= 1270:                      # AttackShark.exe 0x491b80
            entries.append((min(127, round(e.delay_ms / 10)) | 0x01 | release, key))
        else:
            entries.append(((e.delay_ms % 200) // 10 | 0x01 | release, key))
            entries += _delays(e.delay_ms // 200 * 200, {3: 200})
    if not 1 <= len(entries) <= d["entries"]:
        raise NotSupported(f"a macro holds 1 to {d['entries']} entries (events and delays), "
                           f"this one needs {len(entries)}")
    loop, repeat = {"once": (0, 1), "count": (0, count), "toggle": (1, 1),
                    "hold": (2, 1)}[mode]
    name = macro.name.encode("utf-8")[:d["name"]]
    while name:                                  # do not cut a character in half
        try:
            name.decode("utf-8")
            break
        except UnicodeDecodeError:
            name = name[:-1]
    body = bytes((loop, 0, 0, 0, repeat)) + name.ljust(20, b"\0") + bytes((len(entries),))
    return (body + b"".join(bytes(e) for e in entries)).ljust(126, b"\0")


def decode_macro(body: bytes, dialect: str) -> tuple[Macro, str, int] | None:
    """``(macro, mode, count)`` of a macro record body, or None if not decodable."""
    d = MACROS[dialect]
    loop, repeat, used = (body[0], body[4], body[25]) if len(body) >= 126 else (0xFF, 0, 0)
    if loop not in LOOPS or not used or len(body) < 26 + 2 * used or (loop == 0 and not repeat):
        return None
    try:
        name = body[5:25].split(b"\0")[0].decode("utf-8") if d["name"] else ""
    except UnicodeDecodeError:
        name = ""
    mouse = {code: mask for mask, code in d["mouse"].items()}
    events: list[MacroEvent] = []
    for i in range(used):
        attr, key = body[26 + 2 * i], body[27 + 2 * i]
        if key == MACRO_LINK:
            break
        if key in d["units"] or (d["inline"] and key == PURE_DELAY):
            ms = attr * (10 if key == PURE_DELAY else d["units"][key])
            if events:
                events[-1].delay_ms += ms
            else:
                events.append(MacroEvent("delay", 0, True, ms))
            continue
        if not d["inline"] and attr & 0x7F != 1:
            return None
        delay = (attr & 0x7F) * 10 if d["inline"] else 0
        if key in mouse:
            events.append(MacroEvent("mouse", mouse[key], not attr & 0x80, delay))
        elif 0x04 <= key <= 0xE7:
            events.append(MacroEvent("key", key, not attr & 0x80, delay))
        else:
            return None
    mode = LOOPS[loop]
    if mode == "count":
        return Macro(name, events), ("once" if repeat == 1 else "count"), repeat
    return Macro(name, events), mode, 1


def paw3311_record(v: int) -> tuple[int, int, int]:
    """``(code, flag, range bit)`` of R1 UI value ``v`` (AttackShark.exe 0x4970d0): the
    sensor code, the stage flag for 201-220 and the range bit for 221 and up."""
    if not 1 <= v <= len(PAW3311_CODES):
        raise NotSupported(f"the R1 has no DPI value {v}")
    return PAW3311_CODES[v - 1], 1 if 201 <= v <= 220 else 0, 1 if v >= 221 else 0


@register
class BekenDriver(Driver):
    family = "beken"
    features = frozenset({"battery"})          # status() reports the battery notices

    def __init__(self, spec, transport, gate=None, node=None):
        super().__init__(spec, transport, gate, node)
        self.layout = spec.driver
        self.records: dict[tuple[int, int], bytes] = {}   # (report id, head) -> body as read
        self.notices: dict[int, tuple[int, int]] = {}     # notice type -> (b3, b4)
        self.firmware = ""
        self.model_id: int | None = None
        self.readable = True
        self._slot = {b.id: int(b.driver["slot"]) for b in spec.buttons if "slot" in b.driver}
        self._read_keys: dict[tuple[int, str], bytes] = {}   # keys unknown when read
        self.loops: dict[int, tuple[str, int]] = {}           # macro id -> (mode, count)
        self.custom_light: dict[int, int] = {}                # head -> raw "custom" mode

    # Layout (spec ``driver``; Mad Catz defaults) ------------------------------------------
    def _keys(self) -> dict:
        return {"length": 95, "read": 0x5D, "slots": 30, "split": True, "twice": False,
                "shift": False, **self.layout.get("keys", {})}

    @property
    def _profiles(self) -> int:
        return max(1, self.spec.profiles)

    def _rates(self) -> dict[str, int]:
        # hiddriver.dll SendPRate 0x10003e40, AttackShark.exe 0x496da0: 125/250/500/1000
        return self.layout.get("rates", {"125": 8, "250": 4, "500": 2, "1000": 1})

    def _receiver(self) -> bool:
        return self.node is not None and \
            f"{self.node.pid:04x}" in self.layout.get("receiver_pids", ())

    def _link(self, key: str, default):
        """A per-link setting: ``{"cable": x, "receiver": y}`` or one value for both."""
        value = self.layout.get(key, default)
        if isinstance(value, dict):
            return value["receiver" if self._receiver() else "cable"]
        return value

    def _order(self) -> list[int]:
        names = self.layout.get("order", ["macro", "keys", "shift keys", "lighting",
                                          "sensor", "rate", "wake", "profile"])
        ids = {name: rid for rid, name in NAMES.items()}
        return [ids[n] for n in names]

    def _macros(self) -> str | None:
        return self.layout.get("macros") if self.spec.macros else None

    # Identification -------------------------------------------------------------------
    @classmethod
    def probe(cls, node, transport, candidates):
        """Which Attack Shark mouse is behind the shared receiver.

        AttackShark.exe picks the page from byte 1 of the first input report on
        the receiver (0x4137b0) and checks the firmware version's high byte
        against the same id (0x498b55); both are read-only.
        """
        ids = {int(s.driver["model_id"]): s for s in candidates if "model_id" in s.driver}
        if not ids:
            return list(candidates)
        for _ in range(8):
            found = notice(bytes(transport.read(64, 0)))
            if found is None:
                break
            if found[0] in ids:
                return [ids[found[0]]]
        try:
            reply = query(transport, VERSION, 8, settle_ms=500)
        except DriverError:
            raise DriverError("no mouse answered through the receiver") from None
        if reply[2] in ids:
            return [ids[reply[2]]]
        raise DriverError(f"the receiver's mouse reports model id 0x{reply[2]:02x}")

    # Transport ---------------------------------------------------------------------------
    def _ask(self, report_id: int, length: int, head: int = 0) -> bytes:
        """``query`` with the vendors' retries (H.U.D. Device.Query*: five tries)."""
        receiver = self._receiver()
        for attempt in range(5):
            if receiver:
                self.transport.sleep(200)        # both tools wait longer on the receiver
            try:
                return query(self.transport, report_id, length, head,
                             500 if receiver and "model_id" in self.layout else 100)
            except (DriverError, TransportError) as exc:
                if attempt == 4:
                    raise DriverError(f"{self.spec.name}: {exc}") from None
        raise AssertionError("unreachable")

    def _read_body(self, report_id: int, length: int, head: int, size: int) -> bytes:
        """A record's body (after id, length and head), kept for writing back."""
        body = self._ask(report_id, length, head)[3:3 + size]
        if len(body) < size:
            raise DriverError(f"{self.spec.name}: record 0x{report_id:02x} is short")
        self.records[(report_id, head)] = body
        return body

    def _note(self, report: bytes) -> None:
        found = notice(report)
        if found:
            self.model_id = found[0]
            self.notices[found[1]] = found[2:]

    def _acknowledged(self) -> int | None:
        """Status of the newest write acknowledgement queued on the node, if any."""
        status = None
        for _ in range(32):
            report = bytes(self.transport.read(64, 20))
            if not report:
                break
            result = acknowledgement(report)
            if result is None:
                self._note(report)
            else:
                status = result
        return status

    # Reading -----------------------------------------------------------------------
    def read(self) -> MouseConfig:
        self.records.clear()
        self._read_keys.clear()
        self.loops.clear()
        self.custom_light.clear()
        self.readable = True
        info = {}
        try:
            self._read_version()
        except NotSupported:
            raise
        except DriverError:
            if "factory" not in self.layout:
                raise
            self._use_factory()
            info["state"] = ("The mouse did not answer reads (its Windows tool never reads "
                             "it either): shown from the factory settings, and writes send "
                             "whole records built from them.")
        active, macros = 0, {}
        if self.readable:
            active = self._read_active_profile()
            for head in range(1, self._profiles + 1):
                self._read_profile_records(head)
            macros = self._read_macros()
            self._read_wake()
        profiles = [self._decode_profile(head) for head in range(1, self._profiles + 1)]
        if self.firmware:
            info["firmware"] = self.firmware
        if T_BATTERY in self.notices and self.notices[T_BATTERY][1] <= 10:
            info["battery"] = self.notices[T_BATTERY][1] * 10
        return MouseConfig(profiles, active, macros, info, self._decode_settings("device", 0))

    def _read_wake(self) -> None:
        """Record 07 (H.U.D. Device.LoadWakeMode: firmware 1.19 and later only)."""
        since = self.layout.get("wake_from")
        if since is None or not self._version_at_least(since):
            return
        mode = self._ask(WAKE, 8)[2]
        self.records[(WAKE, 0)] = complement(mode) + bytes((0x01, 0xFE))

    def _version_at_least(self, wanted: str) -> bool:
        try:
            return tuple(int(p) for p in self.firmware.split(".")) >= \
                tuple(int(p) for p in wanted.split("."))
        except ValueError:
            return False

    def _read_version(self) -> None:
        reply = self._ask(VERSION, 8)
        major, minor = reply[2], reply[3]
        self.records[(VERSION, 0)] = reply[2:8]
        own = self.layout.get("model_id")
        if own is None:          # H.U.D. Device.Initialization: hex digits, "10.22" is "1.0"
            text = f"{major:x}.{minor:02x}"
            self.firmware = "1.0" if text == "10.22" else text
            return
        self.firmware = f"{major:02x}.{minor:02x}"
        if major in MODEL_IDS and major != own:
            raise NotSupported(f"this mouse reports the model id of the Attack Shark "
                               f"{MODEL_IDS[major]} (0x{major:02x}), not the {self.spec.name}")

    def _use_factory(self) -> None:
        """The records the vendor tool starts from when it cannot read (Attack Shark X3)."""
        self.readable = False
        ids = {name: rid for rid, name in NAMES.items()}
        for name, value in self.layout["factory"].items():
            self.records[(ids[name], 1)] = bytes.fromhex(value)

    def _combined(self) -> bool:
        """Whether a profile comes in one 0a record (H.U.D.: firmware 1.19 and later;
        AttackShark.exe 0x4989f0: a firmware whose version is not the model id)."""
        rule = self.layout.get("combined_read")
        if rule is None:
            return False
        if rule == "model_id":
            return self.records[(VERSION, 0)][0] != self.layout["model_id"]
        return self._version_at_least(rule)

    def _read_active_profile(self) -> int:
        if self._profiles < 2:
            return 0
        reply = self._ask(PROFILE, 10)
        number = reply[2]                         # the reply is 0c len id count
        if 1 <= number <= self._profiles:
            self.records[(PROFILE, 0)] = complement(number, self._profiles)
            return number - 1
        return 0

    def _read_profile_records(self, head: int) -> None:
        keys = self._keys()
        size = 3 * keys["slots"]
        if self._combined():
            self._read_combined(head, size)
            return
        self._read_body(KEYS, keys["read"], head, size)
        if keys["shift"]:
            self._read_body(KEYS_FN, keys["read"], head, size)
        self.records[(RATE, head)] = complement(self._ask(RATE, 9, head)[3])
        self._read_body(SENSOR, 0x38, head, 47)
        self._read_body(LIGHT, 0x0F, head, 8)

    def _read_combined(self, head: int, size: int) -> None:
        """Record 0a: one whole profile (H.U.D. Device.LoadProfileData; AttackShark.exe
        0x4989f0 asks for 0x80 bytes): the rate code at byte 3, sensor fields from 5,
        lighting fields from 55, keys from 65 and shift-layer keys from 157."""
        keys = self._keys()
        reply = self._ask(PROFILE_DATA, self.layout.get("combined_length", 0xFF), head)
        if len(reply) < (157 if keys["shift"] else 65) + size:
            raise DriverError(f"{self.spec.name}: profile record {head} is short")
        self.records[(RATE, head)] = complement(reply[3])
        self.records[(SENSOR, head)] = reply[5:52]
        self.records[(LIGHT, head)] = reply[55:63]
        self.records[(KEYS, head)] = reply[65:65 + size]
        if keys["shift"]:
            self.records[(KEYS_FN, head)] = reply[157:157 + size]

    def _decode_profile(self, head: int) -> ProfileConfig:
        keys = self.records[(KEYS, head)]
        buttons = {}
        for b in self.spec.buttons:
            slot = self._slot[b.id]
            triple = keys[3 * slot:3 * slot + 3]
            action = self.decode_key(triple, slot)
            if action is None:
                self._read_keys[(head, b.id)] = bytes(triple)
                action = {"kind": "default"}
            buttons[b.id] = action
        rate = self.records.get((RATE, head), b"")
        polling = next((int(r) for r, c in self._rates().items() if rate[:1] == bytes((c,))),
                       None)
        lighting = {}
        if self.spec.zones and (LIGHT, head) in self.records:
            state = self.decode_light(head, self.records[(LIGHT, head)])
            if state is not None:
                lighting[self.spec.zones[0].id] = state
        return ProfileConfig(buttons, self.decode_dpi(self.records[(SENSOR, head)]),
                             polling, lighting, self._decode_settings("profile", head))

    # Settings (spec ``settings``: each names its record, byte and codec) ---------------
    def _setting_records(self, setting, head: int) -> list[tuple[int, int]]:
        names = setting.driver["record"]
        ids = {name: rid for rid, name in NAMES.items()}
        out = []
        for name in [names] if isinstance(names, str) else names:
            rid = ids[name]
            out.append((rid, 0 if rid in (WAKE, PROFILE) else head))
        return out

    def _decode_settings(self, scope: str, head: int) -> dict:
        out = {}
        for setting in self.spec.settings:
            if setting.scope != scope:
                continue
            key = self._setting_records(setting, head)[0]
            if key not in self.records:
                continue
            body, d = self.records[key], setting.driver
            at, codec = d["byte"], d.get("codec", "byte")
            if codec == "bool":
                value = body[at] == d.get("on", 1)
            elif codec == "nibbles":    # high nibbles of two bytes (Attack Shark deep sleep)
                value = body[at] & 0xF0 | body[at + 1] >> 4
            else:
                value = body[at]
            if setting.problem(value) is None:
                out[setting.id] = value
        return out

    def _encode_setting(self, setting, body: bytearray, value) -> None:
        problem = setting.problem(value)
        if problem:
            raise DriverError(problem)
        d = setting.driver
        at, codec = d["byte"], d.get("codec", "byte")
        if codec == "bool":
            body[at] = d.get("on", 1) if value else d.get("off", 0)
        elif codec == "nibbles":
            body[at] = body[at] & 0x0F | value & 0xF0
            body[at + 1] = body[at + 1] & 0x0F | (value & 0x0F) << 4
        else:
            body[at] = value
        if d["record"] == "wake":
            body[:2] = complement(value)          # 07 08 mode ~mode 01 fe

    # Macros ----------------------------------------------------------------------------
    def _macro_ids(self) -> list[int]:
        """Macro ids the key tables play (both tools read only these)."""
        ids = set()
        for (report_id, _), body in self.records.items():
            if report_id in (KEYS, KEYS_FN):
                for i in range(0, len(body) - 2, 3):
                    if body[i] == F_MACRO and body[i + 2]:
                        ids.add(body[i + 2])
        return sorted(ids)

    def _read_macros(self) -> dict[int, Macro]:
        dialect = self._macros()
        if dialect is None:
            return {}
        macros = {}
        for number in self._macro_ids():
            if number > self.spec.macros.slots:
                continue
            decoded = decode_macro(self._read_macro_chain(number), dialect)
            if decoded is not None:
                macros[number - 1] = decoded[0]
                self.loops[number] = decoded[1:]
        return macros

    def _read_macro_chain(self, number: int) -> bytes:
        """Macro ``number`` with the entries of the records it links to appended."""
        body = bytearray(self._read_body(MACRO, 0x83, number, 126))
        seen = {number}
        while True:
            used = min(body[25], 50)
            last = body[26 + 2 * (used - 1):26 + 2 * used] if used else b""
            if len(last) < 2 or last[1] != MACRO_LINK or last[0] in seen or len(seen) > 8:
                return bytes(body)
            seen.add(last[0])
            more = self._read_body(MACRO, 0x83, last[0], 126)
            del body[26 + 2 * (used - 1):]
            body += more[26:26 + 2 * min(more[25], 50)]
            body[25] = min(0xFF, (len(body) - 26) // 2)    # entries of the whole chain

    # Codecs (per model) ----------------------------------------------------------------
    def decode_key(self, triple: bytes, slot: int) -> dict | None:
        function, b1, b2 = triple
        if function == F_MACRO:
            if b1 or b2 not in self.loops:
                return None
            if self.layout.get("macro_per_button") and b2 != slot + 1:
                return None
            mode, count = self.loops[b2]
            return act.make("macro", slot=b2 - 1, mode=mode, count=count)
        return decode_action(function, b1, b2, self._keys())

    def encode_key(self, action: dict, slot: int) -> bytes:
        if action["kind"] == "macro":
            if self.spec.macros is None or not 0 <= action["slot"] < self.spec.macros.slots:
                raise NotSupported(f"{self.spec.name} has no macro slot {action['slot'] + 1}")
            if self.layout.get("macro_per_button") and action["slot"] != slot:
                raise NotSupported(f"each {self.spec.name} button plays its own macro: bind "
                                   f"this one to macro {slot + 1}")
            return bytes((F_MACRO, 0, action["slot"] + 1))
        return bytes(encode_action(action, self._keys()))

    def decode_dpi(self, body: bytes) -> DpiConfig | None:
        if self.spec.dpi is None:
            return None
        mask, current = body[2], body[21]
        stages = []
        for i in range(self.spec.dpi.stages):
            xy = self._dpi_value(body, i)
            if xy is None:
                return None
            x, y = xy
            colour = tuple(body[22 + 3 * i:25 + 3 * i]) if self.spec.dpi.stage_colors else None
            stages.append(DpiStage(x, None if y == x else y, colour, bool(mask >> i & 1)))
        active = current - 1 if 1 <= current <= len(stages) else 0
        return DpiConfig(stages, active)

    def _dpi_value(self, body: bytes, i: int) -> tuple[int, int] | None:
        codec = self.layout.get("dpi", "xy200")
        if codec == "xy200":     # Mad Catz SENSOR.DpiX/DpiY in 200s
            x, y = body[5 + i], body[13 + i]
            return (200 * x, 200 * y) if x and y else None
        if codec == "x50":       # Attack Shark X3: v - 1 split over DpiX (low) and DpiY (high)
            value = 50 * ((body[5 + i] | body[13 + i] << 8) + 1)
            return value, value
        if codec == "paw3311":   # Attack Shark R1 (AttackShark.exe 0x4970d0, 0x4993c0)
            wanted = (body[5 + i], body[13 + i], body[3] >> i & 1)
            for v in range(1, len(PAW3311_CODES) + 1):
                if paw3311_record(v) == wanted:
                    value = 50 * v if v <= 200 else 100 * (v - 100)
                    return value, value
            return None
        raise NotSupported(f"{self.spec.name}: unknown DPI codec {codec!r}")

    def encode_dpi(self, body: bytearray, dpi: DpiConfig) -> None:
        codec = self.layout.get("dpi", "xy200")
        enabled = [s.enabled for s in dpi.stages]
        count = sum(enabled)
        if not count or enabled != [True] * count + [False] * (len(enabled) - count):
            raise DriverError(f"{self.spec.name} uses DPI stages 1 to n: enable them in order")
        lo, hi = self.spec.dpi.min, self.spec.dpi.max
        for i, stage in enumerate(dpi.stages):
            x, y = stage.x, stage.y if stage.y is not None else stage.x
            if not lo <= x <= hi or not lo <= y <= hi:
                raise NotSupported(f"{self.spec.name} stores {lo}-{hi} DPI")
            if codec == "xy200":
                if x % 200 or y % 200:
                    raise NotSupported(f"{self.spec.name} stores DPI in steps of 200")
                body[5 + i], body[13 + i] = x // 200, y // 200
            elif codec == "x50":
                if x != y or x % 50:
                    raise NotSupported(f"{self.spec.name} stores one DPI in steps of 50")
                raw = x // 50 - 1
                body[5 + i], body[13 + i] = raw & 0xFF, raw >> 8
            elif codec == "paw3311":
                if x != y or (x % 50 if x <= 10000 else x % 100):
                    raise NotSupported(f"{self.spec.name} stores one DPI in steps of 50 to "
                                       "10000, then 100")
                code, flag, high = paw3311_record(x // 50 if x <= 10000 else x // 100 + 100)
                body[5 + i], body[13 + i] = code, flag
                body[3] = body[3] & ~(1 << i) & 0xFF | high << i
                body[4] = body[3]                 # AttackShark.exe 0x4970d0 copies it
            else:
                raise NotSupported(f"{self.spec.name}: unknown DPI codec {codec!r}")
            if self.spec.dpi.stage_colors and stage.color is not None:
                body[22 + 3 * i:25 + 3 * i] = bytes(stage.color)
        body[2] = (1 << count) - 1                 # the tools enable stages 1..n
        if 0 <= dpi.active < count:
            body[21] = dpi.active + 1

    def decode_light(self, head: int, body: bytes) -> ZoneState | None:
        codec = self.layout.get("light")
        if codec == "mcz":       # mode, speed 1-5 (shown 6 - x), brightness 1-8, RGB, sleep
            mode = LIGHT_MODES["mcz"].get(body[0] & 0x0F)
            if mode is None:
                return None
            speed = 6 - min(max(body[1], 1), 5)
            brightness = min(max(body[2], 1), 8)
        elif codec == "packed":  # Attack Shark 0x496da0: mode << 4, 9 - speed, brightness
            raw = body[0] >> 4
            mode = LIGHT_MODES["packed"].get(raw)
            if mode is None:
                mode = "custom"
                self.custom_light[head] = raw
            speed = min(max(9 - (body[1] & 0x0F), 4), 8) - 3
            brightness = min(max(body[2] & 0x0F, 1), 8)
        else:
            return None
        return ZoneState(mode, tuple(body[3:6]), round(brightness * 100 / 8), (speed - 1) * 25)

    def encode_light(self, head: int, body: bytearray, state: ZoneState) -> None:
        codec = self.layout.get("light")
        modes = LIGHT_MODES.get(codec or "", {})
        if state.mode == "custom" and head in self.custom_light:
            value = self.custom_light[head]
        else:
            value = next((v for v, m in modes.items() if m == state.mode), None)
        if value is None:
            raise NotSupported(f"{self.spec.name} has no {state.mode!r} lighting")
        speed = max(1, min(5, 1 + round(state.speed / 25)))
        brightness = max(1, min(8, round(state.brightness * 8 / 100)))
        if codec == "mcz":
            if modes.get(body[0] & 0x0F) != state.mode:
                body[0] = value                   # the H.U.D. writes the plain mode
            body[1], body[2] = 6 - speed, brightness
        else:                    # the sleep timer nibbles stay in bytes 1-2
            body[0] = value << 4
            body[1] = body[1] & 0xF0 | (9 - (speed + 3))
            body[2] = body[2] & 0xF0 | (brightness if value in (1, 5) else 8)
        body[3:6] = bytes(state.color)

    # Planning ----------------------------------------------------------------------
    def _bodies(self, old: MouseConfig, new: MouseConfig) -> tuple[dict, dict]:
        """New record bodies keyed ``(id, head)`` and their labels; pure."""
        bodies: dict[tuple[int, int], bytearray] = {}
        labels: dict[tuple[int, int], list[str]] = {}

        def body(report_id: int, head: int) -> bytearray:
            key = (report_id, head)
            if key not in bodies:
                if key not in self.records:
                    raise NotSupported(f"{self.spec.name}: read the mouse before writing")
                bodies[key] = bytearray(self.records[key])
            return bodies[key]

        macros: set[int] = set()
        for c in diff(old, new):
            head = c.profile + 1
            if c.kind == "button":
                action = act.normalize(c.new)
                slot = self._slot[c.key]
                body(KEYS, head)[3 * slot:3 * slot + 3] = \
                    self._key_triple(head, c.key, slot, action)
                labels.setdefault((KEYS, head), []).append(f"{c.key}: {act.describe(action)}")
                if action["kind"] == "macro":
                    macros.add(action["slot"])
            elif c.kind == "dpi":
                self.encode_dpi(body(SENSOR, head), c.new)
                labels[(SENSOR, head)] = ["DPI " + "/".join(str(s.x) for s in c.new.stages
                                                           if s.enabled)]
            elif c.kind == "polling":
                code = self._rates().get(str(c.new))
                if code is None:
                    raise NotSupported(f"{self.spec.name} cannot poll at {c.new} Hz")
                bodies[(RATE, head)] = bytearray(complement(code))   # nothing else in it
                labels[(RATE, head)] = [f"polling {c.new} Hz"]
            elif c.kind == "zone":
                self.encode_light(head, body(LIGHT, head), c.new)
                labels[(LIGHT, head)] = [f"lighting: {c.new.mode}"]
            elif c.kind == "setting":
                setting = self.spec.setting(c.key)
                for key in self._setting_records(setting, head):
                    self._encode_setting(setting, body(*key), c.new)
                    labels.setdefault(key, []).append(f"{setting.label}: {setting.text(c.new)}")
            elif c.kind == "macro":
                macros.add(int(c.key))
            elif c.kind == "active-profile":
                if not 0 <= c.new < self._profiles:
                    raise DriverError(f"{self.spec.name} has profiles 1-{self._profiles}")
                bodies[(PROFILE, 0)] = bytearray(complement(c.new + 1, self._profiles))
                labels[(PROFILE, 0)] = [f"active profile {c.new + 1}"]
        for slot in sorted(macros):
            macro_body = self._macro_body(new, slot)
            if macro_body is not None:
                bodies[(MACRO, slot + 1)] = bytearray(macro_body)
                labels[(MACRO, slot + 1)] = [f"macro {slot + 1}"]
        return bodies, labels

    def _macro_body(self, config: MouseConfig, slot: int) -> bytes | None:
        """Macro ``slot``'s record with the repeat mode of the buttons that play it."""
        dialect = self._macros()
        if dialect is None:
            raise NotSupported(f"{self.spec.name} has no macros")
        loops = {(a["mode"], a["count"]) for p in config.profiles for a in
                 (act.normalize(x) for x in p.buttons.values())
                 if a["kind"] == "macro" and a["slot"] == slot}
        if len(loops) > 1:
            raise NotSupported(f"{self.spec.name} keeps the repeat mode with the macro: "
                               f"bind macro {slot + 1} with one mode")
        macro = config.macros.get(slot)
        if macro is None or not macro.events:
            if loops:
                raise NotSupported(f"macro {slot + 1} is empty; record it before binding it")
            return None                          # unbound and cleared: nothing plays it
        mode, count = loops.pop() if loops else self.loops.get(slot + 1, ("once", 1))
        return encode_macro(macro, mode, count, dialect)

    def _key_triple(self, head: int, button_id: str, slot: int, action: dict) -> bytes:
        if action["kind"] != "default":
            return self.encode_key(action, slot)
        stashed = self._read_keys.get((head, button_id))
        if stashed is not None:                # unknown when read: write it back unchanged
            return stashed
        button = self.spec.button(button_id)
        if "factory" in button.driver:         # a vendor function with no action kind
            return bytes.fromhex(button.driver["factory"])
        return self.encode_key(act.normalize(button.default), slot)

    def _reports(self, report_id: int, head: int, body: bytes) -> list[bytes]:
        keys = self._keys()
        if report_id in (KEYS, KEYS_FN):
            if keys["split"]:
                return split(report_id, head, bytes(body) + checksum(body), keys["length"])
            return [record(report_id, keys["length"], head, body)]
        if report_id == SENSOR:
            return [record(SENSOR, 0x38, head, body)]
        if report_id == LIGHT:
            return [record(LIGHT, 0x0F, head, body)]
        if report_id == RATE:
            return [(bytes((RATE, 9, head)) + bytes(body)).ljust(9, b"\0")]
        if report_id == PROFILE:
            return [(bytes((PROFILE, 10)) + bytes(body)).ljust(10, b"\0")]
        if report_id == WAKE:
            return [(bytes((WAKE, 8)) + bytes(body)).ljust(8, b"\0")]
        if report_id == MACRO:
            return split(MACRO, head, bytes(body) + checksum(body), 64,
                         self._link("macro_full_last", False))
        raise NotSupported(f"{self.spec.name}: no writer for record 0x{report_id:02x}")

    @staticmethod
    def _group(reports: list[tuple[bytes, str]], pace: int) -> list[WriteStep]:
        """One record: each report then the vendor's wait; the last wait checks the ack."""
        steps: list[WriteStep] = []
        for index, (report, label) in enumerate(reports):
            steps += [WriteStep("feature", report, label),
                      WriteStep("delay", ms=pace,
                                label="ack" if index == len(reports) - 1 else "")]
        return steps

    def _steps(self, bodies: dict, labels: dict | None = None) -> list[WriteStep]:
        """Reports for record bodies, in the vendor's order and pacing."""
        order = self._order()
        steps: list[WriteStep] = []
        for key in sorted(bodies, key=lambda k: (order.index(k[0]), k[1])):
            report_id, head = key
            text = "; ".join((labels or {}).get(key, ())) or NAMES.get(report_id, "record")
            if report_id not in (MACRO, PROFILE, WAKE) and self._profiles > 1:
                text = f"profile {head}: {text}"
            pace = self._link("pace", 400)
            if report_id == MACRO:
                pace = self._link("macro_pace", pace)
            reports = [(r, text) for r in self._reports(report_id, head, bodies[key])]
            times = 2 if report_id == KEYS and self._keys()["twice"] else 1
            for _ in range(times):               # the H.U.D. sends the key table twice
                steps += self._group(reports, pace)
                if self.layout.get("gap"):
                    steps.append(WriteStep("delay", ms=self.layout["gap"]))
        return steps

    def plan(self, old: MouseConfig, new: MouseConfig) -> list[WriteStep]:
        return self._steps(*self._bodies(old, new))

    def write(self, old, new, progress=None):
        bodies, _ = self._bodies(old, new)
        steps = self.plan(old, new)
        self.execute(steps, progress)
        for (report_id, head), body in bodies.items():
            self.records[(report_id, head)] = bytes(body)
            if report_id == MACRO:
                decoded = decode_macro(bytes(body), self._macros())
                if decoded:
                    self.loops[head] = decoded[1:]
        for c in diff(old, new):
            if c.kind == "button" and c.new.get("kind") != "default":
                self._read_keys.pop((c.profile + 1, c.key), None)
        return steps

    # Writing -------------------------------------------------------------------------
    def execute(self, steps, progress=None) -> None:
        self.gate.check(self.spec)
        steps = list(steps)
        group: list[WriteStep] = []
        done = 0
        for index, step in enumerate(steps):
            if progress:
                progress(index, len(steps), step.label)
            if step.op == "feature":
                if not group:
                    self.transport.drain()
                self._send_feature(step)
                group.append(step)
                continue
            self._send(step)
            if step.op == "delay" and step.label == "ack":
                self._confirm(group, first=not done)
                done += 1
                group = []

    def _send_feature(self, step: WriteStep) -> None:
        """One report; the H.U.D. and the R1 page retry a report the OS refused."""
        for attempt in range(5):
            try:
                self._send(step)
                return
            except TransportError:
                if attempt == 4:
                    raise
                self.transport.sleep(200)

    def _confirm(self, group: list[WriteStep], first: bool) -> None:
        """Send a record again until the mouse accepts it (ten sends at most).

        A rejected record is always sent again. With no acknowledgement in
        sight it is sent again only where the vendor waits for one (``ack``:
        the H.U.D. on both links, the Attack Shark tools on the receiver);
        after ten sends it counts as written, as it does there.
        """
        insist = self._link("ack", True)
        for _ in range(ATTEMPTS - 1):
            status = self._acknowledged()
            if status == 0 or (status is None and not insist):
                return
            for step in group:
                self._send_feature(step)
                self.transport.sleep(self._link("pace", 400))
        if self._acknowledged():
            raise DriverError(f"{self.spec.name} rejected {group[0].label!r}" +
                              ("" if first else ". Records before it are stored; read the "
                               "mouse again."))

    # Backups and live status -------------------------------------------------------------
    def backup(self) -> dict | None:
        """Every record the driver reads, as read (the mouse has no flat image)."""
        self.read()
        if not self.readable:
            return None
        return {"family": self.family,
                "records": {f"{rid:02x}:{head}": body.hex()
                            for (rid, head), body in sorted(self.records.items())
                            if rid != VERSION}}

    def restore(self, image: dict) -> None:
        """Write back every record of a backup that differs from the mouse now."""
        self.gate.check(self.spec)
        if image.get("family") != self.family or not isinstance(image.get("records"), dict):
            raise DriverError(f"not a {self.family} backup image")
        wanted = {}
        for key, value in image["records"].items():
            rid, _, head = key.partition(":")
            wanted[(int(rid, 16), int(head))] = bytes.fromhex(value)
        self.read()
        changed = {key: body for key, body in wanted.items() if self.records.get(key) != body}
        if changed:
            self.execute(self._steps(changed, {k: ["restore"] for k in changed}))
            self.records.update(changed)

    def status(self) -> dict:
        """What the mouse announced since the last look (no requests are sent)."""
        self._acknowledged()
        out = {}
        if T_PROFILE in self.notices and 1 <= self.notices[T_PROFILE][0] <= self._profiles:
            out["active_profile"] = self.notices[T_PROFILE][0] - 1
        if T_DPI in self.notices and self.notices[T_DPI][0] >= 1:
            out["dpi_stage"] = self.notices[T_DPI][0] - 1
        if T_BATTERY in self.notices and self.notices[T_BATTERY][1] <= 10:
            state, level = self.notices[T_BATTERY]
            out["battery"] = level * 10
            out["charging"] = state == 3          # Attack Shark: 3 charging (0x4132d0)
        return out
