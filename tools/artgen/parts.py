"""Reusable pieces of the QindaMouse shells (shared look and naming)."""
import math

import numpy as np

from geom import R, band, below, curve, cw, ellipse, normals, rounded, taper

GAP = 4.0          # between neighbouring buttons
TOP = (0, 0, 300, 460)
LEFT = (300, 0, 600, 460)
RIGHT = (900, 0, 600, 460)


def box(x0, y0, x1, y1):
    return R([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])


def smoothstep(k):
    k = np.clip(k, 0, 1)
    return k * k * (3 - 2 * k)


def face_inset(S, wf, wb, wl, wr, extra=None):
    """Top face: the silhouette moved in by a width that depends on which way
    the outline faces (front, back, left, right), plus extra(points)."""
    S = cw(S)
    n = normals(S)
    nx, ny = n[:, 0], n[:, 1]
    w = np.where(ny < 0, wf, wb) * ny ** 2 + np.where(nx < 0, wl, wr) * nx ** 2
    if extra is not None:
        w = w + extra(S)
    return S - n * w[:, None]


def run(poly, keep):
    """Indices of the contiguous run of a closed polygon where keep holds."""
    m = keep(poly)
    if m.all():
        return np.arange(len(poly))
    start = (np.where(~m)[0][-1] + 1) % len(poly)
    order = [(start + k) % len(poly) for k in range(len(poly))]
    return np.array([i for i in order if m[i]])


def follow(poly, keep, depth=0.0, every=10, reverse=False):
    """Smooth open curve along part of a closed outline, ``depth`` inside it
    (depth may be a function of the outline points)."""
    poly = cw(poly)
    n = normals(poly)
    idx = run(poly, keep)
    d = depth(poly[idx]) if callable(depth) else np.full(len(idx), float(depth))
    pts = poly[idx] - n[idx] * d[:, None]
    if reverse:
        pts = pts[::-1]
    keyp = list(pts[::every])
    if np.linalg.norm(keyp[-1] - pts[-1]) > 1e-6:
        keyp.append(pts[-1])
    return curve(keyp, closed=False)


def ramp(line, width, fade_in=0.0, fade_out=0.0, lo=0.3):
    """Per-vertex widths for a band: full width, fading in/out at the ends."""
    from geom import arclen
    s = arclen(line, closed=False)
    w = np.full(len(line), float(width))
    if fade_in:
        w = np.minimum(w, lo + (width - lo) * smoothstep(s / fade_in))
    if fade_out:
        w = np.minimum(w, lo + (width - lo) * smoothstep((s[-1] - s) / fade_out))
    return w


def ycurve(line):
    """y(x) of an x-monotonic polyline."""
    o = np.argsort(line[:, 0])
    return lambda x: float(np.interp(x, line[o, 0], line[o, 1]))


def glint(view, ident, poly, keep, depth, width, power=0.8, tone="glass", lo=0.0, every=10, reverse=False):
    line = follow(poly, keep, depth, every, reverse)
    view.path(ident, R(band(line, taper(len(line), lo, width, power))), tone, False)
    return line


def channel(cx, y_end, narrow=2.0, wide=16.0, y_open=44.0, ramp=28.0, y_start=0.0):
    """Slot between the main buttons: narrow at the tip, opening for the wheel."""
    ys = np.linspace(y_start, y_end, 220)
    hw = narrow + (wide - narrow) * smoothstep((ys - y_open) / ramp)
    return R(np.vstack([np.stack([cx - hw, ys], 1), np.stack([cx + hw, ys], 1)[::-1]]))


def wheel(view, cx, y0, h, w=22.0, r=10.0, ident="btn-middle", tread=True):
    view.rect(ident, cx - w / 2, y0, w, h, r)
    if tread:
        bars = [band(np.array([[cx - w / 2 + 4.5, y], [cx + w / 2 - 4.5, y]]), 1.5)
                for y in np.arange(y0 + 9, y0 + h - 6, 6.5)]
        view.path("tread", R(*bars), "dark", False)


