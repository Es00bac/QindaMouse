"""Load the mouse illustrations as path data for QtQuick Shapes.

See docs/DESIGN.md "SVG illustrations" for the authoring rules. Each view is
a ``<g id="view-<name>" data-viewbox="x y w h">``; its children are painted
in document order. Elements:

- ``id="btn-<button>"``  a bindable button (hover, select, pulse)
- ``id="zone-<zone>"``   a lighting zone (filled with the zone's colour)
- anything else          shell; ``data-tone`` picks the theme colour
  (``body``, ``panel``, ``dark``, ``accent``, ``glass``, ``line``)
"""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

ART_DIR = Path(__file__).resolve().parent / "art"
SVG_NS = "{http://www.w3.org/2000/svg}"
TONES = ("body", "panel", "dark", "accent", "glass", "line")
SHAPES = ("path", "rect", "circle", "ellipse")
FORBIDDEN = ("use", "style", "text", "image", "script", "foreignObject",
             "symbol", "defs", "clipPath", "mask", "pattern")


class ArtError(ValueError):
    pass


@dataclass(frozen=True)
class ArtElement:
    id: str
    role: str                 # "button", "zone", "shell"
    ref: str                  # button or zone id ("" for shell)
    d: str                    # SVG path data
    tone: str = "body"
    stroke: bool = True
    overlay: bool = False  # selection surface over measured shell detail


@dataclass(frozen=True)
class ArtView:
    name: str
    box: tuple[float, float, float, float]
    elements: tuple[ArtElement, ...] = field(default_factory=tuple)
    kind: str = ""

    def ids(self, role: str) -> set[str]:
        return {e.ref for e in self.elements if e.role == role}


def _num(el, name: str, default: float = 0.0) -> float:
    value = el.get(name)
    if value is None:
        return default
    try:
        return float(value)
    except ValueError:
        raise ArtError(f"{el.get('id')}: {name}={value!r} is not a plain number") from None


def _fmt(*values: float) -> str:
    return " ".join(f"{v:.6g}" for v in values)


def shape_to_path(el) -> str:
    tag = el.tag.replace(SVG_NS, "")
    if tag == "path":
        d = (el.get("d") or "").strip()
        if not d:
            raise ArtError(f"{el.get('id')}: empty path")
        return re.sub(r"\s+", " ", d)
    if tag == "rect":
        x, y, w, h = (_num(el, n) for n in ("x", "y", "width", "height"))
        rx = _num(el, "rx", _num(el, "ry", 0.0))
        ry = _num(el, "ry", rx)
        rx, ry = min(rx, w / 2), min(ry, h / 2)
        if rx <= 0 or ry <= 0:
            return f"M {_fmt(x, y)} H {_fmt(x + w)} V {_fmt(y + h)} H {_fmt(x)} Z"
        return (f"M {_fmt(x + rx, y)} H {_fmt(x + w - rx)} "
                f"A {_fmt(rx, ry)} 0 0 1 {_fmt(x + w, y + ry)} V {_fmt(y + h - ry)} "
                f"A {_fmt(rx, ry)} 0 0 1 {_fmt(x + w - rx, y + h)} H {_fmt(x + rx)} "
                f"A {_fmt(rx, ry)} 0 0 1 {_fmt(x, y + h - ry)} V {_fmt(y + ry)} "
                f"A {_fmt(rx, ry)} 0 0 1 {_fmt(x + rx, y)} Z")
    if tag in ("circle", "ellipse"):
        cx, cy = _num(el, "cx"), _num(el, "cy")
        if tag == "circle":
            rx = ry = _num(el, "r")
        else:
            rx, ry = _num(el, "rx"), _num(el, "ry")
        if rx <= 0 or ry <= 0 or math.isnan(rx + ry):
            raise ArtError(f"{el.get('id')}: radius must be positive")
        return (f"M {_fmt(cx - rx, cy)} A {_fmt(rx, ry)} 0 1 0 {_fmt(cx + rx, cy)} "
                f"A {_fmt(rx, ry)} 0 1 0 {_fmt(cx - rx, cy)} Z")
    raise ArtError(f"{el.get('id')}: <{tag}> is not a supported shape")


def _walk(group, out: list, view: str) -> None:
    for el in group:
        tag = el.tag.replace(SVG_NS, "")
        if tag in FORBIDDEN:
            raise ArtError(f"view {view}: <{tag}> is not allowed")
        if el.get("transform") or el.get("style") or el.get("class"):
            raise ArtError(f"view {view}: {el.get('id') or tag} uses transform/style/class")
        if tag == "g":
            _walk(el, out, view)
            continue
        if tag in ("title", "desc", "metadata"):
            continue
        if tag not in SHAPES:
            raise ArtError(f"view {view}: <{tag}> is not a supported shape")
        ident = el.get("id") or ""
        if ident.startswith("btn-"):
            role, ref = "button", ident[4:]
        elif ident.startswith("zone-"):
            role, ref = "zone", ident[5:]
        else:
            role, ref = "shell", ""
        tone = el.get("data-tone", "panel" if role == "button" else "body")
        if tone not in TONES:
            raise ArtError(f"{ident or tag}: data-tone {tone!r} not in {TONES}")
        out.append(ArtElement(ident, role, ref, shape_to_path(el), tone,
                              el.get("data-stroke", "1") != "0",
                              el.get("data-overlay", "0") == "1"))


@lru_cache(maxsize=None)
def load_art(art_id: str, directory: Path = ART_DIR) -> dict[str, ArtView]:
    path = directory / f"{art_id}.svg"
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        raise ArtError(f"{path.name}: {exc}") from None
    views: dict[str, ArtView] = {}
    for group in root.iter(f"{SVG_NS}g"):
        ident = group.get("id") or ""
        if not ident.startswith("view-"):
            continue
        name = ident[5:]
        try:
            box = tuple(float(v) for v in group.get("data-viewbox", "").split())
        except ValueError:
            box = ()
        if len(box) != 4 or box[2] <= 0 or box[3] <= 0:
            raise ArtError(f"{path.name}: view {name} needs data-viewbox=\"x y w h\"")
        elements: list[ArtElement] = []
        _walk(group, elements, name)
        ids = [e.id for e in elements if e.id]
        if len(ids) != len(set(ids)):
            raise ArtError(f"{path.name}: duplicate ids in view {name}")
        views[name] = ArtView(name, box, tuple(elements),group.get('data-kind',name))
    if not views:
        raise ArtError(f"{path.name}: no <g id=\"view-...\"> groups")
    return views


def check_spec_art(spec) -> list[str]:
    """Problems linking a spec to its art (empty list when consistent)."""
    try:
        views = load_art(spec.art)
    except ArtError as exc:
        return [str(exc)]
    problems = []
    for b in spec.buttons:
        if b.driver.get('art_hidden'):
            continue
        view = views.get(b.view)
        if view is None:
            problems.append(f"{spec.id}: button {b.id} names missing view {b.view!r}")
        elif b.id not in view.ids("button"):
            problems.append(f"{spec.id}: no btn-{b.id} in view {b.view}")
    zone_ids = set().union(*(v.ids("zone") for v in views.values()))
    for z in spec.zones:
        if z.id not in zone_ids:
            problems.append(f"{spec.id}: no zone-{z.id} in {spec.art}.svg")
    return problems
