"""sym-6: symmetric lightweight esports mouse, solid shell, thumb buttons on the left."""
import numpy as np

from geom import R, above, band, below, curve
from parts import (GAP, LEFT, TOP, box, button_seam, channel, face_inset, follow, glint, pill, ramp,
                   side_base, wheel, wheel_steps)
from svgw import Doc


def sym(half):
    """Closed outline from its right half (front centre to back centre)."""
    mirror = [(300 - x, y) for x, y in reversed(half[1:-1])]
    return half + mirror


def stadium(cx, cy, w, h):
    return [(cx - w / 2, cy - h / 2), (cx + w / 2, cy - h / 2), (cx + w / 2, cy + h / 2), (cx - w / 2, cy + h / 2)]


def build():
    doc = Doc("sym-6", "Symmetric lightweight mouse with a solid shell and two thumb buttons")

    # ------------------------------------------------------------ top view
    top = doc.view("top", TOP)
    S = curve(sym([(150, 28), (186, 31), (216, 46), (236, 82), (245, 136), (249, 204), (251, 274),
                   (246, 340), (229, 392), (196, 425), (150, 436)]))
    TF = face_inset(S, 1.5, 11, 9, 9)
    face = R(TF)
    split = curve([(0, 226), (70, 222), (150, 216), (230, 222), (300, 226)], closed=False)
    chan = channel(150, 216, wide=14, y_open=46)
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
    glint(top, "rim-face", TF, lambda p: (p[:, 0] < 150) & (p[:, 1] > 245) & (p[:, 1] < 420), 2.2, 2.6,
          0.7, "line", 0.2)
    glint(top, "glint-palm", TF, lambda p: (p[:, 0] > 160) & (p[:, 1] > 245) & (p[:, 1] < 425), 11, 6.5, 0.9)
    top.note("buttons; btn-dpi is optional (many of these mice have it underneath)")
    top.path("btn-left", left.grow(-GAP / 2).opened(4))
    top.path("btn-right", right.grow(-GAP / 2).opened(4))
    wheel(top, 150, 80, 64, w=20)
    wheel_steps(top, 150, 80, 144)
    pill(top, "btn-dpi", 150, 175, 14, 18, 7)
    top.note("lighting: DPI indicator LED behind the DPI key, badge on the palm")
    top.circle("zone-dpi", 150, 196, 4.2, "dark")
    top.rounded("zone-logo", [(stadium(150, 352, 36, 16), 8), (stadium(150, 352, 24, 5), 2.5)], "dark")

    # ------------------------------------------------------------ left view
    side = doc.view("left", LEFT)
    SS = curve([(526, 346), (72, 346), (46, 340), (31, 325), (26, 304), (29, 284), (40, 265), (60, 249),
                (94, 235), (142, 222), (200, 208), (262, 195), (324, 185), (384, 180), (436, 182),
                (482, 191), (520, 208), (548, 234), (564, 266), (568, 300), (560, 328), (544, 342)])
    side.note("shell: ground shadow, wheel, body, skirt")
    body = side_base(side, SS, ground=(298, 352, 262, 7), skirt=[(0, 330), (300, 335), (600, 330)],
                     wheel_at=(146, 222, 26))
    button_seam(side, SS, body, 280, x_from=26, x_to=300, depth=12, hook=((24, -4), (38, 3), (43, -4)))
    glint(side, "glint-hump", SS, lambda p: (p[:, 1] < 230) & (p[:, 0] > 290), 7, 6, 0.8)
    glint(side, "glint-nose", SS, lambda p: (p[:, 1] < 290) & (p[:, 0] < 170), 4.5, 3.5, 0.8)
    ledge = curve([(120, 322), (220, 318), (320, 317), (420, 319), (500, 324)], closed=False)
    side.path("rim-ledge", R(band(ledge, ramp(ledge, 3, 120, 120, 0.4))), "line", False)
    side.note("thumb buttons: forward ahead, back behind")
    thumb = follow(SS, lambda p: (p[:, 1] < 300) & (p[:, 0] > 150) & (p[:, 0] < 372), 33)
    xs = thumb[:, 0]
    side.path("well-thumb", R(band(thumb[(xs > 160) & (xs < 362)], 36)).opened(13), "dark")
    side.path("btn-forward", R(band(thumb[(xs > 166) & (xs < 258)], 26)).opened(10))
    side.path("btn-back", R(band(thumb[(xs > 264) & (xs < 356)], 26)).opened(10))
    return doc
