"""mmo-12-side: right-handed MMO, 12-button side grid, fire key, DPI up/down, profile."""
import numpy as np

from geom import R, above, band, below, curve
from parts import (GAP, LEFT, TOP, box, channel, cluster, face_inset, follow, glint, grid, pill,
                   poly_n, ramp, side_base, wheel, wheel_steps, ycurve)
from svgw import Doc


def build():
    doc = Doc("mmo-12-side", "Right-handed MMO mouse with a 12-button side grid")

    # ------------------------------------------------------------ top view
    top = doc.view("top", TOP)
    S = curve([(150, 24), (198, 29), (236, 52), (255, 98), (262, 160), (267, 240), (267, 310),
               (255, 372), (225, 418), (178, 438), (128, 436), (86, 418), (58, 380), (46, 320),
               (42, 250), (42, 180), (47, 118), (63, 66), (100, 34)])
    TF = face_inset(S, 1.5, 12, 12, 8)
    face = R(TF)
    split = curve([(0, 242), (80, 230), (150, 216), (220, 230), (300, 242)], closed=False)
    chan = channel(150, 216)
    bed = face & above(split)
    fire_line = follow(TF, lambda p: (p[:, 0] < 150) & (p[:, 1] > 90) & (p[:, 1] < 182), 8.5)
    fire = R(band(fire_line, 13)).opened(6)
    cut = below(split - np.array([0, 2.5]))
    left = (bed & box(0, 0, 150, 460)) - chan - fire.grow(GAP / 2) - cut
    right = (bed & box(150, 0, 300, 460)) - chan - cut

    top.note("shell: shadow, side walls, top face, dark bed under the buttons")
    top.path("shadow", R(S + np.array([2, 5])), "dark", False)
    top.path("shell", R(S), "dark")
    top.path("face", face, "body")
    top.path("bed", bed, "dark", False)
    top.note("light: rim along the left of the palm, glints on the hump")
    glint(top, "rim-face", TF, lambda p: (p[:, 0] < 150) & (p[:, 1] > 250) & (p[:, 1] < 425), 2.2, 2.6,
          0.7, "line", 0.2)
    glint(top, "glint-palm", TF, lambda p: (p[:, 0] > 160) & (p[:, 1] > 250) & (p[:, 1] < 430), 11, 6.5, 0.9)
    top.note("buttons")
    top.path("btn-left", left.grow(-GAP / 2).opened(4))
    top.path("btn-right", right.grow(-GAP / 2).opened(4))
    top.path("btn-fire", fire)
    wheel(top, 150, 78, 68)
    wheel_steps(top, 150, 78, 146)
    pill(top, "btn-dpi-up", 150, 173, 20, 14, 5)
    pill(top, "btn-dpi-down", 150, 192, 20, 14, 5)
    pill(top, "btn-profile", 150, 234.5, 32, 13, well=2.5)
    top.note("lighting")
    top.rounded("zone-logo", [(poly_n(150, 350, 22, 6), 3), (poly_n(150, 350, 13, 6), 2)], "dark")

    # ------------------------------------------------------------ left view
    side = doc.view("left", LEFT)
    SS = curve([(530, 348), (66, 348), (40, 342), (26, 326), (21, 304), (23, 282), (32, 260), (50, 241),
                (78, 225), (120, 209), (176, 193), (240, 175), (300, 157), (360, 139), (416, 127),
                (470, 126), (518, 139), (552, 167), (572, 211), (578, 262), (573, 308), (558, 336)])
    side.note("shell: ground shadow, wheel, body, skirt")
    body = side_base(side, SS, ground=(300, 354, 268, 7), skirt=[(0, 330), (300, 337), (600, 330)],
                     wheel_at=(144, 216, 28))
    top_edge = lambda p: (p[:, 1] < 300) & (p[:, 0] > 22) & (p[:, 0] < 300)  # noqa: E731
    yc = ycurve(follow(SS, top_edge))
    line = follow(SS, top_edge, 13)
    line = line[line[:, 0] < 296]
    end = line[-1]
    line = curve(list(line[::14]) + [end, (end[0] + 24, end[1] - 6), (end[0] + 38, yc(end[0] + 38) + 3),
                                     (end[0] + 43, yc(end[0] + 43) - 4)], closed=False)
    side.path("seam-button", R(band(line, ramp(line, 2.4, fade_in=50))) & body.grow(-1.2), "dark", False)
    glint(side, "glint-hump", SS, lambda p: (p[:, 1] < 200) & (p[:, 0] > 300), 7, 6, 0.8)
    glint(side, "glint-nose", SS, lambda p: (p[:, 1] < 290) & (p[:, 0] < 170), 4.5, 3.5, 0.8)
    ledge = curve([(120, 322), (220, 318), (320, 317), (420, 319), (500, 324)], closed=False)
    side.path("rim-ledge", R(band(ledge, ramp(ledge, 3, 120, 120, 0.4))), "line", False)
    side.note("side grid: 3 columns x 4 rows, side-1 top front, numbered along rows")
    caps = grid(3, 4, 303, 246, 38, 24, 5, ang=-5)
    cluster(side, "well-grid", caps)
    for i, cap in enumerate(caps):
        side.rounded(f"btn-side-{i + 1}", [(cap, 5)])
    return doc

