"""Checks of the mouse illustrations in qindamouse/art/ against docs/ART.md.

``python3 -m tests.test_art --render docs/art-previews`` also paints every
view to PNG the way the UI does (flat theme tones, a dark palette with a cyan
accent), above a button map with each button in its own colour.
"""
from __future__ import annotations

import math
import re
import sys
import unittest
from pathlib import Path

from qindamouse import art

ROOT = Path(__file__).resolve().parents[1]
ART_DOC = ROOT / "docs" / "ART.md"
MIN_GAP = 2.0    # view units between any two buttons of one view

_NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def path_polygons(d: str, step: float = 1.0) -> list[list[tuple[float, float]]]:
    """Flatten SVG path data into one point list per subpath."""
    polys: list[list[tuple[float, float]]] = []
    pos, n = 0, len(d)
    x = y = sx = sy = 0.0
    cmd = ""
    ctrl = None                         # last control point, for S and T

    def skip():
        nonlocal pos
        while pos < n and d[pos] in " \t\r\n,":
            pos += 1

    def num() -> float:
        nonlocal pos
        skip()
        m = _NUM.match(d, pos)
        if not m:
            raise ValueError(f"bad path data near {d[pos:pos + 16]!r}")
        pos = m.end()
        return float(m.group())

    def flag() -> bool:
        nonlocal pos
        skip()
        if pos >= n or d[pos] not in "01":
            raise ValueError(f"bad arc flag near {d[pos:pos + 16]!r}")
        pos += 1
        return d[pos - 1] == "1"

    def add(points):
        if not polys:
            polys.append([(x, y)])
        polys[-1].extend(points)

    while True:
        skip()
        if pos >= n:
            break
        if d[pos].isalpha():
            cmd, pos = d[pos], pos + 1
        elif not cmd or cmd in "Zz":
            raise ValueError(f"path data without a command near {d[pos:pos + 16]!r}")
        big = cmd.upper()
        ox, oy = (x, y) if cmd.islower() else (0.0, 0.0)
        if big == "Z":
            x, y, ctrl = sx, sy, None
            continue
        if big == "M":
            x, y = ox + num(), oy + num()
            sx, sy, ctrl = x, y, None
            polys.append([(x, y)])
            cmd = "l" if cmd == "m" else "L"
            continue
        if big in "LHV":
            if big == "L":
                x, y = ox + num(), oy + num()
            elif big == "H":
                x = ox + num()
            else:
                y = oy + num()
            add([(x, y)])
            ctrl = None
            continue
        if big in "CS":
            if big == "C":
                c1 = (ox + num(), oy + num())
            else:
                c1 = (2 * x - ctrl[0], 2 * y - ctrl[1]) if ctrl and ctrl[2] == "C" else (x, y)
            c2 = (ox + num(), oy + num())
            end = (ox + num(), oy + num())
            add(_cubic((x, y), c1, c2, end, step))
            ctrl = (*c2, "C")
        elif big in "QT":
            if big == "Q":
                c = (ox + num(), oy + num())
            else:
                c = (2 * x - ctrl[0], 2 * y - ctrl[1]) if ctrl and ctrl[2] == "Q" else (x, y)
            end = (ox + num(), oy + num())
            c1 = (x + 2 / 3 * (c[0] - x), y + 2 / 3 * (c[1] - y))
            c2 = (end[0] + 2 / 3 * (c[0] - end[0]), end[1] + 2 / 3 * (c[1] - end[1]))
            add(_cubic((x, y), c1, c2, end, step))
            ctrl = (*c, "Q")
        elif big == "A":
            rx, ry, rot = num(), num(), num()
            large, sweep = flag(), flag()
            end = (ox + num(), oy + num())
            add(_arc((x, y), rx, ry, rot, large, sweep, end, step))
            ctrl = None
        else:
            raise ValueError(f"unknown path command {cmd!r}")
        x, y = end
    return [p for p in polys if len(p) > 2]


def _cubic(p0, p1, p2, p3, step):
    length = math.dist(p0, p1) + math.dist(p1, p2) + math.dist(p2, p3)
    k = max(2, math.ceil(length / step))
    out = []
    for i in range(1, k + 1):
        t = i / k
        u = 1 - t
        a, b, c, e = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
        out.append((a * p0[0] + b * p1[0] + c * p2[0] + e * p3[0],
                    a * p0[1] + b * p1[1] + c * p2[1] + e * p3[1]))
    return out


