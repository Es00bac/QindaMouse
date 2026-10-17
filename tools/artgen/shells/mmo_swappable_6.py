"""mmo-swappable-6: MMO with a swappable side plate carrying a 6-button ring."""
import math

import numpy as np
from PyQt6.QtCore import QPointF

from geom import R, above, band, below, curve
from parts import (GAP, LEFT, TOP, box, channel, face_inset, follow, glint, ramp, ring, side_base,
                   wheel, wheel_steps, ycurve)
from svgw import Doc


def tri(cx, cy, w, h, up=True):
    s = -1 if up else 1
    return [(cx, cy + s * h / 2), (cx + w / 2, cy - s * h / 2), (cx - w / 2, cy - s * h / 2)]


def build():
    doc = Doc("mmo-swappable-6", "Right-handed MMO mouse with a swappable 6-button side ring")

    # ------------------------------------------------------------ top view
    top = doc.view("top", TOP)
    S = curve([(150, 26), (190, 30), (224, 50), (244, 92), (254, 150), (262, 226), (266, 300), (258, 366),
               (232, 414), (186, 438), (132, 438), (88, 420), (60, 384), (46, 328), (42, 258), (42, 188),
               (46, 124), (62, 72), (102, 38)])
    TF = face_inset(S, 1.5, 12, 11, 8)
    face = R(TF)
    split = curve([(0, 236), (70, 232), (150, 228), (230, 232), (300, 236)], closed=False)
    chan = channel(150, 228, wide=17, y_open=46)
    bed = face & above(split)
    cut = below(split - np.array([0, 2.5]))
    left = (bed & box(0, 0, 150, 460)) - chan - cut
    right = (bed & box(150, 0, 300, 460)) - chan - cut

    top.note("shell: shadow, side walls, top face, dark bed under the buttons")
    top.path("shadow", R(S + np.array([2, 5])), "dark", False)
    top.path("shell", R(S), "dark")
    top.path("face", face, "body")
    top.path("bed", bed, "dark", False)
    top.note("light")
    glint(top, "rim-face", TF, lambda p: (p[:, 0] < 150) & (p[:, 1] > 250) & (p[:, 1] < 425), 2.2, 2.6,
          0.7, "line", 0.2)
    glint(top, "glint-palm", TF, lambda p: (p[:, 0] > 160) & (p[:, 1] > 250) & (p[:, 1] < 430), 11, 6.5, 0.9)
    top.note("buttons")
    top.path("btn-left", left.grow(-GAP / 2).opened(4))
    top.path("btn-right", right.grow(-GAP / 2).opened(4))
    wheel(top, 150, 80, 68)
    wheel_steps(top, 150, 80, 148)
    top.rounded("btn-dpi-up", [(tri(150, 176.5, 26, 17, True), 4)])
    top.rounded("btn-dpi-down", [(tri(150, 198.5, 26, 17, False), 4)])
    top.note("lighting")
    top.circles("zone-logo", [(150, 350, 21, True), (150, 350, 13, False), (150, 350, 5, True)], "dark")

    # ------------------------------------------------------------ left view
    side = doc.view("left", LEFT)
    SS = curve([(530, 348), (66, 348), (40, 341), (27, 324), (23, 302), (26, 280), (36, 259), (56, 241),
                (88, 226), (134, 211), (192, 194), (254, 174), (314, 152), (370, 134), (420, 123),
                (466, 122), (508, 133), (542, 157), (564, 194), (575, 240), (575, 288), (566, 322),
                (550, 340)])
    side.note("shell: ground shadow, wheel, body, skirt")
    body = side_base(side, SS, ground=(300, 354, 268, 7), skirt=[(0, 330), (300, 337), (600, 330)],
                     wheel_at=(146, 214, 28))
    top_edge = lambda p: (p[:, 1] < 300) & (p[:, 0] > 22) & (p[:, 0] < 300)  # noqa: E731
    yc = ycurve(follow(SS, top_edge))
    line = follow(SS, top_edge, 13)
    line = line[line[:, 0] < 290]
    end = line[-1]
    line = curve(list(line[::14]) + [end, (end[0] + 24, end[1] - 6), (end[0] + 38, yc(end[0] + 38) + 3),
                                     (end[0] + 43, yc(end[0] + 43) - 4)], closed=False)
    side.path("seam-button", R(band(line, ramp(line, 2.4, fade_in=50))) & body.grow(-1.2), "dark", False)
    glint(side, "glint-hump", SS, lambda p: (p[:, 1] < 200) & (p[:, 0] > 300), 7, 6, 0.8)
    glint(side, "glint-nose", SS, lambda p: (p[:, 1] < 290) & (p[:, 0] < 170), 4.5, 3.5, 0.8)
    ledge = curve([(120, 322), (220, 318), (320, 317), (420, 319), (500, 324)], closed=False)
    side.path("rim-ledge", R(band(ledge, ramp(ledge, 3, 120, 120, 0.4))), "line", False)
    side.note("swappable plate: 6 keys in a ring, side-1 top front, then clockwise")
    cx, cy = 300, 250
    side.circles("rim-plate", [(cx, cy, 69, True), (cx, cy, 65, False)], "line", False)
    side.circle("plate", cx, cy, 65, "dark")
    annulus = ring(cx, cy, 58, 22)
    rays = []
    for k in range(6):
        a = math.radians(-150 + 60 * k)
        rays.append(band(np.array([[cx, cy], [cx + 80 * math.cos(a), cy + 80 * math.sin(a)]]), GAP))
    keys = annulus - R(*rays)
    pieces = keys.polys()
    centres = []
    for k in range(6):
        a = math.radians(-120 + 60 * k)
        centres.append((cx + 40 * math.cos(a), cy + 40 * math.sin(a)))
    for k, (kx, ky) in enumerate(centres):
        piece = next(p for p in pieces if R(p).qp.contains(QPointF(kx, ky)))
        side.path(f"btn-side-{k + 1}", R(piece).opened(4))
    side.circle("hub", cx, cy, 15, "body")
    side.circle("hub-glint", cx - 4, cy - 4, 5, "glass", False)
    return doc

