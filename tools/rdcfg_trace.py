#!/usr/bin/env python3
"""Run Redragon RDCfg.exe 1.0.58's report builders in a small x86 interpreter.

Analysis aid behind docs/protocols/holtek-redragon.md. RDCfg keeps each
model's button layout, sensor and lighting table in code (branches on the
model name), so rather than read 54 branches by hand this interprets the
builders over ``objdump -d -M intel`` text with the model name stubbed in and
records the reports they pass to hid_send_feature_report. The vendor binary
is never executed; Qt string compares and imports are stubbed, x87 code
stops the run. Needs binutils' objdump with pei-i386 support.

    rdcfg_trace.py models  RDCfg.exe "REDRAGON Gaming Mouse" userappdata-Config.ini
    rdcfg_trace.py sensors RDCfg.exe
    rdcfg_trace.py vectors RDCfg.exe

``models`` prints, per model in the INI list: USB ids and bcdDevice range,
RDCfg's sensor id and lighting table, each button slot the per-model writer
(0x45e2f0) sends with its record index and the record 0x45d280 builds from
the model's DefaultProfile.prof. ``sensors`` prints slider index -> DPI
(0x432cb0) and the X/Y record bytes the DPI writer (0x4587c0) builds.
``vectors`` prints the reference traces the driver tests compare against:
button records (0x45d280) for macros, gun files, fire keys, sniper, LED
switch, Rate +/- and the Windows/browser/media functions; lighting (0x457a20)
per type and effect; macro slots (0x45a9f0); scroll speed (0x458580) and
lift-off (0x458e20).
"""
from __future__ import annotations

import json
import hashlib
import re
import struct
import subprocess
import sys
from pathlib import Path

IMAGE_BASE = 0x400000
FAKE_IAT = 0xEE000000
REGS = ("eax", "ecx", "edx", "ebx", "esp", "ebp", "esi", "edi")
SUB8 = {"al": ("eax", 0), "cl": ("ecx", 0), "dl": ("edx", 0), "bl": ("ebx", 0),
        "ah": ("eax", 8), "ch": ("ecx", 8), "dh": ("edx", 8), "bh": ("ebx", 8)}
SUB16 = {"ax": "eax", "cx": "ecx", "dx": "edx", "bx": "ebx", "si": "esi", "di": "edi",
         "bp": "ebp", "sp": "esp"}

# RDCfg.exe 1.0.58 (sha256 9e8c21b190a7a7e3...) addresses
GET_MODEL = 0x4246E0           # current model name into a QString
LED_TYPE, SENSOR = 0x432550, 0x431FD0
INDEX_TO_DPI = 0x432CB0
WRITE_BUTTONS, WRITE_BUTTON = 0x45E2F0, 0x45D280
WRITE_FIXED = 0x45BE50
WRITE_DPI, WRITE_LED, WRITE_POLLING = 0x4587C0, 0x457A20, 0x458350
PROFILE, PSTRIDE = 0x4EE1E4, 0x2518       # profile p data; +0x60 + 0xd8*slot: buttons
LED_MODES = 0x4F05B0                      # profile p, mode m: + 0x2518p + 0x24m
SENSOR_RANGE = {3325: (1, 75), 3327: (1, 106), 3360: (1, 180), 3389: (2, 480),
                3399: (0, 599), 3395: (0, 779), 3212: (16, 111), 3104: (14, 159),
                3335: (1, 240), 3333: (2, 120)}   # 0x437960 slider ranges
SENSOR_IDS = {3325: 0xCFD, 3327: 0xCFF, 3360: 0xD20, 3389: 0xD3D, 3399: 0xD47, 3395: 0xD43,
              3212: 0xC8C, 3104: 0xC20, 3335: 0xD07, 3333: 0xD05}   # 0x431fd0 results
SENSOR_MODEL = {3325: "M711", 3327: "MAMMOTH", 3360: "LEGEND", 3389: "M998-RGB", 3399: "2890",
                3395: "2903 3395", 3212: "GRIFFIN", 3104: "2850", 3335: "2805",
                3333: "TITANOBOA3"}


class Stop(Exception):
    pass