def _arc(p1, rx, ry, rot, large, sweep, p2, step):
    """SVG endpoint arc as points (SVG 1.1 implementation notes F.6.5)."""
    rx, ry = abs(rx), abs(ry)
    if rx == 0 or ry == 0 or p1 == p2:
        return [p2]
    phi = math.radians(rot)
    cs, sn = math.cos(phi), math.sin(phi)
    dx, dy = (p1[0] - p2[0]) / 2, (p1[1] - p2[1]) / 2
    x1, y1 = cs * dx + sn * dy, -sn * dx + cs * dy
    lam = x1 * x1 / (rx * rx) + y1 * y1 / (ry * ry)
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    num = rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1
    den = rx * rx * y1 * y1 + ry * ry * x1 * x1
    k = math.sqrt(max(0.0, num / den)) * (-1 if large == sweep else 1)
    cx1, cy1 = k * rx * y1 / ry, -k * ry * x1 / rx
    cx = cs * cx1 - sn * cy1 + (p1[0] + p2[0]) / 2
    cy = sn * cx1 + cs * cy1 + (p1[1] + p2[1]) / 2
    t1 = math.atan2((y1 - cy1) / ry, (x1 - cx1) / rx)
    t2 = math.atan2((-y1 - cy1) / ry, (-x1 - cx1) / rx)
    dt = t2 - t1
    if sweep and dt < 0:
        dt += 2 * math.pi
    elif not sweep and dt > 0:
        dt -= 2 * math.pi
    k = max(2, math.ceil(abs(dt) * max(rx, ry) / step))
    out = []
    for i in range(1, k + 1):
        t = t1 + dt * i / k
        ex, ey = rx * math.cos(t), ry * math.sin(t)
        out.append((cs * ex - sn * ey + cx, sn * ex + cs * ey + cy))
    out[-1] = p2
    return out


def _inside(pt, poly) -> bool:
    x, y = pt
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        (xi, yi), (xj, yj) = poly[i], poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _bbox(poly):
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def _near(box, pt, margin) -> bool:
    return box[0] - margin <= pt[0] <= box[2] + margin and box[1] - margin <= pt[1] <= box[3] + margin


def _seg_dist(p, a, b) -> float:
    vx, vy = b[0] - a[0], b[1] - a[1]
    t = ((p[0] - a[0]) * vx + (p[1] - a[1]) * vy) / ((vx * vx + vy * vy) or 1.0)
    t = min(1.0, max(0.0, t))
    return math.hypot(p[0] - a[0] - t * vx, p[1] - a[1] - t * vy)


def polygon_gap(a, b, limit: float) -> float:
    """Distance between two closed polygons (0 when they overlap), capped at ``limit``."""
    box_a, box_b = _bbox(a), _bbox(b)
    if (box_a[0] - limit > box_b[2] or box_b[0] - limit > box_a[2]
            or box_a[1] - limit > box_b[3] or box_b[1] - limit > box_a[3]):
        return limit
    if _inside(a[0], b) or _inside(b[0], a):
        return 0.0
    best = limit
    for pts, poly, box in ((a, b, box_a), (b, a, box_b)):
        edges = [(poly[i - 1], poly[i]) for i in range(len(poly))
                 if _near(box, poly[i], limit) or _near(box, poly[i - 1], limit)]
        other = box_b if poly is b else box_a
        for p in pts:
            if _near(other, p, limit):
                for e in edges:
                    best = min(best, _seg_dist(p, *e))
    return best


def documented() -> dict[str, set[tuple[str, str]]]:
    """``{art id: {(view, element id)}}`` from the tables in docs/ART.md."""
    docs: dict[str, set[tuple[str, str]]] = {}
    current = None
    content=ART_DOC.read_text(encoding="utf-8")
    model_doc=ART_DOC.with_name('ART_MODELS.md')
    if model_doc.exists():content+='\n'+model_doc.read_text(encoding='utf-8')
    for line in content.splitlines():
        m = re.match(r"#{2,4} `([a-z0-9-]+)`", line)
        if m:
            current = docs.setdefault(m.group(1), set())
            continue
        m = re.match(r"\|\s*([\w-]+)\s*\|\s*`((?:btn|zone)-[a-z0-9-]+)`", line)
        if m and current is not None:
            current.add((m.group(1), m.group(2)))
    return docs


def art_ids() -> list[str]:
    return sorted(p.stem for p in art.ART_DIR.glob("*.svg"))


