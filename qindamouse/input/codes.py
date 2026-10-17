"""Input event codes, and how HID usages and text become them.

Every number here is taken from this machine's kernel uapi headers:
``/usr/include/linux/input-event-codes.h`` (event types, SYN/KEY/BTN/REL/MSC/
REP codes and their ``*_MAX`` limits) and ``/usr/include/linux/input.h``
(``FF_MAX``, ``BUS_VIRTUAL``). ``tests/test_input_service.py`` re-reads the
headers when they are installed and fails if a value here disagrees.

The HID-to-key tables pair a USB HID usage with the key code of the same
name: the usage names come from the USB HID Usage Tables (Keyboard/Keypad
page 0x07, Consumer page 0x0C); the key names and the "AC"/"AL" comments
that tie consumer usages to them come from ``input-event-codes.h`` ("most of
the keys/buttons are modeled after USB HUT 1.12"). Where the names differ the
entry says why.
"""
from __future__ import annotations

# --- event types and limits (input-event-codes.h, input.h) ---------------------
EV_SYN, EV_KEY, EV_REL, EV_ABS, EV_MSC, EV_SW = 0x00, 0x01, 0x02, 0x03, 0x04, 0x05
EV_LED, EV_SND, EV_REP, EV_FF, EV_PWR, EV_FF_STATUS = 0x11, 0x12, 0x14, 0x15, 0x16, 0x17
EV_MAX = 0x1F

SYN_REPORT, SYN_CONFIG, SYN_MT_REPORT, SYN_DROPPED = 0, 1, 2, 3

KEY_MAX, REL_MAX, ABS_MAX, MSC_MAX = 0x2FF, 0x0F, 0x3F, 0x07
LED_MAX, SND_MAX, SW_MAX, FF_MAX = 0x0F, 0x07, 0x11, 0x7F
INPUT_PROP_MAX, REP_MAX = 0x1F, 0x01

# Highest code per event type, for sizing EVIOCGBIT buffers.
TYPE_MAX = {EV_SYN: 0x0F, EV_KEY: KEY_MAX, EV_REL: REL_MAX, EV_ABS: ABS_MAX,
            EV_MSC: MSC_MAX, EV_SW: SW_MAX, EV_LED: LED_MAX, EV_SND: SND_MAX,
            EV_REP: REP_MAX, EV_FF: FF_MAX}

REL_X, REL_Y, REL_HWHEEL, REL_WHEEL = 0x00, 0x01, 0x06, 0x08
REL_WHEEL_HI_RES, REL_HWHEEL_HI_RES = 0x0B, 0x0C
MSC_SCAN = 0x04
REP_DELAY, REP_PERIOD = 0x00, 0x01
BUS_USB, BUS_BLUETOOTH, BUS_VIRTUAL = 0x03, 0x05, 0x06

BTN_LEFT, BTN_RIGHT, BTN_MIDDLE = 0x110, 0x111, 0x112
BTN_SIDE, BTN_EXTRA, BTN_FORWARD, BTN_BACK, BTN_TASK = 0x113, 0x114, 0x115, 0x116, 0x117

# KEY_* values used below, by their header names (KEY_A is 30, ...).
KEY: dict[str, int] = {
    "ESC": 1, "1": 2, "2": 3, "3": 4, "4": 5, "5": 6, "6": 7, "7": 8, "8": 9, "9": 10,
    "0": 11, "MINUS": 12, "EQUAL": 13, "BACKSPACE": 14, "TAB": 15,
    "Q": 16, "W": 17, "E": 18, "R": 19, "T": 20, "Y": 21, "U": 22, "I": 23, "O": 24,
    "P": 25, "LEFTBRACE": 26, "RIGHTBRACE": 27, "ENTER": 28, "LEFTCTRL": 29,
    "A": 30, "S": 31, "D": 32, "F": 33, "G": 34, "H": 35, "J": 36, "K": 37, "L": 38,
    "SEMICOLON": 39, "APOSTROPHE": 40, "GRAVE": 41, "LEFTSHIFT": 42, "BACKSLASH": 43,
    "Z": 44, "X": 45, "C": 46, "V": 47, "B": 48, "N": 49, "M": 50, "COMMA": 51,
    "DOT": 52, "SLASH": 53, "RIGHTSHIFT": 54, "KPASTERISK": 55, "LEFTALT": 56,
    "SPACE": 57, "CAPSLOCK": 58, "F1": 59, "F2": 60, "F3": 61, "F4": 62, "F5": 63,
    "F6": 64, "F7": 65, "F8": 66, "F9": 67, "F10": 68, "NUMLOCK": 69, "SCROLLLOCK": 70,
    "KP7": 71, "KP8": 72, "KP9": 73, "KPMINUS": 74, "KP4": 75, "KP5": 76, "KP6": 77,
    "KPPLUS": 78, "KP1": 79, "KP2": 80, "KP3": 81, "KP0": 82, "KPDOT": 83,
    "ZENKAKUHANKAKU": 85, "102ND": 86, "F11": 87, "F12": 88, "RO": 89, "KATAKANA": 90,
    "HIRAGANA": 91, "HENKAN": 92, "KATAKANAHIRAGANA": 93, "MUHENKAN": 94,
    "KPJPCOMMA": 95, "KPENTER": 96, "RIGHTCTRL": 97, "KPSLASH": 98, "SYSRQ": 99,
    "RIGHTALT": 100, "HOME": 102, "UP": 103, "PAGEUP": 104, "LEFT": 105, "RIGHT": 106,
    "END": 107, "DOWN": 108, "PAGEDOWN": 109, "INSERT": 110, "DELETE": 111,
    "MUTE": 113, "VOLUMEDOWN": 114, "VOLUMEUP": 115, "POWER": 116, "KPEQUAL": 117,
    "PAUSE": 119, "KPCOMMA": 121, "HANGEUL": 122, "HANJA": 123, "YEN": 124,
    "LEFTMETA": 125, "RIGHTMETA": 126, "COMPOSE": 127, "STOP": 128, "FIND": 136,
    "CALC": 140, "FILE": 144, "MAIL": 155, "BOOKMARKS": 156, "BACK": 158,
    "FORWARD": 159, "NEXTSONG": 163, "PLAYPAUSE": 164, "PREVIOUSSONG": 165,
    "STOPCD": 166, "CONFIG": 171, "HOMEPAGE": 172, "REFRESH": 173,
    "F13": 183, "F14": 184, "F15": 185, "F16": 186, "F17": 187, "F18": 188, "F19": 189,
    "F20": 190, "F21": 191, "F22": 192, "F23": 193, "F24": 194,
    "BRIGHTNESSDOWN": 224, "BRIGHTNESSUP": 225,
}