def pill(view, ident, cx, cy, w, h, r=None, well=0.0, tone=None):
    r = min(w, h) / 2 if r is None else r
    if well:
        view.rect("well-" + ident.split("-", 1)[1], cx - w / 2 - well, cy - h / 2 - well,
                  w + 2 * well, h + 2 * well, r + well, "dark", False)
    view.rect(ident, cx - w / 2, cy - h / 2, w, h, r, tone)


def poly_n(cx, cy, r, n, rot=-90.0, rr=0.0):
    pts = [(cx + r * math.cos(math.radians(rot + 360 * k / n)), cy + r * math.sin(math.radians(rot + 360 * k / n)))
           for k in range(n)]
    return rounded(pts, rr) if rr else np.array(pts)


def rect_pts(cx, cy, w, h, ang=0.0, skew=0.0):
    """Corners of a rectangle centred on (cx, cy), rotated by ang degrees;
    skew leans the vertical edges (positive skew moves the top edge back)."""
    c, s = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    k = math.tan(math.radians(skew))
    pts = [(-w / 2 + k * h / 2, -h / 2), (w / 2 + k * h / 2, -h / 2),
           (w / 2 - k * h / 2, h / 2), (-w / 2 - k * h / 2, h / 2)]
    return [(cx + c * x - s * y, cy + s * x + c * y) for x, y in pts]


def grid(cols, rows, cx, cy, kw, kh, gap, ang=0.0, skew=0.0, r=5.0, col_dy=0.0):
    """Key cap corner points in reading order (rows top to bottom, front to back)."""
    c, s = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    caps = []
    for row in range(rows):
        for col in range(cols):
            dx = (col - (cols - 1) / 2) * (kw + gap)
            dy = (row - (rows - 1) / 2) * (kh + gap) + (col - (cols - 1) / 2) * col_dy
            dx -= math.tan(math.radians(skew)) * dy        # shear the lattice with the keys
            caps.append(rect_pts(cx + c * dx - s * dy, cy + s * dx + c * dy, kw, kh, ang, skew))
    return caps


def side_base(view, SS, ground=None, skirt=None, wheel_at=None):
    """Shadow, wheel behind the shell, shell, dark skirt along the bottom."""
    body = R(SS)
    if ground:
        view.ellipse("shadow", *ground, tone="dark", stroke=False)
    if wheel_at:
        view.circle("wheel", *wheel_at, tone="dark")
    view.path("shell", body, "body")
    if skirt is not None:
        view.path("skirt", body & below(curve(skirt, closed=False)), "dark")
    return body


def left_of(line, far=3000.0):
    """Region left of a top-to-bottom polyline (extended straight up and down)."""
    pl = np.vstack([[line[0, 0], -far], line, [line[-1, 0], far]])
    return R(np.vstack([pl, [[-far, far], [-far, -far]]]))


def right_of(line, far=3000.0):
    pl = np.vstack([[line[0, 0], -far], line, [line[-1, 0], far]])
    return R(np.vstack([pl, [[far, far], [far, -far]]]))


def honeycomb(region, r, web, margin=2.0, phase=(0.0, 0.0)):
    """Pointy-top hexagonal holes of circumradius r with webs of ``web`` units,
    keeping only holes wholly inside ``region`` shrunk by ``margin``."""
    from PyQt6.QtCore import QPointF
    inner = region.grow(-margin)
    x0, y0, w, h = inner.bbox()
    D = 2 * r * math.cos(math.radians(30)) + web
    dy = D * math.sin(math.radians(60))
    holes = []
    row = 0
    y = y0 - dy + phase[1] % dy
    while y < y0 + h + dy:
        x = x0 - D + (phase[0] + (D / 2 if row % 2 else 0)) % D
        while x < x0 + w + D:
            hexa = poly_n(x, y, r, 6, -90)
            if all(inner.qp.contains(QPointF(float(px), float(py))) for px, py in hexa):
                holes.append(hexa)
            x += D
        y += dy
        row += 1
    return holes


def ring(cx, cy, ro, ri):
    return R(ellipse(cx, cy, ro, ro)) - R(ellipse(cx, cy, ri, ri))


def hull(polys):
    """Convex hull (Andrew's monotone chain) of a set of polygons."""
    pts = sorted(set(map(tuple, np.round(np.vstack([np.asarray(p, float) for p in polys]), 4))))

    def half(points):
        out = []
        for p in points:
            while len(out) >= 2 and ((out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                                     - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])) <= 0:
                out.pop()
            out.append(p)
        return out
    lower, upper = half(pts), half(pts[::-1])
    return np.array(lower[:-1] + upper[:-1])


