"""mmo-12-side-g-shift: wide MMO, 12-button side grid, G-shift, tilt wheel, DPI switch."""
import numpy as np

from geom import R, above, band, below, curve
from parts import (GAP, LEFT, TOP, box, channel, cluster, face_inset, follow, glint, grid, pill,
                   poly_n, ramp, right_of, side_base, wheel, wheel_steps, ycurve)
from svgw import Doc


def build():
    doc = Doc("mmo-12-side-g-shift",
              "Wide right-handed MMO mouse: 12-button side grid, G-shift button, tilt wheel")

    # ------------------------------------------------------------ top view
    top = doc.view("top", TOP)
    S = curve([(148, 22), (196, 25), (238, 40), (262, 76), (272, 130), (275, 200), (272, 270),
               (264, 335), (246, 390), (214, 426), (168, 440), (120, 436), (82, 414), (57, 374),
               (43, 316), (37, 250), (37, 180), (41, 112), (55, 62), (90, 30)])
    TF = face_inset(S, 1.5, 12, 12, 7)
    face = R(TF)
    cx = 140
    split = curve([(0, 248), (80, 236), (cx, 226), (210, 233), (300, 247)], closed=False)
    chan = channel(cx, 226, wide=28, y_open=40, ramp=30)
    bed = face & above(split)
    cut = below(split - np.array([0, 2.5]))
    inner = curve([(214, 0), (219, 50), (228, 110), (234, 170), (236, 240), (235, 300)], closed=False)
    gshift = bed & right_of(inner) - cut
    left = (bed & box(0, 0, cx, 460)) - chan - cut
    right = (bed & box(cx, 0, 300, 460)) - chan - cut - gshift

    top.note("shell: shadow, side walls, top face, dark bed under the buttons")
    top.path("shadow", R(S + np.array([2, 5])), "dark", False)
    top.path("shell", R(S), "dark")
    top.path("face", face, "body")
    top.path("bed", bed, "dark", False)
    top.note("light")
    glint(top, "rim-face", TF, lambda p: (p[:, 0] < 150) & (p[:, 1] > 255) & (p[:, 1] < 425), 2.2, 2.6,
          0.7, "line", 0.2)
    glint(top, "glint-palm", TF, lambda p: (p[:, 0] > 160) & (p[:, 1] > 260) & (p[:, 1] < 430), 11, 6.5, 0.9)
    top.note("buttons")
    top.path("btn-left", left.grow(-GAP / 2).opened(4))
    top.path("btn-right", right.grow(-GAP / 2).opened(4))
    top.path("btn-g-shift", gshift.grow(-GAP / 2).opened(5))
    wheel(top, cx, 80, 66)
    wheel_steps(top, cx, 80, 146)
    pill(top, "btn-tilt-left", cx - 19.5, 113, 9, 44, 4.5)
    pill(top, "btn-tilt-right", cx + 19.5, 113, 9, 44, 4.5)
    pill(top, "btn-dpi", cx, 175, 22, 18, 6)
    pill(top, "btn-profile", cx, 198, 18, 12, 6)
    top.note("lighting")
    top.rounded("zone-logo", [(poly_n(152, 352, 24, 4), 4), (poly_n(152, 352, 14, 4), 2.5)], "dark")

    # ------------------------------------------------------------ left view
    side = doc.view("left", LEFT)
    SS = curve([(546, 348), (58, 348), (34, 340), (22, 322), (18, 300), (21, 276), (32, 254), (54, 237),
                (92, 223), (148, 209), (214, 194), (282, 178), (348, 162), (410, 149), (464, 142),
                (508, 145), (544, 160), (566, 188), (578, 228), (581, 272), (575, 312), (561, 337)])
    side.note("shell: ground shadow, wheel, body, skirt")
    body = side_base(side, SS, ground=(300, 354, 270, 7), skirt=[(0, 330), (300, 337), (600, 330)],
                     wheel_at=(140, 222, 27))
    top_edge = lambda p: (p[:, 1] < 300) & (p[:, 0] > 22) & (p[:, 0] < 330)  # noqa: E731
    yc = ycurve(follow(SS, top_edge))
    line = follow(SS, top_edge, 13)
    line = line[line[:, 0] < 318]
    end = line[-1]
    line = curve(list(line[::14]) + [end, (end[0] + 24, end[1] - 6), (end[0] + 38, yc(end[0] + 38) + 3),
                                     (end[0] + 43, yc(end[0] + 43) - 4)], closed=False)
    side.path("seam-button", R(band(line, ramp(line, 2.4, fade_in=50))) & body.grow(-1.2), "dark", False)
    glint(side, "glint-hump", SS, lambda p: (p[:, 1] < 200) & (p[:, 0] > 320), 7, 6, 0.8)
    glint(side, "glint-nose", SS, lambda p: (p[:, 1] < 290) & (p[:, 0] < 170), 4.5, 3.5, 0.8)
    ledge = curve([(110, 322), (220, 318), (330, 317), (430, 319), (510, 324)], closed=False)
    side.path("rim-ledge", R(band(ledge, ramp(ledge, 3, 120, 120, 0.4))), "line", False)
    side.note("side grid: 3 columns x 4 rows of leaning keys, side-1 top front, numbered along rows")
    caps = grid(3, 4, 332, 256, 39, 24.5, 5.5, ang=-6, skew=14, r=5)
    cluster(side, "well-grid", caps, zone="zone-side")
    for i, cap in enumerate(caps):
        side.rounded(f"btn-side-{i + 1}", [(cap, 5)])
    return doc

