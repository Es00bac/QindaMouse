"""HID usage names (Keyboard/Keypad page 0x07, Consumer page 0x0C).

Names follow the USB HID Usage Tables; they are what the UI and CLI show.
"""
from __future__ import annotations

_LETTERS = {0x04 + i: chr(ord("A") + i) for i in range(26)}
_DIGITS = {0x1E + i: str((i + 1) % 10) for i in range(10)}
_F1_F12 = {0x3A + i: f"F{i + 1}" for i in range(12)}
_F13_F24 = {0x68 + i: f"F{i + 13}" for i in range(12)}

KEY_NAMES: dict[int, str] = {
    **_LETTERS, **_DIGITS, **_F1_F12, **_F13_F24,
    0x28: "Enter", 0x29: "Esc", 0x2A: "Backspace", 0x2B: "Tab", 0x2C: "Space",
    0x2D: "-", 0x2E: "=", 0x2F: "[", 0x30: "]", 0x31: "\\", 0x32: "#",
    0x33: ";", 0x34: "'", 0x35: "`", 0x36: ",", 0x37: ".", 0x38: "/",
    0x39: "Caps Lock", 0x46: "Print Screen", 0x47: "Scroll Lock", 0x48: "Pause",
    0x49: "Insert", 0x4A: "Home", 0x4B: "Page Up", 0x4C: "Delete", 0x4D: "End",
    0x4E: "Page Down", 0x4F: "Right", 0x50: "Left", 0x51: "Down", 0x52: "Up",
    0x53: "Num Lock", 0x54: "Num /", 0x55: "Num *", 0x56: "Num -", 0x57: "Num +",
    0x58: "Num Enter", 0x59: "Num 1", 0x5A: "Num 2", 0x5B: "Num 3", 0x5C: "Num 4",
    0x5D: "Num 5", 0x5E: "Num 6", 0x5F: "Num 7", 0x60: "Num 8", 0x61: "Num 9",
    0x62: "Num 0", 0x63: "Num .", 0x64: "Non-US \\", 0x65: "Menu", 0x67: "Num =",
    0x7F: "Mute", 0x80: "Volume Up", 0x81: "Volume Down",
    0xE0: "Left Ctrl", 0xE1: "Left Shift", 0xE2: "Left Alt", 0xE3: "Left Super",
    0xE4: "Right Ctrl", 0xE5: "Right Shift", 0xE6: "Right Alt", 0xE7: "Right Super",
}

CONSUMER_NAMES: dict[int, str] = {
    0x00B5: "Next Track", 0x00B6: "Previous Track", 0x00B7: "Stop",
    0x00CD: "Play/Pause", 0x00E2: "Mute", 0x00E9: "Volume Up", 0x00EA: "Volume Down",
    0x0183: "Media Player", 0x018A: "Mail", 0x0192: "Calculator", 0x0194: "File Browser",
    0x0221: "Search", 0x0223: "Browser Home", 0x0224: "Browser Back",
    0x0225: "Browser Forward", 0x0226: "Browser Stop", 0x0227: "Browser Refresh",
    0x022A: "Bookmarks", 0x006F: "Brightness Up", 0x0070: "Brightness Down",
}

MODIFIER_USAGES = range(0xE0, 0xE8)


def key_name(usage: int) -> str:
    return KEY_NAMES.get(usage, f"Key 0x{usage:02X}")


def consumer_name(usage: int) -> str:
    return CONSUMER_NAMES.get(usage, f"Media 0x{usage:03X}")


def usage_for(name: str) -> int | None:
    """Reverse lookup, case-insensitive (``"a"`` -> 0x04)."""
    folded = name.strip().casefold()
    for usage, label in KEY_NAMES.items():
        if label.casefold() == folded:
            return usage
    return None