class Emu:
    """Enough of x86-32 for RDCfg's builders (integer code, cdecl/thiscall/stdcall)."""

    _cache: dict = {}

    def __init__(self, exe: str):
        if exe not in Emu._cache:
            Emu._cache[exe] = Emu._load(exe)
        pages, self.ins, self.nxt, self.fake = Emu._cache[exe]
        self.pages = {k: bytearray(v) for k, v in pages.items()}
        self.stubs: dict = {}
        self.r = dict.fromkeys(REGS, 0)
        self.zf = self.sf = self.cf = self.of = False

    @staticmethod
    def _load(exe: str):
        """Sections, objdump's instructions and fake import slots (parsed once per exe)."""
        data = Path(exe).read_bytes()
        if hashlib.sha256(data).hexdigest() != \
                "9e8c21b190a7a7e36016aabb5fa80126d13a085fb601cbb1441509cf78e11257":
            raise Stop("expected the reviewed RDCfg.exe 1.0.58 host configuration binary")
        pe = struct.unpack_from("<I", data, 0x3C)[0]
        count, optional = struct.unpack_from("<H", data, pe + 6)[0], \
            struct.unpack_from("<H", data, pe + 20)[0]
        e = Emu.__new__(Emu)
        e.pages = {}
        for i in range(count):
            vsz, va, rawsz, raw = struct.unpack_from("<IIII", data, pe + 24 + optional + 40 * i + 8)
            e.write(IMAGE_BASE + va, data[raw:raw + min(rawsz, vsz)])
        text = subprocess.run(["objdump", "-d", "-M", "intel", "--no-show-raw-insn", exe],
                              capture_output=True, text=True, check=True).stdout
        ins, order = {}, []
        for line in text.splitlines():
            m = re.match(r"\s+([0-9a-f]+):\t(.*)$", line)
            if m and m.group(2).strip() and not m.group(2).startswith("(bad)"):
                ins[int(m.group(1), 16)] = re.sub(r"\s+#.*$", "", m.group(2).strip())
                order.append(int(m.group(1), 16))
        fake = {}
        imports = subprocess.run(["objdump", "-p", exe], capture_output=True, text=True).stdout
        for m in re.finditer(r"^\s+([0-9a-f]{8})\s+<none>\s+[0-9a-f]{4}\s+(\S+)", imports, re.M):
            slot = IMAGE_BASE + int(m.group(1), 16)
            e.w32(slot, FAKE_IAT + (slot & 0xFFFFF))
            fake[FAKE_IAT + (slot & 0xFFFFF)] = m.group(2)
        return e.pages, ins, dict(zip(order, order[1:])), fake

    # memory and registers
    def page(self, a):
        return self.pages.setdefault(a >> 12, bytearray(4096))

    def write(self, a, data):
        for i, v in enumerate(data):
            self.page(a + i)[(a + i) & 0xFFF] = v

    def read(self, a, n):
        return bytes(self.page(a + i)[(a + i) & 0xFFF] for i in range(n))

    def r32(self, a):
        return struct.unpack("<I", self.read(a, 4))[0]

    def w32(self, a, v):
        self.write(a, struct.pack("<I", v & 0xFFFFFFFF))

    def reg(self, name, value=None):
        if name in self.r:
            if value is None:
                return self.r[name]
            self.r[name] = value & 0xFFFFFFFF
        elif name in SUB8:
            full, shift = SUB8[name]
            if value is None:
                return self.r[full] >> shift & 0xFF
            self.r[full] = self.r[full] & ~(0xFF << shift) | (value & 0xFF) << shift
        else:
            full = SUB16[name]
            if value is None:
                return self.r[full] & 0xFFFF
            self.r[full] = self.r[full] & 0xFFFF0000 | value & 0xFFFF

    def ea(self, expr):
        total = 0
        for sign, term in re.findall(r"([+-]?)([^+-]+)", expr.replace(" ", "")):
            if "eiz" in term:
                continue
            if "*" in term:
                left, right = term.split("*")
                value = self.reg(left) * int(right, 0)
            else:
                value = self.r[term] if term in self.r else int(term, 0)
            total += -value if sign == "-" else value
        return total & 0xFFFFFFFF

    def operand(self, op):
        m = re.match(r"(BYTE|WORD|DWORD) PTR (?:\w+:)?\[?([^\]]*)\]?$", op)
        if m:
            return "mem", {"BYTE": 1, "WORD": 2, "DWORD": 4}[m.group(1)], \
                self.ea(m.group(2).replace("ds:", ""))
        if op.startswith("ds:"):
            return "mem", 4, int(op[3:], 16)
        if op in self.r or op in SUB8 or op in SUB16:
            return "reg", 4 if op in self.r else 1 if op in SUB8 else 2, op
        return "imm", 4, int(op, 0) & 0xFFFFFFFF

    def get(self, o, size=None):
        kind, width, where = o
        if kind == "reg":
            return self.reg(where)
        if kind == "imm":
            return where
        return int.from_bytes(self.read(where, size or width), "little")

    def put(self, o, value):
        kind, width, where = o
        if kind == "reg":
            self.reg(where, value)
        else:
            self.write(where, (value & ((1 << 8 * width) - 1)).to_bytes(width, "little"))

    def flags(self, res, size, a=None, b=None, op=None):
        bits = 8 * size
        mask = (1 << bits) - 1
        self.zf, self.sf = res & mask == 0, bool(res >> bits - 1 & 1)
        if op == "sub":
            self.cf = (a & mask) < (b & mask)
            self.of = (a >> bits - 1 & 1) != (b >> bits - 1 & 1) and \
                (res >> bits - 1 & 1) != (a >> bits - 1 & 1)
        elif op == "add":
            self.cf = (a & mask) + (b & mask) > mask
            self.of = (a >> bits - 1 & 1) == (b >> bits - 1 & 1) and \
                (res >> bits - 1 & 1) != (a >> bits - 1 & 1)
        else:
            self.cf = self.of = False
        return res & mask

    def cond(self, cc):
        return {"e": self.zf, "z": self.zf, "ne": not self.zf, "nz": not self.zf,
                "g": not self.zf and self.sf == self.of, "ge": self.sf == self.of,
                "l": self.sf != self.of, "le": self.zf or self.sf != self.of,
                "a": not self.cf and not self.zf, "ae": not self.cf, "nb": not self.cf,
                "b": self.cf, "c": self.cf, "be": self.cf or self.zf, "s": self.sf,
                "ns": not self.sf}[cc]

    # calls
    def push(self, v):
        self.r["esp"] = self.r["esp"] - 4 & 0xFFFFFFFF
        self.w32(self.r["esp"], v)

    def pop(self):
        v = self.r32(self.r["esp"])
        self.r["esp"] = self.r["esp"] + 4 & 0xFFFFFFFF
        return v

    def arg(self, i):
        return self.r32(self.r["esp"] + 4 + 4 * i)

    def stub(self, target, ret):
        """Run an import or stubbed function; stdcall callees pop what MinGW re-reserves."""
        self.push(ret)
        fn = self.stubs.get(target) or self.stubs.get(self.fake.get(target))
        if fn is None:
            raise Stop(f"unhandled dependency {self.fake.get(target, hex(target))}")
        self.r["eax"] = fn(self) or 0
        self.pop()
        at = ret
        for _ in range(4):
            body = self.ins.get(at, "")
            m = re.match(r"sub\s+esp,(0x[0-9a-f]+|\d+)$", body)
            if m:
                self.r["esp"] = self.r["esp"] + int(m.group(1), 0) & 0xFFFFFFFF
                break
            if "esp" in body or body.startswith(("push", "pop", "call", "ret", "j")):
                break
            at = self.nxt.get(at)
        return ret

    def run(self, entry, *args):
        self.r = dict.fromkeys(REGS, 0)
        self.r["esp"] = self.r["ebp"] = 0x00F00000
        for a in reversed(args):
            self.push(a)
        self.push(0xDEADBEEF)
        pc, steps = entry, 0
        while pc != 0xDEADBEEF:
            steps += 1
            if steps > 2_000_000:
                raise Stop("step limit")
            if pc in self.fake or pc in self.stubs:          # jumped into an import thunk
                pc = self.stub(pc, self.pop())
                continue
            body = self.ins.get(pc)
            if body is None:
                raise Stop(f"no instruction at 0x{pc:x}")
            pc = self.step(body.removeprefix("lock "), pc, self.nxt[pc])
        return self.r["eax"]

    def step(self, body, pc, nxt):
        mn, _, rest = body.partition(" ")
        ops = [o.strip() for o in re.split(r",(?![^\[]*\])", rest)] if rest.strip() else []
        if mn in ("nop", "xchg") and (not ops or ops[0] == ops[-1]):
            return nxt
        if body.startswith(("repz ret", "rep ret")):
            return self.pop()
        if body.startswith("rep stos"):
            for i in range(self.r["ecx"]):
                self.w32(self.r["edi"] + 4 * i, self.r["eax"])
            self.r["edi"] += 4 * self.r["ecx"]
            self.r["ecx"] = 0
            return nxt
        if mn == "mov":
            d = self.operand(ops[0])
            self.put(d, self.get(self.operand(ops[1]), d[1]))
        elif mn in ("movzx", "movsx"):
            s = self.operand(ops[1])
            v = self.get(s)
            if mn == "movsx" and v >> 8 * s[1] - 1:
                v -= 1 << 8 * s[1]
            self.put(self.operand(ops[0]), v)
        elif mn == "lea":
            self.reg(ops[0], self.ea(re.search(r"\[(.*)\]", ops[1]).group(1)))
        elif mn in ("add", "sub", "cmp", "and", "or", "xor", "test", "adc", "sbb"):
            d = self.operand(ops[0])
            a, b = self.get(d), self.get(self.operand(ops[1]), d[1])
            carry = 1 if self.cf and mn in ("adc", "sbb") else 0
            if mn in ("sub", "cmp", "sbb"):
                res = self.flags(a - b - carry, d[1], a, b + carry, "sub")
            elif mn in ("add", "adc"):
                res = self.flags(a + b + carry, d[1], a, b + carry, "add")
            else:
                res = self.flags({"and": a & b, "test": a & b, "or": a | b, "xor": a ^ b}[mn],
                                 d[1])
            if mn not in ("cmp", "test"):
                self.put(d, res)
        elif mn in ("inc", "dec", "neg", "not"):
            d = self.operand(ops[0])
            a, carry = self.get(d), self.cf
            res = {"inc": a + 1, "dec": a - 1, "neg": -a, "not": ~a}[mn]
            if mn != "not":
                res = self.flags(res, d[1], *((0, a, "sub") if mn == "neg" else
                                              (a, 1, "add" if mn == "inc" else "sub")))
                if mn != "neg":
                    self.cf = carry
            self.put(d, res)
        elif mn in ("shl", "sal", "shr", "sar"):
            d = self.operand(ops[0])
            n = self.get(self.operand(ops[1])) & 31 if len(ops) > 1 else 1
            a = self.get(d)
            if mn == "sar" and a >> 8 * d[1] - 1:
                a -= 1 << 8 * d[1]
            self.put(d, self.flags(a << n if mn in ("shl", "sal") else a >> n, d[1]))
        elif mn in ("imul", "mul") and len(ops) == 1:
            a, b = self.r["eax"], self.get(self.operand(ops[0]))
            if mn == "imul":
                a, b = (x - (1 << 32) if x >> 31 else x for x in (a, b))
            res = a * b & (1 << 64) - 1
            self.r["eax"], self.r["edx"] = res & 0xFFFFFFFF, res >> 32
        elif mn == "imul":
            a, b = (self.get(self.operand(o)) for o in ops[-2:])
            a, b = (x - (1 << 32) if x >> 31 else x for x in (a, b))
            self.reg(ops[0], a * b)
        elif mn == "cdq":
            self.r["edx"] = 0xFFFFFFFF if self.r["eax"] >> 31 else 0
        elif mn in ("idiv", "div"):
            d = self.get(self.operand(ops[0]))
            num = self.r["edx"] << 32 | self.r["eax"]
            if mn == "idiv":
                num -= (1 << 64) if num >> 63 else 0
                d -= (1 << 32) if d >> 31 else 0
                q = int(num / d)
            else:
                q = num // d
            self.r["eax"], self.r["edx"] = q & 0xFFFFFFFF, num - q * d & 0xFFFFFFFF
        elif mn.startswith("set"):
            self.put(self.operand(ops[0]), int(self.cond(mn[3:])))
        elif mn.startswith("cmov"):
            if self.cond(mn[4:]):
                self.put(self.operand(ops[0]), self.get(self.operand(ops[1])))
        elif mn == "push":
            self.push(self.get(self.operand(ops[0])))
        elif mn == "pop":
            self.put(self.operand(ops[0]), self.pop())
        elif mn == "ret":
            ret = self.pop()
            self.r["esp"] = self.r["esp"] + (int(ops[0], 0) if ops else 0) & 0xFFFFFFFF
            return ret
        elif mn == "jmp":
            o = self.operand(ops[0])
            return o[2] if o[0] == "imm" else self.get(o)
        elif mn.startswith("j"):
            return int(ops[0], 0) if self.cond(mn[1:]) else nxt
        elif mn == "call":
            o = self.operand(ops[0])
            target = o[2] if o[0] == "imm" else self.get(o)
            if target in self.fake or target in self.stubs:
                return self.stub(target, nxt)
            self.push(nxt)
            return target
        else:
            raise Stop(f"unsupported {body} at 0x{pc:x}")
        return nxt


