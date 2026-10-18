"""Geometry toolkit for authoring the QindaMouse SVG shells.

Shapes are built as regions (Qt boolean ops on dense polygons) and written
as compact path data: corners are kept, smooth runs are fitted with
centripetal Catmull-Rom cubics to a small tolerance.
"""
from __future__ import annotations

import math
import os

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import QPointF, Qt  # noqa: E402
from PyQt6.QtGui import QPainterPath, QPainterPathStroker, QPolygonF  # noqa: E402

# ---------------------------------------------------------------- curves
def cr(points, closed=True, alpha=0.5):
    """Centripetal Catmull-Rom through points, as cubic Bezier segments."""
    pts = [np.asarray(p, float) for p in points]
    n = len(pts)
    if closed:
        get = lambda i: pts[i % n]  # noqa: E731
        rng = range(n)
    else:
        ext = [2 * pts[0] - pts[1]] + pts + [2 * pts[-1] - pts[-2]]
        get = lambda i: ext[i + 1]  # noqa: E731
        rng = range(n - 1)
    segs = []
    for i in rng:
        p0, p1, p2, p3 = get(i - 1), get(i), get(i + 1), get(i + 2)
        d1 = max(np.linalg.norm(p1 - p0) ** alpha, 1e-6)
        d2 = max(np.linalg.norm(p2 - p1) ** alpha, 1e-6)
        d3 = max(np.linalg.norm(p3 - p2) ** alpha, 1e-6)
        b1 = (d1 * d1 * p2 - d2 * d2 * p0 + (2 * d1 * d1 + 3 * d1 * d2 + d2 * d2) * p1) / (3 * d1 * (d1 + d2))
        b2 = (d3 * d3 * p1 - d2 * d2 * p3 + (2 * d3 * d3 + 3 * d3 * d2 + d2 * d2) * p2) / (3 * d3 * (d3 + d2))
        segs.append((p1, b1, b2, p2))
    return segs


def bez(seg, t):
    p0, c1, c2, p3 = seg
    t = np.asarray(t, float)[:, None]
    u = 1 - t
    return u ** 3 * p0 + 3 * u * u * t * c1 + 3 * u * t * t * c2 + t ** 3 * p3


def sample(segs, step=0.5, closed=True):
    out = []
    for s in segs:
        length = sum(np.linalg.norm(s[i + 1] - s[i]) for i in range(3))
        n = max(2, int(math.ceil(length / step)))
        out.append(bez(s, np.linspace(0, 1, n, endpoint=False)))
    if not closed:
        out.append(segs[-1][3][None, :])
    return np.vstack(out)


def curve(points, closed=True, step=0.5, alpha=0.5):
    """Dense polyline of a smooth curve through points."""
    return sample(cr(points, closed, alpha), step, closed)


def ellipse(cx, cy, rx, ry, rot=0.0, step=0.5):
    n = max(24, int(2 * math.pi * max(rx, ry) / step))
    t = np.linspace(0, 2 * math.pi, n, endpoint=False)
    x, y = rx * np.cos(t), ry * np.sin(t)
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    return np.stack([cx + c * x - s * y, cy + s * x + c * y], 1)


def rounded(points, r, step=0.4):
    """Dense polygon of a polygon with every corner filleted (r scalar or list)."""
    pts = [np.asarray(p, float) for p in points]
    n = len(pts)
    rs = r if isinstance(r, (list, tuple)) else [r] * n
    out = []
    for i in range(n):
        p0, p1, p2 = pts[i - 1], pts[i], pts[(i + 1) % n]
        v1, v2 = p0 - p1, p2 - p1
        l1, l2 = np.linalg.norm(v1), np.linalg.norm(v2)
        v1, v2 = v1 / l1, v2 / l2
        ang = math.acos(max(-1.0, min(1.0, float(v1 @ v2))))
        ri = rs[i]
        if ri <= 0 or ang > math.pi - 1e-3:
            out.append(p1)
            continue
        dist = min(ri / math.tan(ang / 2), l1 / 2.01, l2 / 2.01)
        ri = dist * math.tan(ang / 2)
        a, b = p1 + v1 * dist, p1 + v2 * dist
        bis = v1 + v2
        bis /= np.linalg.norm(bis)
        c = p1 + bis * (ri / math.sin(ang / 2))
        t0 = math.atan2(*(a - c)[::-1])
        t1 = math.atan2(*(b - c)[::-1])
        dt = (t1 - t0 + math.pi) % (2 * math.pi) - math.pi
        k = max(3, int(abs(dt) * ri / step))
        ts = t0 + dt * np.linspace(0, 1, k)
        out.extend(np.stack([c[0] + ri * np.cos(ts), c[1] + ri * np.sin(ts)], 1))
    return np.array(out)