class ArtFileTests(unittest.TestCase):
    def test_every_file_loads_inside_its_view_boxes(self):
        self.assertTrue(art_ids())
        for art_id in art_ids():
            views = art.load_art(art_id)
            self.assertIn("top", views, art_id)
            for view in views.values():
                x, y, w, h = view.box
                for el in view.elements:
                    with self.subTest(art=art_id, view=view.name, element=el.id or el.d[:24]):
                        polys = path_polygons(el.d)
                        self.assertTrue(polys)
                        bx0, by0, bx1, by1 = _bbox([p for poly in polys for p in poly])
                        self.assertTrue(x - 0.5 <= bx0 and bx1 <= x + w + 0.5
                                        and y - 0.5 <= by0 and by1 <= y + h + 0.5)

    def test_documented_ids_match_the_art(self):
        docs = documented()
        self.assertEqual(sorted(docs), art_ids(), "docs/ART.md sections vs art files")
        for art_id in art_ids():
            with self.subTest(art=art_id):
                self.assertIn(art_id, docs, "no table in docs/ART.md")
                found = {(v.name, e.id) for v in art.load_art(art_id).values()
                         for e in v.elements if e.role != "shell"}
                self.assertEqual(sorted(docs[art_id] - found), [], "documented, not drawn")
                self.assertEqual(sorted(found - docs[art_id]), [], "drawn, not documented")

    def test_buttons_are_single_shapes_that_keep_apart(self):
        for art_id in art_ids():
            for view in art.load_art(art_id).values():
                buttons = []
                for el in view.elements:
                    if el.role == "button":
                        polys = path_polygons(el.d, 1.5)
                        self.assertEqual(len(polys), 1, f"{art_id} {el.id}: one closed shape")
                        buttons.append((el.id, polys[0]))
                for i, (a, pa) in enumerate(buttons):
                    for b, pb in buttons[i + 1:]:
                        with self.subTest(art=art_id, view=view.name, pair=(a, b)):
                            self.assertGreaterEqual(polygon_gap(pa, pb, MIN_GAP), MIN_GAP - 1e-6)


# Preview colours: a dark theme with a cyan accent, lighting zones in cyan.
PREVIEW = {"background": "#0f1115", "body": "#2b3039", "panel": "#3e4651", "dark": "#14171c",
           "accent": "#22d3ee", "glass": "#30dff7ff", "line": "#5c6773", "stroke": "#06080a",
           "zone": "#22d3ee"}


def render_previews(out_dir: str, height: int = 420, palette: dict | None = None, model_ids=None) -> list[Path]:
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtCore import QPointF, QRectF, Qt
    from PyQt6.QtGui import (QColor, QFont, QGuiApplication, QImage, QPainter, QPainterPath, QPen,
                             QPolygonF)
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])  # noqa: F841
    colours = {**PREVIEW, **(palette or {})}
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    pad = 18
    for art_id in model_ids or art_ids():
        views = list(art.load_art(art_id).values())
        scale = height / max(v.box[3] for v in views)
        width = pad + sum(round(v.box[2] * scale) + pad for v in views)
        img = QImage(width, 2 * height + 3 * pad, QImage.Format.Format_ARGB32)
        img.fill(QColor(colours["background"]))
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont()
        font.setPixelSize(10)
        font.setBold(True)
        left = pad
        for v in views:
            buttons = [e for e in v.elements if e.role == "button"]
            for row in (0, 1):
                top = pad + row * (height + pad)
                labels = []
                for el in v.elements:
                    path = QPainterPath()
                    for poly in path_polygons(el.d, 0.25):
                        path.addPolygon(QPolygonF([QPointF(px, py) for px, py in poly]))
                        path.closeSubpath()
                    colour = QColor(colours["zone"] if el.role == "zone" else colours[el.tone])
                    if row == 0 and el.overlay:
                        colour = QColor("transparent")
                    if row == 1 and el.role == "button":
                        colour = QColor.fromHsvF((buttons.index(el) * 0.618) % 1.0, 0.55, 0.85)
                        b = path.boundingRect()
                        labels.append((el.ref, b.center()))
                    p.save()
                    p.translate(left, top)
                    p.scale(scale, scale)
                    p.translate(-v.box[0], -v.box[1])
                    p.fillPath(path, colour)
                    if el.stroke and not (row == 0 and el.overlay):
                        pen = QPen(QColor(colours["stroke"]), 1.3)
                        pen.setCosmetic(True)
                        p.strokePath(path, pen)
                    p.restore()
                p.setFont(font)
                for text, c in labels:
                    at = QPointF(left + (c.x() - v.box[0]) * scale, top + (c.y() - v.box[1]) * scale)
                    box = QRectF(at.x() - 40, at.y() - 8, 80, 16)
                    p.setPen(QColor("#000000"))
                    p.drawText(box.translated(1, 1), Qt.AlignmentFlag.AlignCenter, text)
                    p.setPen(QColor("#ffffff"))
                    p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
            left += round(v.box[2] * scale) + pad
        p.end()
        target = out / f"{art_id}.png"
        img.save(str(target))
        written.append(target)
    return written


if __name__ == "__main__":
    if sys.argv[1:2] == ["--render"]:
        for f in render_previews(sys.argv[2] if len(sys.argv) > 2 else "docs/art-previews"):
            print(f)
    else:
        unittest.main()