COLOURS = {"_ZNK6QColor3redEv": 1, "_ZNK6QColor5greenEv": 2, "_ZNK6QColor4blueEv": 3}


class RDCfg:
    """RDCfg's builders for one model, with the reports they send recorded."""

    def __init__(self, exe: str, model: str):
        self.e = e = Emu(exe)
        name = 0x00E00000                          # a QArrayData with the model name
        e.write(name, struct.pack("<iIII", 1, len(model), len(model) + 1, 0x10))
        e.write(name + 0x10, model.encode("utf-16-le") + b"\0\0")
        self.sent: list[bytes] = []

        def compare(em):                           # QString::compare_helper(QChar*, n, char*)
            text = em.read(em.arg(0), 2 * em.arg(1)).decode("utf-16-le")
            end = em.arg(2)
            raw = bytearray()
            while (c := em.read(end + len(raw), 1)[0]):
                raw.append(c)
            return 0 if text == raw.decode("latin1") else 1

        def colour(index):                         # QColor::red/green/blue, thiscall
            return lambda em: int.from_bytes(em.read(em.r["ecx"] + 4 + 2 * index, 2),
                                             "little") >> 8

        def memcpy(em):
            em.write(em.arg(0), em.read(em.arg(1), em.arg(2)))
            return em.arg(0)

        def send(em):
            self.sent.append(em.read(em.arg(1), em.arg(2)))
            return em.arg(2)

        e.stubs[GET_MODEL] = lambda em: em.w32(em.arg(0), name) or em.arg(0)
        # These calls only log labels, release Qt objects, wait, or build an
        # unused host-side macro pathname. They never supply HID buffer data.
        noop_imports = {"Sleep", "_ZN10QArrayData10deallocateEPS_jj",
                        "_ZNK14QMessageLogger5debugEPKcz", "_ZN7QString15fromUtf8_helperEPKci",
                        "_ZN7QString6appendERKS_",
                        "_ZN14QStandardPaths16writableLocationENS_16StandardLocationE",
                        "_ZN4QDirC1ERK7QString", "_ZN4QDir4cdUpEv", "_ZNK4QDir4pathEv",
                        "_ZN4QDirD1Ev"}
        for target, imported in e.fake.items():
            if "compare_helper" in imported and "QString" in imported:
                e.stubs[target] = compare
            elif imported == "hid_send_feature_report":
                e.stubs[target] = send
            elif imported in COLOURS:
                e.stubs[target] = colour(COLOURS[imported])
            elif imported == "memcpy":
                e.stubs[target] = memcpy
            elif imported == "strlen":
                def strlen(em):
                    length = 0
                    while em.read(em.arg(0) + length, 1) != b"\0":
                        length += 1
                    return length
                e.stubs[target] = strlen
            elif imported in noop_imports:
                e.stubs[target] = lambda em: 0
        e.w32(0x4F9B78, 1)                         # config-collection handle: opened

    def reports(self, entry, *args):
        self.sent.clear()
        self.e.run(entry, *args)
        return list(self.sent)

    def load_profile(self, p: int, kv: dict) -> None:
        """DefaultProfile.prof values into RDCfg's profile p (offsets from its .prof loader)."""
        e, base = self.e, PROFILE + PSTRIDE * p
        e.write(base, bytes((int(kv["pollrate"]), int(kv["dpi"]), int(kv.get("LedMode", 0)))))
        e.write(base + 0x57, bytes((int(kv.get("scrollspeed", 0)),)))
        for i in range(5):
            if f"DPI_INFO_{i}_x" in kv:
                e.write(base + 4 + 0x10 * i, struct.pack(
                    "<4I", int(kv.get(f"DPI_INFO_{i}_used", 1)), 1, int(kv[f"DPI_INFO_{i}_x"]),
                    int(kv[f"DPI_INFO_{i}_y"])))
        for m in range(9):
            key = f"LedMode\\LED_MODE_{m}_"
            if key + "RGB" in kv:
                at = LED_MODES + PSTRIDE * p + 0x24 * m
                r, g, b = qcolor(kv[key + "RGB"])
                e.write(at, struct.pack("<iHHHHH", 1, 0xFFFF, r * 0x101, g * 0x101, b * 0x101, 0))
                e.write(at + 0x1C, struct.pack("<II", int(kv[key + "bright"]),
                                               int(kv[key + "breath"])))
        for s in range(42):
            if f"BUTTON_INFO_{s}_Fun" in kv:
                at = base + 0x60 + 0xD8 * s
                e.write(at, struct.pack("<III", int(kv[f"BUTTON_INFO_{s}_Fun"]),
                                        int(kv.get(f"BUTTON_INFO_{s}_LoopNumber", 0)),
                                        int(kv.get(f"BUTTON_INFO_{s}_KeyNumber", 0))))
                e.write(at + 0xC9, bytes((int(kv.get(f"BUTTON_INFO_{s}_Res1", 0)),)))