# --- HID Keyboard/Keypad page (0x07) -> key ------------------------------------
_LETTERS = {0x04 + i: chr(ord("A") + i) for i in range(26)}          # Keyboard a and A ...
_DIGITS = {0x1E + i: str((i + 1) % 10) for i in range(10)}            # Keyboard 1 and ! ... 0
_FKEYS = {**{0x3A + i: f"F{i + 1}" for i in range(12)},               # F1-F12
          **{0x68 + i: f"F{i + 13}" for i in range(12)}}              # F13-F24
_KEYPAD = {0x59 + i: f"KP{i + 1}" for i in range(9)}                  # Keypad 1 and End ...

HID_KEYS: dict[int, int] = {usage: KEY[name] for usage, name in {
    **_LETTERS, **_DIGITS, **_FKEYS, **_KEYPAD,
    0x28: "ENTER", 0x29: "ESC", 0x2A: "BACKSPACE",      # Return, Escape, Delete (Backspace)
    0x2B: "TAB", 0x2C: "SPACE", 0x2D: "MINUS", 0x2E: "EQUAL", 0x2F: "LEFTBRACE",
    0x30: "RIGHTBRACE", 0x31: "BACKSLASH",
    # Non-US # and ~ sits where ISO keyboards have no US backslash key; it is
    # the same key position, so it reports the backslash key code.
    0x32: "BACKSLASH",
    0x33: "SEMICOLON", 0x34: "APOSTROPHE", 0x35: "GRAVE", 0x36: "COMMA", 0x37: "DOT",
    0x38: "SLASH", 0x39: "CAPSLOCK",
    0x46: "SYSRQ",                                      # PrintScreen (the Print/SysRq key)
    0x47: "SCROLLLOCK", 0x48: "PAUSE", 0x49: "INSERT", 0x4A: "HOME", 0x4B: "PAGEUP",
    0x4C: "DELETE",                                     # Delete Forward
    0x4D: "END", 0x4E: "PAGEDOWN", 0x4F: "RIGHT", 0x50: "LEFT", 0x51: "DOWN", 0x52: "UP",
    0x53: "NUMLOCK", 0x54: "KPSLASH", 0x55: "KPASTERISK", 0x56: "KPMINUS",
    0x57: "KPPLUS", 0x58: "KPENTER", 0x62: "KP0", 0x63: "KPDOT",
    0x64: "102ND",          # Non-US \ and |: the 102nd key of ISO keyboards
    0x65: "COMPOSE",        # Application (the menu key)
    0x66: "POWER", 0x67: "KPEQUAL",
    0x7F: "MUTE", 0x80: "VOLUMEUP", 0x81: "VOLUMEDOWN", 0x85: "KPCOMMA",
    0x87: "RO", 0x88: "KATAKANAHIRAGANA", 0x89: "YEN", 0x8A: "HENKAN",     # International1-5
    0x8B: "MUHENKAN", 0x8C: "KPJPCOMMA",                                    # International6
    0x90: "HANGEUL", 0x91: "HANJA", 0x92: "KATAKANA", 0x93: "HIRAGANA",    # LANG1-4
    0x94: "ZENKAKUHANKAKU",                                                 # LANG5
    0xE0: "LEFTCTRL", 0xE1: "LEFTSHIFT", 0xE2: "LEFTALT", 0xE3: "LEFTMETA",
    0xE4: "RIGHTCTRL", 0xE5: "RIGHTSHIFT", 0xE6: "RIGHTALT", 0xE7: "RIGHTMETA",
}.items()}

