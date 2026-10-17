"""Device spec registry and hidraw discovery."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from .driver import HidNode
from .model import DeviceSpec, SpecError, spec_from_dict

DEVICES_DIR = Path(__file__).resolve().parent / "devices"


@lru_cache(maxsize=None)
def load_specs(directory: Path = DEVICES_DIR) -> dict[str, DeviceSpec]:
    specs: dict[str, DeviceSpec] = {}
    for path in sorted(directory.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise SpecError(f"{path.name}: {exc}") from None
        spec = spec_from_dict(data)
        if spec.id != path.stem:
            raise SpecError(f"{path.name}: id {spec.id!r} does not match the file name")
        specs[spec.id] = spec
    return specs


def spec(device_id: str) -> DeviceSpec:
    try:
        return load_specs()[device_id]
    except KeyError:
        raise SpecError(f"unknown device {device_id!r}") from None


def enumerate_nodes() -> list[HidNode]:
    """Every hidraw interface hidapi can see (empty if hidapi is missing)."""
    try:
        import hid
    except ImportError:
        return []
    nodes = []
    for d in hid.enumerate():
        nodes.append(HidNode(
            path=d["path"], vid=d["vendor_id"], pid=d["product_id"],
            interface=d.get("interface_number"),
            usage_page=d.get("usage_page") or None, usage=d.get("usage") or None,
            product=d.get("product_string") or "",
            manufacturer=d.get("manufacturer_string") or "",
            serial=d.get("serial_number") or ""))
    return nodes


def match(nodes: list[HidNode] | None = None,
          specs: dict[str, DeviceSpec] | None = None) -> list[tuple[DeviceSpec, HidNode]]:
    """Pair connected nodes with specs: one entry per (device, config interface).

    A spec's ``usb`` entries name the configuration interface; when several
    nodes of one physical mouse match, the first match in ``usb`` order wins.
    """
    nodes = enumerate_nodes() if nodes is None else nodes
    specs = load_specs() if specs is None else specs
    found: list[tuple[DeviceSpec, HidNode]] = []
    claimed: set[tuple[str, int, int, str]] = set()
    for s in specs.values():
        for want in s.usb:
            for node in nodes:
                key = (s.id, node.vid, node.pid, node.serial)
                if key in claimed or not want.matches(node):
                    continue
                claimed.add(key)
                found.append((s, node))
    return found