def qcolor(variant: str) -> tuple[int, int, int]:
    r"""@Variant(\0\0\0\x43\x1\xff\xff\xff\xff\0\0\0\0\0\0) -> (r, g, b)."""
    raw = bytearray()
    body, i = variant[len("@Variant("):-1], 0
    while i < len(body):
        if body.startswith("\\x", i):
            m = re.match(r"[0-9a-fA-F]{1,2}", body[i + 2:])
            raw.append(int(m.group(), 16))
            i += 2 + len(m.group())
        elif body[i] == "\\":
            raw.append(0 if body[i + 1] == "0" else ord(body[i + 1]))
            i += 2
        else:
            raw.append(ord(body[i]))
            i += 1
    _, _, r, g, b = struct.unpack(">BHHHH", bytes(raw[4:13]))
    return r >> 8, g >> 8, b >> 8


def ini(path) -> dict:
    text = Path(path).read_text(encoding="latin1").replace("\r", "")
    return dict(re.findall(r"^([^=\[\n]+)=(.*)$", text, re.M))


def models(exe, profiles_dir, list_ini):
    kv = ini(list_ini)
    out = {}
    for i in range(int(kv["Count"])):
        name = kv[f"PRODUCT_NAME_{i}"]
        rd = RDCfg(exe, name)
        entry = {"index": i, "vid": f"{int(kv[f'VID_{i}']):04x}", "pid": f"{int(kv[f'PID_{i}']):04x}",
                 "bcd": [int(kv[f"VER_MIN_{i}"]), int(kv[f"VER_MAX_{i}"])],
                 "led_type": rd.e.run(LED_TYPE), "sensor": rd.e.run(SENSOR)}
        calls = []
        rd.e.stubs[WRITE_BUTTON] = lambda em: calls.append(("W", em.arg(0), em.arg(1), em.arg(2)))
        rd.e.stubs[WRITE_FIXED] = lambda em: calls.append(("F", em.arg(0), em.arg(1), em.arg(2)))
        rd.e.run(WRITE_BUTTONS)                    # every profile; keep profile 0's calls
        del rd.e.stubs[WRITE_BUTTON], rd.e.stubs[WRITE_FIXED]
        calls = [(kind, slot, arg) for kind, p, slot, arg in calls if p == 0]
        prof = Path(profiles_dir) / name / "Profile" / "DefaultProfile.prof"
        if prof.exists():
            defaults = ini(prof)
            rd.load_profile(0, defaults)
            buttons = []
            for kind, slot, arg in calls:
                report = rd.reports(WRITE_BUTTON if kind == "W" else WRITE_FIXED, 0, slot, arg)[0]
                address = report[2] | report[3] << 8
                buttons.append({"slot": slot, "record": (address - 0x82) // 4,
                                "bytes": report[8:12].hex()})
            entry["buttons"] = buttons
            entry["dpi_reports"] = [r.hex() for r in rd.reports(WRITE_DPI, 0, 0)]
            for p in range(1, 5):
                rd.load_profile(p, defaults)
            entry["led_reports"] = [r.hex() for r in rd.reports(WRITE_LED)]
            entry["polling_reports"] = [r.hex() for r in rd.reports(WRITE_POLLING, 1)]
        else:
            entry["slots"] = [[slot, arg] for _, slot, arg in calls]
        out[name] = entry
    return out