def normals(poly, closed=True):
    """Unit normals pointing left of travel (outward for a CW-on-screen polygon)."""
    if closed:
        tan = np.roll(poly, -1, 0) - np.roll(poly, 1, 0)
    else:
        tan = np.gradient(poly, axis=0)
    tan /= np.linalg.norm(tan, axis=1)[:, None] + 1e-12
    return np.stack([tan[:, 1], -tan[:, 0]], 1)


def arclen(poly, closed=True):
    pts = np.vstack([poly, poly[:1]]) if closed else poly
    s = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])
    return s


def area(poly):
    x, y = poly[:, 0], poly[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def cw(poly):
    """Clockwise on screen (y down): positive shoelace area."""
    return poly if area(poly) > 0 else poly[::-1].copy()


def band(polyline, width):
    """Closed sliver around an open polyline; width scalar or per-vertex."""
    w = np.broadcast_to(np.asarray(width, float), (len(polyline),)) / 2
    n = normals(polyline, closed=False)
    a = polyline + n * w[:, None]
    b = polyline - n * w[:, None]
    return np.vstack([a, b[::-1]])


def taper(n, lo=0.0, hi=1.0, power=1.0):
    """0..1..0 profile with n samples (for tapered highlight bands)."""
    t = np.linspace(0, 1, n)
    return lo + (hi - lo) * np.sin(np.pi * t) ** power


def resample(polyline, step, closed=False):
    s = arclen(polyline, closed)
    pts = np.vstack([polyline, polyline[:1]]) if closed else polyline
    m = max(2, int(math.ceil(s[-1] / step)) + 1)
    t = np.linspace(0, s[-1], m, endpoint=not closed)
    return np.stack([np.interp(t, s, pts[:, 0]), np.interp(t, s, pts[:, 1])], 1)


# ---------------------------------------------------------------- regions
def _qpath(polys):
    qp = QPainterPath()
    qp.setFillRule(Qt.FillRule.WindingFill)
    for poly in polys:
        qp.addPolygon(QPolygonF([QPointF(float(x), float(y)) for x, y in poly]))
        qp.closeSubpath()
    return qp


class Region:
    def __init__(self, qp=None):
        self.qp = qp if qp is not None else QPainterPath()

    @classmethod
    def of(cls, *polys):
        return cls(_qpath([simplify(np.asarray(p, float), 0.02) for p in polys]).simplified())

    def __or__(self, o):
        return Region(self.qp.united(o.qp))

    def __and__(self, o):
        return Region(self.qp.intersected(o.qp))

    def __sub__(self, o):
        return Region(self.qp.subtracted(o.qp))

    def grow(self, d):
        if abs(d) < 1e-9:
            return self
        src = Region(_qpath([simplify(p, 0.03) for p in self.polys()]))
        st = QPainterPathStroker()
        st.setWidth(2 * abs(d))
        st.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        st.setCapStyle(Qt.PenCapStyle.RoundCap)
        st.setCurveThreshold(0.05)
        ring = st.createStroke(src.qp)
        out = Region(src.qp.united(ring) if d > 0 else src.qp.subtracted(ring))
        return Region(_qpath([simplify(p, 0.03) for p in out.polys()]))

    def opened(self, r):     # round convex corners
        return self.grow(-r).grow(r)

    def closed(self, r):     # round concave corners
        return self.grow(r).grow(-r)

    def smooth(self, r):
        return self.opened(r).closed(r)

    def polys(self, min_area=0.5):
        out = []
        for poly in self.qp.toSubpathPolygons():
            a = np.array([[p.x(), p.y()] for p in poly])
            if len(a) > 2 and np.allclose(a[0], a[-1]):
                a = a[:-1]
            if len(a) > 2 and abs(area(a)) >= min_area:
                out.append(a)
        return out

    def bbox(self):
        r = self.qp.boundingRect()
        return r.x(), r.y(), r.width(), r.height()


def simplify(poly, tol=0.03):
    """Douglas-Peucker on a closed polygon."""
    poly = np.asarray(poly, float)
    n = len(poly)
    if n < 8:
        return poly
    far = int(np.argmax(np.linalg.norm(poly - poly[0], axis=1)))
    keep = np.zeros(n + 1, bool)
    keep[[0, far, n]] = True
    ring = np.vstack([poly, poly[:1]])
    stack = [(0, far), (far, n)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        seg = ring[b] - ring[a]
        rel = ring[a + 1:b] - ring[a]
        L = np.linalg.norm(seg)
        if L < 1e-12:
            dist = np.linalg.norm(rel, axis=1)
        else:
            dist = np.abs(seg[0] * rel[:, 1] - seg[1] * rel[:, 0]) / L
        k = int(np.argmax(dist))
        if dist[k] > tol:
            m = a + 1 + k
            keep[m] = True
            stack += [(a, m), (m, b)]
    return ring[keep][:-1]


def below(polyline, size=3000):
    """Region below (greater y) an x-monotonic open polyline spanning the shape."""
    pl = np.asarray(polyline, float)
    return Region.of(np.vstack([pl, [[pl[-1, 0] + size, pl[-1, 1]], [pl[-1, 0] + size, size],
                                     [pl[0, 0] - size, size], [pl[0, 0] - size, pl[0, 1]]]]))


def above(polyline, size=3000):
    pl = np.asarray(polyline, float)
    return Region.of(np.vstack([pl, [[pl[-1, 0] + size, pl[-1, 1]], [pl[-1, 0] + size, -size],
                                     [pl[0, 0] - size, -size], [pl[0, 0] - size, pl[0, 1]]]]))


def R(*polys):
    return Region.of(*polys)


# ---------------------------------------------------------------- fitting
def _densify(poly, step=0.35):
    out = []
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        k = max(1, int(math.ceil(np.linalg.norm(b - a) / step)))
        out.extend(a + (b - a) * (j / k) for j in range(k))
    return np.array(out)


def _corners(poly, delta=0.9, thresh=42.0):
    n = len(poly)
    s = arclen(poly, True)
    total = s[-1]
    si = s[:n]
    def at(q):
        q = np.mod(q, total)
        return np.stack([np.interp(q, si, poly[:, 0], period=total),
                         np.interp(q, si, poly[:, 1], period=total)], 1)
    prev, nxt = at(si - delta), at(si + delta)
    v1, v2 = poly - prev, nxt - poly
    turn = np.degrees(np.abs(np.arctan2(v1[:, 0] * v2[:, 1] - v1[:, 1] * v2[:, 0],
                                        (v1 * v2).sum(1))))
    flagged = turn > thresh
    corners = []
    if flagged.all():
        return []
    # start scanning from an unflagged index so clusters do not wrap
    start = int(np.argmin(flagged))
    idx = [(start + k) % n for k in range(n)]
    cluster = []
    for j in idx + [idx[0]]:
        if flagged[j]:
            cluster.append(j)
        elif cluster:
            corners.append(max(cluster, key=lambda c: turn[c]))
            cluster = []
    return sorted(set(corners))


def _seg_err(seg, pts):
    if len(pts) == 0:
        return 0.0, -1
    c = bez(seg, np.linspace(0, 1, 40))
    a, b = c[:-1], c[1:]
    ab = b - a
    ap = pts[:, None, :] - a[None, :, :]
    t = np.clip((ap * ab[None]).sum(2) / ((ab * ab).sum(1)[None] + 1e-12), 0, 1)
    proj = a[None] + t[..., None] * ab[None]
    dist = np.linalg.norm(pts[:, None, :] - proj, axis=2).min(1)
    k = int(np.argmax(dist))
    return float(dist[k]), k


def _fit_run(pts, closed, tol):
    m = len(pts)
    if closed:
        keys = sorted(set(np.linspace(0, m, 8, endpoint=False).astype(int).tolist()))
    else:
        keys = [0, m - 1]
    for _ in range(200):
        segs = cr([pts[k] for k in keys], closed)
        insert = []
        for j, seg in enumerate(segs):
            a = keys[j]
            b = keys[j + 1] if j + 1 < len(keys) else m
            inner = np.arange(a + 1, b) % m
            err, k = _seg_err(seg, pts[inner])
            if err > tol and b - a > 3:
                insert.append(int(inner[k]) if 0 < k < len(inner) - 1 else (a + b) // 2 % m)
        if not insert:
            return segs
        keys = sorted(set(keys + insert))
    return segs


def _f(v):
    s = f"{v:.1f}"
    if s.endswith(".0"):
        s = s[:-2]
    return "0" if s == "-0" else s


def _p(p):
    return f"{_f(p[0])} {_f(p[1])}"


def poly_d(poly, tol=0.22, corner=42.0, sharp=True):
    poly = _densify(np.asarray(poly, float))
    corners = _corners(poly, thresh=corner) if sharp else []
    if len(corners)==1:
        # A clipped rounded cap may have just one sharp junction. Splitting
        # there alone makes a zero-length chord and used to emit one point.
        far=int(np.argmax(np.linalg.norm(poly-poly[corners[0]],axis=1)))
        corners=sorted({corners[0],far})
    if not corners:
        segs = _fit_run(resample(poly, 0.5, closed=True), True, tol)
        body = " ".join(f"C {_p(s[1])} {_p(s[2])} {_p(s[3])}" for s in segs)
        return f"M {_p(segs[0][0])} {body} Z"
    parts = []
    n = len(poly)
    for i, c0 in enumerate(corners):
        c1 = corners[(i + 1) % len(corners)]
        idx = np.arange(c0, c1 + (n if c1 <= c0 else 0) + 1) % n
        run = poly[idx]
        run = resample(run, 0.5, closed=False)
        chord = run[-1] - run[0]
        rel = run - run[0]
        dev = np.abs(chord[0] * rel[:, 1] - chord[1] * rel[:, 0]) / (np.linalg.norm(chord) + 1e-9)
        if dev.max() < tol:
            parts.append(f"L {_p(run[-1])}")
            continue
        segs = _fit_run(run, False, tol)
        parts.append(" ".join(f"C {_p(s[1])} {_p(s[2])} {_p(s[3])}" for s in segs))
    return f"M {_p(poly[corners[0]])} " + " ".join(parts) + " Z"


def _inside(pt_, poly):
    x, y = pt_
    xs, ys = poly[:, 0], poly[:, 1]
    xj, yj = np.roll(xs, 1), np.roll(ys, 1)
    cond = (ys > y) != (yj > y)
    xint = (xj - xs) * (y - ys) / (yj - ys + 1e-12) + xs
    return bool(np.sum(cond & (x < xint)) % 2)


def _orient_and_join(polys, tol, corner, sharp):
    if not polys:return ''
    boxes=np.asarray([[p[:,0].min(),p[:,1].min(),p[:,0].max(),p[:,1].max()] for p in polys])
    out = []
    for i, p in enumerate(polys):
        b=boxes[i]
        candidates=np.flatnonzero((boxes[:,0]<=b[0]) & (boxes[:,1]<=b[1]) &
                                  (boxes[:,2]>=b[2]) & (boxes[:,3]>=b[3]))
        depth = sum(_inside(p[0],polys[j]) for j in candidates if j!=i)
        p = cw(p) if depth % 2 == 0 else cw(p)[::-1].copy()
        out.append(poly_d(p, tol, corner, sharp))
    return " ".join(out)
