"""mmo-9-side: right-handed MMO with a 3 x 3 thumb plate and a thumb rest."""
import numpy as np

from geom import R, above, band, below, curve
from parts import (GAP, LEFT, TOP, box, button_seam, channel, face_inset, glint, grid, hull, pill, poly_n,
                   ramp, rect_pts, side_base, wheel, wheel_steps)
from svgw import Doc


def build():
    doc = Doc("mmo-9-side", "Right-handed MMO mouse with a 3 x 3 thumb plate")

    # ------------------------------------------------------------ top view
    top = doc.view("top", TOP)
    S = curve([(150, 24), (196, 28), (234, 50), (254, 96), (262, 158), (267, 236), (266, 306), (254, 370),
               (226, 416), (180, 438), (128, 436), (82, 420), (50, 392), (34, 350), (32, 300), (40, 250),
               (44, 190), (48, 122), (64, 68), (100, 34)])
    rest = lambda P: 11 * np.exp(-((P[:, 1] - 335) / 52) ** 2) * (P[:, 0] < 150)   # noqa: E731
    TF = face_inset(S, 1.5, 12, 11, 8, extra=rest)
    face = R(TF)
    split = curve([(0, 240), (80, 230), (150, 218), (220, 230), (300, 240)], closed=False)
    chan = channel(150, 218)
    bed = face & above(split)
    cut = below(split - np.array([0, 2.5]))
    left = (bed & box(0, 0, 150, 460)) - chan - cut
    right = (bed & box(150, 0, 300, 460)) - chan - cut

    top.note("lighting: underglow around the base")
    top.path("zone-underglow", R(S).grow(8) - R(S).grow(1.5), "dark")
    top.note("shell: side walls (the thumb rest flares out at the rear left), top face, button bed")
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
    wheel(top, 150, 80, 66)
    wheel_steps(top, 150, 80, 146)
    pill(top, "btn-dpi-up", 150, 173, 20, 14, 5)
    pill(top, "btn-dpi-down", 150, 192, 20, 14, 5)
    top.note("lighting")
    top.rounded("zone-logo", [(poly_n(150, 352, 22, 5), 3.5), (poly_n(150, 354, 11, 5), 2)], "dark")

    # ------------------------------------------------------------ left view
    side = doc.view("left", LEFT)
    SS = curve([(534, 348), (64, 348), (38, 341), (25, 324), (21, 302), (24, 280), (34, 258), (54, 240),
                (86, 224), (132, 208), (190, 192), (252, 174), (314, 156), (374, 140), (428, 130),
                (476, 130), (518, 144), (550, 172), (568, 214), (575, 262), (571, 306), (556, 336)])
    side.note("lighting: underglow on the desk; shell: wheel, body, skirt")
    side.ellipse("zone-underglow", 298, 354, 268, 9, "dark")
    body = side_base(side, SS, skirt=[(0, 330), (300, 337), (600, 330)], wheel_at=(146, 214, 28))
    button_seam(side, SS, body, 290, x_from=22, x_to=320, depth=13)
    glint(side, "glint-hump", SS, lambda p: (p[:, 1] < 200) & (p[:, 0] > 300), 7, 6, 0.8)
    glint(side, "glint-nose", SS, lambda p: (p[:, 1] < 290) & (p[:, 0] < 170), 4.5, 3.5, 0.8)
    ledge = curve([(110, 323), (220, 318), (320, 316), (420, 318), (510, 324)], closed=False)
    side.path("rim-ledge", R(band(ledge, ramp(ledge, 3.4, 110, 110, 0.4))), "line", False)
    side.note("thumb plate: 3 x 3 keys, side-1 top front, numbered along rows")
    caps = grid(3, 3, 302, 250, 34, 26, 5.5, ang=-4)
    plate = R(hull(caps)).grow(9)
    side.path("rim-plate", plate.grow(3) - plate, "line", False)
    side.path("plate", plate, "dark")
    screws = rect_pts(302, 250, 3 * 34 + 2 * 5.5 + 9, 3 * 26 + 2 * 5.5 + 9, -4)   # plate corners
    side.circles("screws", [(x, y, 2.2, True) for x, y in screws], "line", False)
    for i, cap in enumerate(caps):
        side.rounded(f"btn-side-{i + 1}", [(cap, 5)])
    return doc