def sensors(exe):
    out = {}
    for sensor, (low, high) in SENSOR_RANGE.items():
        rd = RDCfg(exe, SENSOR_MODEL[sensor])
        rows = []
        for v in range(low, high + 1):
            dpi = rd.e.run(INDEX_TO_DPI, v, SENSOR_IDS[sensor])
            rd.e.write(PROFILE + 4, struct.pack("<4I", 1, 1, v, v))
            record = rd.reports(WRITE_DPI, 0, 0)[0][8:13]
            rows.append([v, dpi, record[1:3].hex(), record[3:5].hex()])
        out[sensor] = rows
    return out


WRITE_SCROLL, WRITE_LIFT, WRITE_MACRO, MACRO_LOOKUP = 0x458580, 0x458E20, 0x45A9F0, 0x45C1C0
EFFECTS = ("breathing", "rainbow", "full lighted", "wave", "go without trace", "reactive",
           "flash", "off", "7 colour breathing")


def button_record(exe, model, fun, res1=0, loop=0, keynum=0, slot=None):
    """0x45d280 for profile 0, .prof slot 6 (record 6 on most models) set to ``fun``.
    ``slot`` stands in for the macro-name lookup 0x45c1c0 (the assigned macro slot)."""
    rd = RDCfg(exe, model)
    at = PROFILE + 0x60 + 0xD8 * 6
    rd.e.write(at, struct.pack("<III", fun, loop, keynum))
    rd.e.write(at + 0xC9, bytes((res1,)))
    if slot is not None:
        rd.e.stubs[MACRO_LOOKUP] = lambda em: slot
    return rd.reports(WRITE_BUTTON, 0, 6, 6)[0].hex()