def cluster(view, ident, caps, pad=6.0, rim=2.5, zone=None, corner=0.0):
    """Dark recess hugging a key cluster, with a thin rim (or a lighting zone ring)."""
    well = R(hull(caps)).grow(pad)
    if corner:
        well = well.opened(corner)
    if zone:
        view.path(zone, well.grow(rim + 0.5) - well, "dark")
    elif rim:
        view.path("rim-" + ident.split("-", 1)[1], well.grow(rim) - well, "line", False)
    view.path(ident, well, "dark")
    return well


# ---------------------------------------------------------------- wheel extras
STEP = (18.0, 7.0, 5.0)        # wheel up/down chevrons: width, arm rise, thickness


def chevron(cx, y_top, up=True, size=STEP):
    """Corner points of a chevron spanning y_top .. y_top + rise + thickness,
    apex up (^) or down (v)."""
    w, h, t = size
    if up:
        return [(cx - w / 2, y_top + h), (cx, y_top), (cx + w / 2, y_top + h),
                (cx + w / 2, y_top + h + t), (cx, y_top + t), (cx - w / 2, y_top + h + t)]
    return [(cx - w / 2, y_top), (cx, y_top + h), (cx + w / 2, y_top),
            (cx + w / 2, y_top + t), (cx, y_top + h + t), (cx - w / 2, y_top + t)]


def wheel_steps(view, cx, wheel_top, wheel_bottom, gap=GAP):
    """btn-wheel-up and btn-wheel-down: small chevrons just above and below
    the wheel. Returns (top of the up chevron, bottom of the down chevron)."""
    w, h, t = STEP
    up_top = wheel_top - gap - h - t
    view.rounded("btn-wheel-up", [(chevron(cx, up_top, True), 1.5)])
    view.rounded("btn-wheel-down", [(chevron(cx, wheel_bottom + gap, False), 1.5)])
    return up_top, wheel_bottom + gap + h + t


def wheel_light(view, cx, y0, h, w=4.5, ident="zone-wheel"):
    """Light stripe down the middle of the wheel, drawn over it."""
    view.rect(ident, cx - w / 2, y0 + 8, w, h - 16, w / 2, "dark")


def tilt_wedges(view, cx, cy, wheel_w=22.0, h=36.0, w=11.0, r=2.5):
    """btn-tilt-left and btn-tilt-right: wedges pointing out from the wheel."""
    x = wheel_w / 2 + GAP
    view.rounded("btn-tilt-left", [([(cx - x, cy - h / 2), (cx - x, cy + h / 2), (cx - x - w, cy)], r)])
    view.rounded("btn-tilt-right", [([(cx + x, cy - h / 2), (cx + x, cy + h / 2), (cx + x + w, cy)], r)])


def pod(cx, cy, w=60.0, h=86.0, r=26.0):
    """Rounded widening of the wheel slot, room for tilt wedges."""
    return R(rounded(rect_pts(cx, cy, w, h), r))


def button_seam(view, SS, body, x_end, x_from=22.0, x_to=330.0, depth=13.0,
                hook=((24, -6), (38, 3), (43, -4))):
    """seam-button: the main button's lower edge along the top contour of a
    side view, hooking up into the contour just after x_end. Returns the line."""
    edge = lambda p: (p[:, 1] < 300) & (p[:, 0] > x_from) & (p[:, 0] < x_to)  # noqa: E731
    yc = ycurve(follow(SS, edge))
    line = follow(SS, edge, depth)
    line = line[line[:, 0] < x_end]
    end = line[-1]
    (dx0, dy0), (dx1, dy1), (dx2, dy2) = hook
    line = curve(list(line[::14]) + [end, (end[0] + dx0, end[1] + dy0), (end[0] + dx1, yc(end[0] + dx1) + dy1),
                                     (end[0] + dx2, yc(end[0] + dx2) + dy2)], closed=False)
    view.path("seam-button", R(band(line, ramp(line, 2.4, fade_in=50))) & body.grow(-1.2), "dark", False)
    return line
