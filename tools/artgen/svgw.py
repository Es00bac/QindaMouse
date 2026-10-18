"""Write QindaMouse art files (one <g id="view-..."> per view)."""
from __future__ import annotations

from xml.sax.saxutils import escape

import numpy as np

import math

from geom import Region, _f, _orient_and_join, _p, area

BUTTON_DEFAULT = "panel"


class View:
    """One view. Shapes are given in local coordinates; x_out = sx * x + ox."""

    def __init__(self, name, box, sx=1.0, ox=None):
        self.name, self.box = name, box
        self.kind=name
        self.sx = sx
        self.ox = box[0] if ox is None else ox
        self.items = []

    def _x(self, x):
        return self.sx * x + self.ox

    def _poly(self, p):
        p = np.array(p, float)
        p[:, 0] = self.sx * p[:, 0] + self.ox
        return p

    def note(self, text):
        self.items.append(("note", text))

    def path(self, ident, shape, tone=None, stroke=True, tol=0.22, sharp=True):
        polys = shape.polys() if isinstance(shape, Region) else shape
        d = _orient_and_join([self._poly(p) for p in polys], tol, 42.0, sharp)
        if not d:
            raise ValueError(f"{self.name}/{ident}: empty shape")
        self.items.append(("el", "path", ident, tone, stroke, {"d": d}))

    def rounded(self, ident, shapes, tone=None, stroke=True):
        """Polygons with arc-filleted corners, written exactly (L + A).
        shapes: [(corner points, radius), ...]; the first is the outline,
        the rest are holes."""
        parts = []
        for k, (points, r) in enumerate(shapes):
            pts = self._poly(points)
            if (area(pts) > 0) != (k == 0):
                pts = pts[::-1]
            parts.append(rounded_d(pts, r))
        self.items.append(("el", "path", ident, tone, stroke, {"d": " ".join(parts)}))

    def circles(self, ident, rings, tone=None, stroke=True):
        """Circles as arc paths: rings = [(cx, cy, r, clockwise), ...]."""
        parts = []
        for cx, cy, r, clockwise in rings:
            cx = self._x(cx)
            sweep = 1 if clockwise else 0
            parts.append(f"M {_f(cx - r)} {_f(cy)} A {_f(r)} {_f(r)} 0 1 {sweep} {_f(cx + r)} {_f(cy)} "
                         f"A {_f(r)} {_f(r)} 0 1 {sweep} {_f(cx - r)} {_f(cy)} Z")
        self.items.append(("el", "path", ident, tone, stroke, {"d": " ".join(parts)}))

    def rect(self, ident, x, y, w, h, r=0, tone=None, stroke=True):
        x = min(self._x(x), self._x(x + w))
        attrs = {"x": _f(x), "y": _f(y), "width": _f(w), "height": _f(h)}
        if r:
            attrs["rx"] = _f(r)
        self.items.append(("el", "rect", ident, tone, stroke, attrs))

    def circle(self, ident, cx, cy, r, tone=None, stroke=True):
        self.items.append(("el", "circle", ident, tone, stroke,
                           {"cx": _f(self._x(cx)), "cy": _f(cy), "r": _f(r)}))

    def ellipse(self, ident, cx, cy, rx, ry, tone=None, stroke=True):
        self.items.append(("el", "ellipse", ident, tone, stroke,
                           {"cx": _f(self._x(cx)), "cy": _f(cy), "rx": _f(rx), "ry": _f(ry)}))

    def xml(self):
        x, y, w, h = self.box
        lines = [f'  <g id="view-{self.name}" data-viewbox="{_f(x)} {_f(y)} {_f(w)} {_f(h)}">']
        if self.kind!=self.name:lines[0]=lines[0][:-1]+f' data-kind="{self.kind}">'
        for item in self.items:
            if item[0] == "note":
                lines.append(f"    <!-- {item[1]} -->")
                continue
            _, tag, ident, tone, stroke, attrs = item
            parts = [f"<{tag}"]
            if ident:
                parts.append(f'id="{ident}"')
            is_button = bool(ident) and ident.startswith("btn-")
            if tone and not (is_button and tone == BUTTON_DEFAULT):
                parts.append(f'data-tone="{tone}"')
            if not stroke:
                parts.append('data-stroke="0"')
            for k, v in attrs.items():
                parts.append(f'{k}="{escape(v)}"')
            lines.append("    " + " ".join(parts) + "/>")
        lines.append("  </g>")
        return "\n".join(lines)


def rounded_d(pts, r):
    pts = [np.asarray(p, float) for p in pts]
    n = len(pts)
    corners = []
    for i in range(n):
        p0, p1, p2 = pts[i - 1], pts[i], pts[(i + 1) % n]
        v1, v2 = p0 - p1, p2 - p1
        l1, l2 = np.linalg.norm(v1), np.linalg.norm(v2)
        u1, u2 = v1 / l1, v2 / l2
        ang = math.acos(max(-1.0, min(1.0, float(u1 @ u2))))
        dist = min(r / math.tan(ang / 2), l1 / 2.01, l2 / 2.01)
        ri = dist * math.tan(ang / 2)
        d_in, d_out = p1 - p0, p2 - p1
        sweep = 1 if d_in[0] * d_out[1] - d_in[1] * d_out[0] > 0 else 0
        corners.append((p1 + u1 * dist, p1 + u2 * dist, ri, sweep))
    d = f"M {_p(corners[0][1])}"
    for i in range(1, n + 1):
        a, b, ri, sweep = corners[i % n]
        d += f" L {_p(a)} A {_f(ri)} {_f(ri)} 0 0 {sweep} {_p(b)}"
    return d + " Z"


class Doc:
    def __init__(self, art_id, title):
        self.art_id, self.title = art_id, title
        self.views: list[View] = []

    def view(self, name, box, sx=1.0, ox=None):
        v = View(name, box, sx, ox)
        self.views.append(v)
        return v

    def svg(self):
        x0 = min(v.box[0] for v in self.views)
        y0 = min(v.box[1] for v in self.views)
        x1 = max(v.box[0] + v.box[2] for v in self.views)
        y1 = max(v.box[1] + v.box[3] for v in self.views)
        head = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{_f(x0)} {_f(y0)} '
                f'{_f(x1 - x0)} {_f(y1 - y0)}">\n  <title>{escape(self.title)}</title>\n'
                f"  <!-- QindaMouse shell {self.art_id}: original line art. Rules and ids: docs/ART.md -->")
        return head + "\n" + "\n".join(v.xml() for v in self.views) + "\n</svg>\n"

    def write(self, directory):
        from pathlib import Path
        import os
        p = Path(directory) / f"{self.art_id}.svg"
        temp=p.with_suffix(f'.svg.{os.getpid()}.tmp')
        try:
            temp.write_text(self.svg(),encoding='utf-8')
            temp.replace(p)
        finally:temp.unlink(missing_ok=True)
        return p
