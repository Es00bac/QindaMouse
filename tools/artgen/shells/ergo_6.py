"""ergo-6: right-handed ergonomic mouse with two thumb buttons and a DPI target key."""
import numpy as np

from geom import R, above, band, below, curve
from parts import (GAP, LEFT, TOP, box, button_seam, channel, face_inset, follow, glint, pill, poly_n,
                   ramp, rect_pts, side_base, wheel, wheel_light, wheel_steps)
from svgw import Doc


def build():
    doc = Doc("ergo-6", "Right-handed ergonomic mouse with thumb buttons and a DPI target key")

    # ------------------------------------------------------------ top view
    top = doc.view("top", TOP)
    S = curve([(148, 22), (186, 25), (220, 40), (244, 74), (257, 126), (265, 192), (271, 262), (270, 326),
               (258, 380), (232, 418), (190, 438), (140, 440), (98, 426), (70, 396), (56, 352), (52, 300),
               (54, 248), (58, 196), (60, 144), (64, 96), (78, 58), (108, 32)])
    TF = face_inset(S, 1.5, 12, 10, 8)
    face = R(TF)
    cx = 148
    split = curve([(0, 240), (70, 232), (cx, 224), (220, 230), (300, 242)], closed=False)
    chan = channel(cx, 224, wide=14, y_open=44)
    bed = face & above(split)
    cut = below(split - np.array([0, 2.5]))
    left = (bed & box(0, 0, cx, 460)) - chan - cut
    right = (bed & box(cx, 0, 300, 460)) - chan - cut

    top.note("lighting: underglow around the base")
    top.path("zone-underglow", R(S).grow(8) - R(S).grow(1.5), "dark")
    top.note("shell: side walls, top face, dark bed under the buttons")
    top.path("shell", R(S), "dark")
    top.path("face", face, "body")
    top.path("bed", bed, "dark", False)
    top.note("light")
    glint(top, "rim-face", TF, lambda p: (p[:, 0] < 150) & (p[:, 1] > 255) & (p[:, 1] < 425), 2.2, 2.6,
          0.7, "line", 0.2)
    glint(top, "glint-palm", TF, lambda p: (p[:, 0] > 165) & (p[:, 1] > 250) & (p[:, 1] < 430), 11, 6.5, 0.9)
    top.note("buttons; btn-dpi is optional")
    top.path("btn-left", left.grow(-GAP / 2).opened(4))
    top.path("btn-right", right.grow(-GAP / 2).opened(4))
    wheel(top, cx, 80, 64, w=20)
    wheel_steps(top, cx, 80, 144)
    pill(top, "btn-dpi", cx, 176, 16, 18, 6)
    top.note("lighting: wheel, DPI indicator LED, palm badge")
    wheel_light(top, cx, 80, 64)
    top.circle("zone-dpi", cx, 197, 4.2, "dark")
    shield = [(158, 330), (180, 338), (176, 364), (158, 378), (140, 364), (136, 338)]
    top.rounded("zone-logo", [(shield, 4), (poly_n(158, 352, 8, 6), 1.5)], "dark")

    # ------------------------------------------------------------ left view
    side = doc.view("left", LEFT)
    SS = curve([(532, 346), (66, 346), (40, 340), (27, 325), (23, 304), (27, 284), (38, 266), (58, 250),
                (92, 236), (140, 222), (200, 206), (264, 188), (326, 168), (384, 150), (432, 138),
                (476, 136), (514, 148), (544, 176), (562, 216), (570, 262), (566, 306), (552, 334)])
    side.note("lighting: underglow on the desk; shell: wheel, body, skirt")
    side.ellipse("zone-underglow", 298, 352, 264, 9, "dark")
    body = side_base(side, SS, skirt=[(0, 330), (300, 336), (600, 330)], wheel_at=(146, 218, 27))
    button_seam(side, SS, body, 300, x_from=24, x_to=330, depth=13)
    glint(side, "glint-hump", SS, lambda p: (p[:, 1] < 200) & (p[:, 0] > 320), 7, 6, 0.8)
    glint(side, "glint-nose", SS, lambda p: (p[:, 1] < 290) & (p[:, 0] < 170), 4.5, 3.5, 0.8)
    ledge = curve([(120, 322), (220, 318), (320, 317), (420, 319), (500, 324)], closed=False)
    side.path("rim-ledge", R(band(ledge, ramp(ledge, 3, 120, 120, 0.4))), "line", False)
    side.note("thumb buttons under the seam; DPI target key at the front of the thumb area")
    thumb = follow(SS, lambda p: (p[:, 1] < 300) & (p[:, 0] > 150) & (p[:, 0] < 380), 38)
    xs = thumb[:, 0]
    side.path("well-thumb", R(band(thumb[(xs > 160) & (xs < 372)], 36)).opened(13), "dark")
    side.path("btn-forward", R(band(thumb[(xs > 166) & (xs < 264)], 26)).opened(10))
    side.path("btn-back", R(band(thumb[(xs > 270) & (xs < 366)], 26)).opened(10))
    target = rect_pts(118, 272, 24, 15, -14)
    side.path("well-target", R(target).grow(3.5).opened(4), "dark", False)
    side.rounded("btn-dpi-target", [(target, 5)])
    return doc