def lighting(exe, model, effect, rgb=(0x12, 0x34, 0x56), bright=3, breath=6):
    """0x457a20 with every profile set to ``effect`` (others get distinct values)."""
    rd = RDCfg(exe, model)
    for p in range(5):
        rd.e.write(PROFILE + PSTRIDE * p + 2, bytes((effect,)))
        for m in range(9):
            at = LED_MODES + PSTRIDE * p + 0x24 * m
            r, g, b = rgb if m == effect else (0x11 * m, 0x22, 0x33)
            rd.e.write(at, struct.pack("<iHHHHH", 1, 0xFFFF, r * 0x101, g * 0x101, b * 0x101, 0))
            rd.e.write(at + 0x1C, struct.pack("<II", bright if m == effect else 1,
                                               breath if m == effect else 2))
    return [r.hex() for r in rd.reports(WRITE_LED)]


def macro(exe, steps, slot):
    """0x45a9f0 on a macro of ``steps`` ([type, lo, hi] each) assigned to ``slot``."""
    rd = RDCfg(exe, "IMPACT")
    at = 0x00D00000
    rd.e.write(at + 0xC, struct.pack("<I", len(steps)))
    rd.e.write(at + 0x10, b"".join(bytes(s) for s in steps))
    rd.e.write(at + 0xD0, bytes((slot,)))
    return [(len(r), r.hex()) for r in rd.reports(WRITE_MACRO, at, 0)]


