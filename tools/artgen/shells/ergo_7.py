"""ergo-7: classic right-handed ergonomic gaming mouse with a tilting, lit wheel."""
import numpy as np

from geom import R, above, band, below, curve
from parts import (GAP, LEFT, TOP, box, channel, face_inset, follow, glint, pill, pod, poly_n, ramp,
                   side_base, tilt_wedges, wheel, wheel_light, wheel_steps, ycurve)
from svgw import Doc


def build():
    doc = Doc("ergo-7", "Right-handed ergonomic gaming mouse with thumb buttons and a sniper button")

    # ------------------------------------------------------------ top view
    top = doc.view("top", TOP)
    S = curve([(146, 24), (192, 28), (230, 46), (252, 86), (262, 146), (268, 220), (268, 296), (258, 360),
               (232, 408), (190, 434), (140, 438), (96, 422), (70, 390), (58, 346), (55, 296), (59, 246),
               (62, 196), (59, 146), (60, 98), (73, 56), (104, 32)])
    TF = face_inset(S, 1.5, 12, 10, 8)
    face = R(TF)
    cx = 148
    split = curve([(0, 250), (70, 244), (cx, 238), (220, 244), (300, 254)], closed=False)
    chan = (channel(cx, 238, wide=15, y_open=44) | pod(cx, 112)).closed(6)   # pod: tilt wedges
    bed = face & above(split)
    cut = below(split - np.array([0, 2.5]))
    left = (bed & box(0, 0, cx, 460)) - chan - cut
    right = (bed & box(cx, 0, 300, 460)) - chan - cut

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
    wheel(top, cx, 78, 68)
    tilt_wedges(top, cx, 112)
    wheel_steps(top, cx, 78, 146)
    top.note("behind the wheel: scroll mode, DPI up, DPI down, profile")
    top.rect("btn-scroll-mode", cx - 8, 166, 16, 10, 4)
    pill(top, "btn-dpi-up", cx, 186, 18, 12, 5)
    pill(top, "btn-dpi-down", cx, 202, 18, 12, 5)
    top.circle("btn-profile", cx, 218, 6)
    top.note("lighting")
    wheel_light(top, cx, 78, 68)
    top.rounded("zone-logo", [(poly_n(158, 344, 27, 3), 5), (poly_n(158, 349, 12, 3), 2.5)], "dark")

    # ------------------------------------------------------------ left view
    side = doc.view("left", LEFT)
    SS = curve([(526, 346), (70, 346), (44, 340), (30, 324), (26, 302), (30, 280), (42, 260), (64, 242),
                (100, 226), (150, 210), (210, 192), (272, 172), (332, 152), (390, 136), (440, 128),
                (486, 132), (524, 150), (552, 182), (568, 226), (572, 274), (566, 314), (550, 338)])
    side.note("shell: ground shadow, wheel, body, skirt")
    body = side_base(side, SS, ground=(300, 352, 262, 7), skirt=[(0, 330), (300, 336), (600, 330)],
                     wheel_at=(148, 212, 28))
    top_edge = lambda p: (p[:, 1] < 300) & (p[:, 0] > 26) & (p[:, 0] < 300)  # noqa: E731
    yc = ycurve(follow(SS, top_edge))
    line = follow(SS, top_edge, 13)
    line = line[line[:, 0] < 296]
    end = line[-1]
    line = curve(list(line[::14]) + [end, (end[0] + 24, end[1] - 6), (end[0] + 38, yc(end[0] + 38) + 3),
                                     (end[0] + 43, yc(end[0] + 43) - 4)], closed=False)
    side.path("seam-button", R(band(line, ramp(line, 2.4, fade_in=50))) & body.grow(-1.2), "dark", False)
    glint(side, "glint-hump", SS, lambda p: (p[:, 1] < 200) & (p[:, 0] > 300), 7, 6, 0.8)
    glint(side, "glint-nose", SS, lambda p: (p[:, 1] < 290) & (p[:, 0] < 170), 4.5, 3.5, 0.8)
    side.note("thumb buttons follow the button seam; sniper sits ahead of them by the thumb tip")
    thumb = follow(SS, lambda p: (p[:, 1] < 300) & (p[:, 0] > 150) & (p[:, 0] < 372), 41)
    xs = thumb[:, 0]
    fwd = thumb[(xs > 158) & (xs < 262)]
    back = thumb[(xs > 268) & (xs < 366)]
    side.path("well-thumb", R(band(thumb[(xs > 152) & (xs < 372)], 38)).opened(13), "dark")
    side.path("btn-forward", R(band(fwd, 28)).opened(10))
    side.path("btn-back", R(band(back, 28)).opened(10))
    side.ellipse("well-sniper", 112, 266, 19.5, 14.5, "dark", False)
    side.ellipse("btn-sniper", 112, 266, 15.5, 10.5)
    strip = curve([(64, 321), (160, 316), (300, 314), (440, 316), (540, 322)], closed=False)
    side.note("lighting: strip along the thumb side")
    side.path("zone-strip", R(band(strip, ramp(strip, 5, 30, 30, 1.2))), "dark")
    return doc

