"""ambi-5: symmetric ambidextrous mouse, thumb buttons on both sides."""
import numpy as np

from geom import R, above, band, below, curve
from parts import (GAP, LEFT, RIGHT, TOP, box, channel, face_inset, follow, glint, pod, ramp, side_base,
                   tilt_wedges, wheel, wheel_light, wheel_steps, ycurve)
from svgw import Doc


def sym(half):
    """Closed outline from its right half (front centre to back centre)."""
    mirror = [(300 - x, y) for x, y in reversed(half[1:-1])]
    return half + mirror


def side_view(view, back_id, forward_id):
    SS = curve([(526, 346), (70, 346), (44, 340), (30, 324), (26, 302), (30, 280), (42, 260), (64, 243),
                (100, 228), (150, 213), (210, 197), (270, 182), (330, 169), (390, 161), (440, 161),
                (486, 169), (524, 186), (552, 214), (568, 250), (572, 290), (564, 324), (548, 340)])
    view.note("shell: ground shadow, wheel, body, skirt")
    body = side_base(view, SS, ground=(300, 352, 262, 7), skirt=[(0, 330), (300, 336), (600, 330)],
                     wheel_at=(148, 213, 28))
    top_edge = lambda p: (p[:, 1] < 300) & (p[:, 0] > 26) & (p[:, 0] < 300)  # noqa: E731
    yc = ycurve(follow(SS, top_edge))
    line = follow(SS, top_edge, 13)
    line = line[line[:, 0] < 290]
    end = line[-1]
    line = curve(list(line[::14]) + [end, (end[0] + 24, end[1] - 5), (end[0] + 38, yc(end[0] + 38) + 3),
                                     (end[0] + 43, yc(end[0] + 43) - 4)], closed=False)
    view.path("seam-button", R(band(line, ramp(line, 2.4, fade_in=50))) & body.grow(-1.2), "dark", False)
    glint(view, "glint-hump", SS, lambda p: (p[:, 1] < 220) & (p[:, 0] > 300), 7, 6, 0.8)
    glint(view, "glint-nose", SS, lambda p: (p[:, 1] < 290) & (p[:, 0] < 170), 4.5, 3.5, 0.8)
    ledge = curve([(120, 322), (220, 318), (320, 317), (420, 319), (500, 324)], closed=False)
    view.path("rim-ledge", R(band(ledge, ramp(ledge, 3, 120, 120, 0.4))), "line", False)
    view.note("thumb buttons: forward ahead, back behind")
    thumb = follow(SS, lambda p: (p[:, 1] < 300) & (p[:, 0] > 150) & (p[:, 0] < 372), 36)
    xs = thumb[:, 0]
    view.path("well-thumb", R(band(thumb[(xs > 160) & (xs < 362)], 37)).opened(13), "dark")
    view.path(forward_id, R(band(thumb[(xs > 166) & (xs < 258)], 27)).opened(10))
    view.path(back_id, R(band(thumb[(xs > 264) & (xs < 356)], 27)).opened(10))
    view.note("lighting: base light along the bottom edge")
    base = curve([(0, 330), (300, 336), (600, 330)], closed=False)
    base = base[(base[:, 0] > 66) & (base[:, 0] < 532)] - np.array([0, 2.4])
    view.path("zone-base", R(band(base, ramp(base, 3.8, 40, 40, 0.6))) & body, "dark")


def build():
    doc = Doc("ambi-5", "Symmetric ambidextrous mouse with thumb buttons on both sides")

    # ------------------------------------------------------------ top view
    top = doc.view("top", TOP)
    S = curve(sym([(150, 26), (194, 30), (228, 50), (246, 92), (252, 150), (254, 220), (256, 290),
                   (250, 350), (230, 400), (194, 430), (150, 438)]))
    TF = face_inset(S, 1.5, 12, 10, 10)
    face = R(TF)
    split = curve([(0, 236), (70, 230), (150, 222), (230, 230), (300, 236)], closed=False)
    chan = (channel(150, 222, wide=15, y_open=46) | pod(150, 114)).closed(6)   # pod: tilt wedges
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
    tilt_wedges(top, 150, 114)
    wheel_steps(top, 150, 80, 148)
    top.circle("well-dpi", 150, 178, 12, "dark", False)
    top.circle("btn-dpi", 150, 178, 9)
    top.note("lighting")
    wheel_light(top, 150, 80, 68)
    top.circles("zone-logo", [(150, 346, 19, True), (150, 346, 12, False)], "dark")

    side_view(doc.view("left", LEFT), "btn-back", "btn-forward")
    side_view(doc.view("right", RIGHT, sx=-1, ox=RIGHT[0] + RIGHT[2]), "btn-back-right", "btn-forward-right")
    return doc