def vectors(exe):
    """Reference traces behind tests/test_driver_holtek_redragon.py."""
    out = {"buttons": {}, "sniper": {}, "lighting": {}, "macros": {}}
    b = out["buttons"]
    for name, kw in {"macro count 3, slot 2": dict(fun=200, loop=3, slot=2),
                     "macro hold, slot 2": dict(fun=200, res1=1, loop=3, slot=2),
                     "macro toggle, slot 2": dict(fun=200, res1=2, loop=3, slot=2),
                     "macro count 300, slot 5": dict(fun=200, loop=300, slot=5),
                     "gun count 1, slot 1": dict(fun=0x1FE, loop=1, slot=1),
                     "gun hold, slot 4": dict(fun=0x1FE, res1=1, loop=1, slot=4),
                     "fire factory": dict(fun=0xC),
                     "fire right x5, 40 ms": dict(fun=0xC, res1=0x82, loop=5, keynum=40),
                     "fire middle x2, 250 ms": dict(fun=0xC, res1=0x84, loop=2, keynum=250),
                     "fire key a x7, 15 ms": dict(fun=0xC, res1=0x04, loop=7, keynum=15),
                     "led switch": dict(fun=0x36), "rate +": dict(fun=0x32),
                     "rate -": dict(fun=0x33), "function 0x0d": dict(fun=0xD)}.items():
        b[name] = button_record(exe, "IMPACT", **kw)
    for fun in range(0x11, 0x2F):
        b["function 0x%02x" % fun] = button_record(exe, "IMPACT", fun)
    b["led switch, 2928"] = button_record(exe, "2928", 0x36)
    sniper_range = {3325: (1, 10), 3327: (1, 10), 3360: (1, 10), 3389: (2, 20), 3399: (0, 19),
                    3395: (0, 19)}                      # 0x4860b0
    for sensor, (low, high) in sniper_range.items():
        model = SENSOR_MODEL[sensor]
        rd = RDCfg(exe, model)
        out["sniper"][sensor] = [[v, rd.e.run(INDEX_TO_DPI, v, SENSOR_IDS[sensor]),
                                  button_record(exe, model, 0x37, res1=v)] for v in (low, high)]
    for model in ("IMPACT", "INVADER", "PERDITION", "2928"):
        out["lighting"][model] = {EFFECTS[m]: lighting(exe, model, m) for m in range(9)}
    steps = {"keys with pauses": [(0x84, 4, 0), (6, 3, 0), (0x04, 4, 0), (6, 5, 0)],
             "keys": [(0x84, 4, 0), (0x04, 4, 0)],
             "five steps": [(0x84, 4, 0), (0x04, 4, 0), (0x81, 1, 0), (0x01, 1, 0), (2, 0xFB, 3)],
             "four steps": [(0x84, 5, 0), (0x04, 5, 0), (0x84, 6, 0), (0x04, 6, 0)],
             "nine steps": [(0x84 if i % 2 == 0 else 0x04, 5 + i // 2, 0) for i in range(9)],
             "long pause": [(0x84, 0x2C, 0), (6, 0x2C, 1), (0x04, 0x2C, 0)]}
    for (name, s), slot in zip(steps.items(), (0, 1, 2, 3, 19, 4)):
        out["macros"][name] = {"slot": slot, "steps": [bytes(x).hex() for x in s],
                               "reports": macro(exe, s, slot)}
    rd = RDCfg(exe, "IMPACT")
    for p, v in enumerate((1, 5, 10, 15, 20)):
        rd.e.write(PROFILE + PSTRIDE * p + 0x57, bytes((v,)))
    out["scroll 1/5/10/15/20"] = [(len(r), r.hex()) for r in rd.reports(WRITE_SCROLL)]
    out["lift"] = {m: {v: [r.hex() for r in RDCfg(exe, m).reports(WRITE_LIFT, v)]
                       for v in (0, 1, 2)} for m in ("2903 3399", "2903 3395", "IMPACT")}
    # Additional source execution coverage, with explicit entry and user input.
    out["controls"] = {"session begin": {"entry": "0x4578d0", "args": [0]},
                       "session end": {"entry": "0x4578d0", "args": [1]},
                       "commit all": {"entry": "0x459c90", "args": []}}
    for case in out["controls"].values():
        case["reports"] = [r.hex() for r in RDCfg(exe, "IMPACT").reports(int(case["entry"], 16), *case["args"])]
    rd = RDCfg(exe, "IMPACT")
    rd.e.write(0x4ee1e0, bytes((3,)))
    out["controls"]["active profile 4"] = {"entry": "0x459160", "args": [0],
        "memory": {"0x4ee1e0": "03"}, "reports": [r.hex() for r in rd.reports(0x459160, 0)]}
    out["dpi boundaries"] = {}
    for sensor in (3325, 3327, 3360, 3389, 3399, 3395):
        low, high = SENSOR_RANGE[sensor]
        model = "IMPACT" if sensor == 3327 else SENSOR_MODEL[sensor]
        if sensor == 3327:
            high = 92  # represented IMPACT range from 0x437960; MAMMOTH is broader
        indices = [low, low + 1, (low + high) // 2, high - 1, high]
        rd = RDCfg(exe, model)
        values = []
        for i, v in enumerate(indices):
            rd.e.write(PROFILE + 4 + 16 * i, struct.pack("<4I", 1, 1, v, v))
            values.append(rd.e.run(INDEX_TO_DPI, v, SENSOR_IDS[sensor]))
        out["dpi boundaries"][sensor] = {"entry": "0x4587c0", "model": model,
            "args": [0, 0], "indices": indices, "values": values,
            "reports": [r.hex() for r in rd.reports(WRITE_DPI, 0, 0)]}
    return out


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "models" and len(sys.argv) == 5:
        json.dump(models(*sys.argv[2:]), sys.stdout, indent=1)
    elif len(sys.argv) == 3 and sys.argv[1] == "sensors":
        json.dump(sensors(sys.argv[2]), sys.stdout)
    elif len(sys.argv) == 3 and sys.argv[1] == "vectors":
        json.dump(vectors(sys.argv[2]), sys.stdout, indent=1)
    else:
        sys.exit(__doc__)
