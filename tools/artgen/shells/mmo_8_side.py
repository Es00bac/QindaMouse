"""mmo-8-side: large right-handed MMO; two long thumb keys over a 3 x 2 key block."""
import numpy as np

from geom import R, above, band, below, curve
from parts import (GAP, LEFT, TOP, box, button_seam, channel, face_inset, follow, glint, grid, hull, pill,
                   poly_n, ramp, side_base, wheel, wheel_light, wheel_steps)
from svgw import Doc


def build():
    doc = Doc("mmo-8-side", "Large right-handed MMO mouse with two long thumb keys and six side keys")

    # ------------------------------------------------------------ top view
    top = doc.view("top", TOP)
    S = curve([(150, 22), (194, 26), (230, 44), (250, 82), (262, 136), (272, 200), (280, 270), (280, 336),
               (266, 392), (236, 428), (188, 444), (134, 442), (90, 424), (62, 390), (46, 340), (40, 280),
               (40, 210), (43, 140), (54, 82), (80, 42), (112, 26)])
    TF = face_inset(S, 1.5, 12, 12, 9)
    face = R(TF)
    split = curve([(0, 246), (80, 236), (150, 222), (220, 236), (300, 250)], closed=False)
    chan = channel(150, 222, wide=16)
    bed = face & above(split)
    cut = below(split - np.array([0, 2.5]))
    left = (bed & box(0, 0, 150, 460)) - chan - cut
    right = (bed & box(150, 0, 300, 460)) - chan - cut

    top.note("shell: shadow, side walls, top face, dark bed under the buttons")
    top.path("shadow", R(S + np.array([2, 5])), "dark", False)
    top.path("shell", R(S), "dark")
    top.path("face", face, "body")
    top.path("bed", bed, "dark", False)
    top.note("rubber grip along the right flank, light")
    grip_edge = follow(TF, lambda p: (p[:, 0] > 200) & (p[:, 1] > 262) & (p[:, 1] < 404), 9)
    grip = R(band(grip_edge, ramp(grip_edge, 15, 30, 30, 2)))
    top.path("grip-right", grip, "dark", False)
    slits = []
    for k in range(1, len(grip_edge) - 1, max(1, len(grip_edge) // 9)):
        p = grip_edge[k]
        slits.append(band(np.array([p + (-4.5, 3), p + (4.5, -3)]), 1.4))
    top.path("rim-grip", R(*slits) & grip.grow(-2), "line", False)
    glint(top, "rim-face", TF, lambda p: (p[:, 0] < 150) & (p[:, 1] > 255) & (p[:, 1] < 430), 2.2, 2.6,
          0.7, "line", 0.2)
    glint(top, "glint-palm", TF, lambda p: (p[:, 0] > 150) & (p[:, 0] < 200) & (p[:, 1] > 400), 8, 5, 0.9)
    top.note("buttons")
    top.path("btn-left", left.grow(-GAP / 2).opened(4))
    top.path("btn-right", right.grow(-GAP / 2).opened(4))
    wheel(top, 150, 80, 68)
    wheel_steps(top, 150, 80, 148)
    pill(top, "btn-dpi", 150, 180, 22, 16, 6)
    top.note("lighting: wheel, palm badge")
    wheel_light(top, 150, 80, 68)
    badge = [(130, 330), (170, 330), (150, 364)]
    top.rounded("zone-logo", [(badge, 5), ([(141, 337), (159, 337), (150, 352)], 2)], "dark")

    # ------------------------------------------------------------ left view
    side = doc.view("left", LEFT)
    SS = curve([(540, 350), (62, 350), (36, 343), (22, 326), (17, 302), (20, 278), (30, 254), (50, 232),
                (82, 212), (126, 194), (184, 176), (248, 158), (312, 140), (372, 124), (428, 114),
                (478, 114), (522, 128), (554, 156), (572, 198), (580, 248), (578, 298), (568, 332)])
    side.note("shell: ground shadow, wheel, body, skirt")
    body = side_base(side, SS, ground=(300, 356, 270, 7), skirt=[(0, 332), (300, 339), (600, 332)],
                     wheel_at=(144, 206, 28))
    button_seam(side, SS, body, 384, x_from=20, x_to=420, depth=13)
    glint(side, "glint-hump", SS, lambda p: (p[:, 1] < 190) & (p[:, 0] > 380), 7, 6, 0.8)
    glint(side, "glint-nose", SS, lambda p: (p[:, 1] < 290) & (p[:, 0] < 170), 4.5, 3.5, 0.8)
    side.note("thumb panel: side-1 forward and side-2 back along the top, side-3..8 in rows of two")
    long = follow(SS, lambda p: (p[:, 1] < 300) & (p[:, 0] > 140) & (p[:, 0] < 390), 36)
    xs = long[:, 0]
    keys = [R(band(long[(xs > 156) & (xs < 262)], 24)).opened(9),
            R(band(long[(xs > 268) & (xs < 374)], 24)).opened(9)]
    caps = grid(2, 3, 268, 262, 50, 23, 5.5, ang=-7)
    well = (R(band(long[(xs > 150) & (xs < 380)], 34)).opened(13) | R(hull(caps)).grow(6)).smooth(8)
    side.path("rim-panel", well.grow(2.5) - well, "line", False)
    side.path("well-panel", well, "dark")
    side.path("btn-side-1", keys[0])
    side.path("btn-side-2", keys[1])
    for i, cap in enumerate(caps):
        side.rounded(f"btn-side-{i + 3}", [(cap, 5)])
    side.note("lighting: side light along the thumb rest")
    strip = curve([(120, 322), (240, 318), (360, 318), (470, 323)], closed=False)
    side.path("zone-side", R(band(strip, ramp(strip, 5, 34, 34, 1.2))), "dark")
    return doc
