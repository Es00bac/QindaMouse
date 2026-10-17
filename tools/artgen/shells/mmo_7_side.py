"""mmo-7-side: right-handed MMO with 7 side keys in two staggered columns."""
import math

import numpy as np

from geom import R, above, band, below, curve
from parts import (GAP, LEFT, TOP, box, channel, face_inset, follow, glint, hull, pill, ramp, rect_pts,
                   side_base, wheel, wheel_steps, ycurve)
from svgw import Doc


def build():
    doc = Doc("mmo-7-side", "Right-handed MMO mouse with 7 side keys in two staggered columns")

    # ------------------------------------------------------------ top view
    top = doc.view("top", TOP)
    S = curve([(150, 24), (204, 30), (240, 58), (256, 110), (262, 180), (264, 260), (262, 330), (250, 388),
               (216, 426), (150, 440), (92, 428), (60, 392), (48, 330), (46, 250), (46, 180), (50, 112),
               (66, 60), (100, 32)])
    TF = face_inset(S, 1.5, 12, 11, 8)
    face = R(TF)
    split = curve([(0, 226), (60, 228), (120, 238), (150, 242), (180, 238), (240, 228), (300, 226)],
                  closed=False)
    chan = channel(150, 242, wide=15, y_open=44)
    bed = face & above(split)
    cut = below(split - np.array([0, 2.5]))
    left = (bed & box(0, 0, 150, 460)) - chan - cut
    right = (bed & box(150, 0, 300, 460)) - chan - cut

    top.note("shell: shadow, side walls, top face, dark bed under the buttons")
    top.path("shadow", R(S + np.array([2, 5])), "dark", False)
    top.path("shell", R(S), "dark")
    top.path("face", face, "body")
    top.path("bed", bed, "dark", False)
    top.note("light and trim")
    glint(top, "rim-face", TF, lambda p: (p[:, 0] < 150) & (p[:, 1] > 250) & (p[:, 1] < 425), 2.2, 2.6,
          0.7, "line", 0.2)
    glint(top, "glint-palm", TF, lambda p: (p[:, 0] > 160) & (p[:, 1] > 255) & (p[:, 1] < 430), 11, 6.5, 0.9)
    spine = curve([(150, 262), (150, 300)], closed=False)
    top.path("trim-spine", R(band(spine, ramp(spine, 3, 14, 14, 0.6))), "accent", False)
    top.note("buttons")
    top.path("btn-left", left.grow(-GAP / 2).opened(4))
    top.path("btn-right", right.grow(-GAP / 2).opened(4))
    wheel(top, 150, 78, 68)
    wheel_steps(top, 150, 78, 146)
    pill(top, "btn-dpi-up", 150, 173.5, 20, 15, 5)
    pill(top, "btn-dpi-down", 150, 193.5, 20, 15, 5)
    top.note("lighting")
    chev = [(150, 318), (178, 346), (178, 372), (150, 346), (122, 372), (122, 346)]
    top.rounded("zone-logo", [(chev, 3)], "dark")

    # ------------------------------------------------------------ left view
    side = doc.view("left", LEFT)
    SS = curve([(528, 348), (62, 348), (37, 341), (24, 323), (20, 300), (24, 278), (35, 257), (56, 239),
                (90, 223), (138, 207), (198, 189), (262, 170), (326, 150), (386, 134), (438, 126),
                (482, 128), (520, 142), (550, 168), (568, 204), (578, 252), (580, 300), (572, 336)])
    side.note("shell: ground shadow, wheel, body, skirt")
    body = side_base(side, SS, ground=(300, 354, 270, 7), skirt=[(0, 330), (300, 337), (600, 330)],
                     wheel_at=(144, 214, 28))
    top_edge = lambda p: (p[:, 1] < 300) & (p[:, 0] > 22) & (p[:, 0] < 300)  # noqa: E731
    yc = ycurve(follow(SS, top_edge))
    line = follow(SS, top_edge, 13)
    line = line[line[:, 0] < 300]
    end = line[-1]
    line = curve(list(line[::14]) + [end, (end[0] + 24, end[1] - 6), (end[0] + 38, yc(end[0] + 38) + 3),
                                     (end[0] + 43, yc(end[0] + 43) - 4)], closed=False)
    side.path("seam-button", R(band(line, ramp(line, 2.4, fade_in=50))) & body.grow(-1.2), "dark", False)
    glint(side, "glint-hump", SS, lambda p: (p[:, 1] < 200) & (p[:, 0] > 300), 7, 6, 0.8)
    glint(side, "glint-nose", SS, lambda p: (p[:, 1] < 290) & (p[:, 0] < 170), 4.5, 3.5, 0.8)
    ledge = curve([(120, 322), (220, 318), (320, 317), (420, 319), (500, 324)], closed=False)
    side.path("rim-ledge", R(band(ledge, ramp(ledge, 3, 120, 120, 0.4))), "line", False)
    side.note("7 keys: front column side-1, 3, 5, 7; rear column side-2, 4, 6 (staggered)")
    kw, kh, g, ang = 52, 26, 5, -8
    cx, cy = 304, 250
    c, s = math.cos(math.radians(ang)), math.sin(math.radians(ang))
    caps = []
    for k in range(7):
        col = k % 2
        row = k / 2.0
        dx = (col - 0.5) * (kw + g)
        dy = (row - 1.5) * (kh + g)
        caps.append(rect_pts(cx + c * dx - s * dy, cy + s * dx + c * dy, kw, kh, ang))
    well = (R(hull(caps[0::2])).grow(6) | R(hull(caps[1::2])).grow(6)).smooth(7)
    side.path("rim-keys", well.grow(2.5) - well, "line", False)
    side.path("well-keys", well, "dark")
    for i, cap in enumerate(caps):
        side.rounded(f"btn-side-{i + 1}", [(cap, 6)])
    return doc

