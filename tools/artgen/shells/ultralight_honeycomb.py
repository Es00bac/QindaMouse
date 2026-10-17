"""ultralight-honeycomb: lightweight 6-button mouse with a perforated shell."""
import numpy as np

from geom import R, above, band, below, curve, ellipse
from parts import (GAP, LEFT, TOP, box, channel, face_inset, follow, glint, honeycomb, pill, poly_n, ramp,
                   side_base, wheel, wheel_steps, ycurve)
from svgw import Doc


def sym(half):
    mirror = [(300 - x, y) for x, y in reversed(half[1:-1])]
    return half + mirror


def build():
    doc = Doc("ultralight-honeycomb", "Lightweight six-button mouse with a honeycomb shell")

    # ------------------------------------------------------------ top view
    top = doc.view("top", TOP)
    S = curve(sym([(150, 28), (190, 32), (222, 50), (240, 90), (247, 150), (250, 220), (252, 290),
                   (246, 350), (226, 398), (192, 428), (150, 436)]))
    TF = face_inset(S, 1.5, 11, 9, 9)
    face = R(TF)
    split = curve([(0, 228), (70, 224), (150, 218), (230, 224), (300, 228)], closed=False)
    chan = channel(150, 218, wide=14, y_open=46)
    bed = face & above(split)
    cut = below(split - np.array([0, 2.5]))
    left = (bed & box(0, 0, 150, 460)) - chan - cut
    right = (bed & box(150, 0, 300, 460)) - chan - cut
    palm = face - above(split + np.array([0, 6]))
    logo = R(ellipse(150, 392, 22, 19))

    top.note("lighting: underglow around the base")
    top.path("zone-underglow", R(S).grow(8) - R(S).grow(1.5), "dark")
    top.note("shell: side walls, top face, honeycomb, dark bed under the buttons")
    top.path("shell", R(S), "dark")
    top.path("face", face, "body")
    top.path("holes-palm", honeycomb(palm.grow(-5) - logo, 7.5, 3.4, phase=(150, 248)), "dark", False)
    top.path("bed", bed, "dark", False)
    top.note("light")
    glint(top, "glint-palm", TF, lambda p: (p[:, 0] > 160) & (p[:, 1] > 250) & (p[:, 1] < 420), 4, 4, 0.9)
    top.note("buttons")
    top.path("btn-left", left.grow(-GAP / 2).opened(4))
    top.path("btn-right", right.grow(-GAP / 2).opened(4))
    wheel(top, 150, 80, 66, w=20)
    wheel_steps(top, 150, 80, 146)
    pill(top, "btn-dpi", 150, 180, 16, 24, 8)
    top.note("lighting")
    top.rounded("zone-logo", [(poly_n(150, 392, 13, 6), 2)], "dark")

    # ------------------------------------------------------------ left view
    side = doc.view("left", LEFT)
    SS = curve([(526, 344), (72, 344), (46, 338), (31, 323), (26, 303), (30, 283), (41, 264), (62, 248),
                (98, 233), (150, 219), (212, 204), (274, 190), (336, 178), (396, 172), (446, 173),
                (490, 182), (526, 200), (552, 228), (566, 262), (568, 298), (560, 326), (546, 340)])
    side.note("lighting: underglow on the desk; shell: wheel, body, skirt")
    side.ellipse("zone-underglow", 298, 352, 262, 9, "dark")
    body = side_base(side, SS, skirt=[(0, 330), (300, 335), (600, 330)], wheel_at=(148, 216, 27))
    top_edge = lambda p: (p[:, 1] < 300) & (p[:, 0] > 26) & (p[:, 0] < 300)  # noqa: E731
    yc = ycurve(follow(SS, top_edge))
    line = follow(SS, top_edge, 12)
    line = line[line[:, 0] < 284]
    end = line[-1]
    line = curve(list(line[::14]) + [end, (end[0] + 24, end[1] - 4), (end[0] + 38, yc(end[0] + 38) + 3),
                                     (end[0] + 43, yc(end[0] + 43) - 4)], closed=False)
    seam_shape = R(band(line, ramp(line, 2.4, fade_in=50))) & body.grow(-1.2)
    thumb = follow(SS, lambda p: (p[:, 1] < 300) & (p[:, 0] > 150) & (p[:, 0] < 372), 32)
    xs = thumb[:, 0]
    well = R(band(thumb[(xs > 160) & (xs < 362)], 32)).opened(12)
    patch = R(curve([(300, 214), (400, 196), (500, 204), (546, 250), (530, 300), (420, 312), (300, 306),
                     (250, 270)]))
    side_holes = (patch & body.grow(-12) & below(line + np.array([0, 16]))) - well.grow(10)
    side.path("holes-side", honeycomb(side_holes, 7, 3.2, margin=0, phase=(4, 22)), "dark", False)
    side.path("seam-button", seam_shape, "dark", False)
    glint(side, "glint-nose", SS, lambda p: (p[:, 1] < 290) & (p[:, 0] < 170), 4.5, 3.5, 0.8)
    side.note("thumb buttons: forward ahead, back behind")
    side.path("well-thumb", well, "dark")
    side.path("btn-forward", R(band(thumb[(xs > 166) & (xs < 258)], 22)).opened(9))
    side.path("btn-back", R(band(thumb[(xs > 264) & (xs < 356)], 22)).opened(9))
    return doc