# --- HID Consumer page (0x0C) -> key -------------------------------------------
# The usages qindamouse.keys offers; "AC ..."/"AL ..." are the header's comments.
CONSUMER_KEYS: dict[int, int] = {usage: KEY[name] for usage, name in {
    0x00B5: "NEXTSONG", 0x00B6: "PREVIOUSSONG", 0x00B7: "STOPCD",   # Scan Next/Previous, Stop
    0x00CD: "PLAYPAUSE", 0x00E2: "MUTE", 0x00E9: "VOLUMEUP", 0x00EA: "VOLUMEDOWN",
    0x006F: "BRIGHTNESSUP", 0x0070: "BRIGHTNESSDOWN",               # Display Brightness +/-
    0x0183: "CONFIG",       # AL Consumer Control Configuration
    0x018A: "MAIL",         # AL Email Reader
    0x0192: "CALC",         # AL Calculator
    0x0194: "FILE",         # AL Local Machine Browser
    0x0221: "FIND",         # AC Search
    0x0223: "HOMEPAGE",     # AC Home
    0x0224: "BACK", 0x0225: "FORWARD", 0x0226: "STOP", 0x0227: "REFRESH",  # AC Back...
    0x022A: "BOOKMARKS",    # AC Bookmarks
}.items()}

# Modifier bits of a key action (actions.MOD_*) and the keys they hold, in the
# order they go down; they come up in reverse.
MOD_KEYS = ((0x01, KEY["LEFTCTRL"]), (0x02, KEY["LEFTSHIFT"]), (0x04, KEY["LEFTALT"]),
            (0x08, KEY["LEFTMETA"]), (0x10, KEY["RIGHTCTRL"]), (0x20, KEY["RIGHTSHIFT"]),
            (0x40, KEY["RIGHTALT"]), (0x80, KEY["RIGHTMETA"]))

# HID buttons 1-5 report BTN_MOUSE + n - 1 (BTN_LEFT, RIGHT, MIDDLE, SIDE, EXTRA);
# desktops and browsers treat BTN_SIDE as back and BTN_EXTRA as forward.
MOUSE_BUTTONS = {"left": BTN_LEFT, "right": BTN_RIGHT, "middle": BTN_MIDDLE,
                 "back": BTN_SIDE, "forward": BTN_EXTRA}
# Macro events name mouse buttons by their HID bit (model.MacroEvent "mouse").
MOUSE_BITS = {0x01: BTN_LEFT, 0x02: BTN_RIGHT, 0x04: BTN_MIDDLE, 0x08: BTN_SIDE,
              0x10: BTN_EXTRA}
SCROLL = {"up": (REL_WHEEL, 1), "down": (REL_WHEEL, -1),
          "right": (REL_HWHEEL, 1), "left": (REL_HWHEEL, -1)}

# Codes QindaMouse may emit itself (the actions device declares all of them).
ACTION_KEYS = sorted(set(HID_KEYS.values()) | set(CONSUMER_KEYS.values()))
ACTION_BUTTONS = list(range(BTN_LEFT, BTN_TASK + 1))

# --- text --------------------------------------------------------------------------
# What a ``text`` action types: character -> (HID usage, shift), for a US
# keyboard layout. The desktop's own layout turns the keys into characters.
_US_SHIFTED = dict(zip("!@#$%^&*()", range(0x1E, 0x28)))
_US_PUNCT = {"-": (0x2D, "_"), "=": (0x2E, "+"), "[": (0x2F, "{"), "]": (0x30, "}"),
             "\\": (0x31, "|"), ";": (0x33, ":"), "'": (0x34, '"'), "`": (0x35, "~"),
             ",": (0x36, "<"), ".": (0x37, ">"), "/": (0x38, "?")}

TEXT_KEYS: dict[str, tuple[int, bool]] = {
    **{chr(ord("a") + i): (0x04 + i, False) for i in range(26)},
    **{chr(ord("A") + i): (0x04 + i, True) for i in range(26)},
    **{str((i + 1) % 10): (0x1E + i, False) for i in range(10)},
    **{c: (u, True) for c, u in _US_SHIFTED.items()},
    **{c: (u, False) for c, (u, _) in _US_PUNCT.items()},
    **{s: (u, True) for _, (u, s) in _US_PUNCT.items()},
    " ": (0x2C, False), "\n": (0x28, False), "\t": (0x2B, False),
}


def untypable(text: str) -> str:
    """The characters of ``text`` a US-layout keyboard cannot type, in order."""
    return "".join(dict.fromkeys(c for c in text if c not in TEXT_KEYS))
