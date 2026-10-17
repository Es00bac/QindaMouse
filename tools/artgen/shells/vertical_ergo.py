"""vertical-ergo: vertical (handshake-grip) ergonomic mouse."""
import numpy as np

from geom import R, above, band, below, curve
from parts import (GAP, LEFT, TOP, face_inset, follow, glint, left_of, pill, ramp, right_of,
                   side_base, wheel_steps, ycurve)
from svgw import Doc


def build():
    doc = Doc("vertical-ergo", "Vertical ergonomic mouse, buttons on the right-hand face")

    # ------------------------------------------------------------ top view
    top = doc.view("top", TOP)
    S = curve([(128, 34), (176, 32), (218, 48), (246, 84), (262, 136), (270, 200), (270, 268), (260, 330),
               (236, 384), (196, 420), (146, 432), (102, 420), (72, 388), (54, 340), (46, 280), (46, 214),
               (52, 152), (66, 98), (92, 56)])
    ridge = curve([(104, 20), (102, 60), (100, 140), (104, 230), (114, 320), (132, 400), (150, 460)],
                  closed=False)
    TF = face_inset(S, 2, 16, 6, 15)
    face = R(TF) & right_of(ridge)
    flank = R(S) - right_of(ridge + np.array([-1, 0]))
    split = curve([(80, 214), (150, 226), (220, 240), (300, 252)], closed=False)
    div = curve([(178, 0), (178, 60), (180, 160), (184, 260)], closed=False)
    chan = R(band(div, 4)) | R(band(curve([(180, 50), (181, 194)], closed=False), 30)).opened(10)
    bed = face & above(split)
    cut = below(split - np.array([0, 2.5]))
    left = (bed & left_of(div)) - chan - cut
    right = (bed & right_of(div)) - chan - cut

    top.note("shell: shadow, base, thumb flank left of the ridge, button face right of it")
    top.path("shadow", R(S + np.array([2, 5])), "dark", False)
    top.path("shell", R(S), "body")
    top.path("flank", flank, "dark")
    top.path("face", face, "body")
    top.path("bed", bed, "dark", False)
    top.note("light: ridge highlight and glint on the palm slope")
    rl = ridge[(ridge[:, 1] > 236) & (ridge[:, 1] < 404)] + np.array([5, 0])
    top.path("rim-ridge", R(band(rl, ramp(rl, 2.8, 50, 50, 0.3))), "line", False)
    glint(top, "glint-palm", TF, lambda p: (p[:, 0] > 160) & (p[:, 1] > 260) & (p[:, 1] < 420), 12, 6.5, 0.9)
    top.note("buttons")
    top.path("btn-left", left.grow(-GAP / 2).opened(4))
    top.path("btn-right", right.grow(-GAP / 2).opened(4))
    top.rect("btn-middle", 170, 74, 20, 64, 9)
    wheel_steps(top, 180, 74, 138)
    bars = [band(np.array([[174, y], [186, y]]), 1.5) for y in np.arange(83, 132, 6.5)]
    top.path("tread", R(*bars), "dark", False)
    pill(top, "btn-dpi", 181, 176, 20, 15, 5.5, well=2.5)

    # ------------------------------------------------------------ left view
    side = doc.view("left", LEFT)
    SS = curve([(520, 380), (90, 380), (62, 372), (48, 350), (44, 320), (46, 280), (54, 236), (70, 190),
                (96, 148), (134, 116), (182, 96), (238, 88), (296, 92), (352, 106), (404, 132), (450, 170),
                (488, 220), (514, 276), (530, 330), (534, 362)])
    side.note("shell: ground shadow, body, skirt")
    body = side_base(side, SS, ground=(290, 386, 250, 7), skirt=[(0, 364), (300, 370), (600, 364)])
    top_edge = lambda p: (p[:, 1] < 300) & (p[:, 0] > 46) & (p[:, 0] < 330)  # noqa: E731
    yc = ycurve(follow(SS, top_edge))
    line = follow(SS, top_edge, 14)
    line = line[(line[:, 0] < 300) & (line[:, 1] < 260)]
    end = line[-1]
    line = curve(list(line[::14]) + [end, (end[0] + 22, end[1] + 2), (end[0] + 36, yc(end[0] + 36) + 4),
                                     (end[0] + 40, yc(end[0] + 40) - 4)], closed=False)
    side.path("seam-button", R(band(line, ramp(line, 2.4, fade_in=60))) & body.grow(-1.2), "dark", False)
    glint(side, "glint-crest", SS, lambda p: (p[:, 1] < 160) & (p[:, 0] > 120), 7, 6.5, 0.8)
    shelf = curve([(70, 344), (180, 336), (300, 334), (420, 338), (520, 348)], closed=False)
    side.path("rim-shelf", R(band(shelf, ramp(shelf, 3.2, 100, 100, 0.4))), "line", False)
    groove = curve([(96, 262), (180, 246), (290, 244), (390, 256), (450, 276)], closed=False)
    side.path("rim-groove", R(band(groove, ramp(groove, 3, 90, 90, 0.3))), "line", False)
    glint(side, "glint-flank", SS, lambda p: (p[:, 0] < 120) & (p[:, 1] > 150) & (p[:, 1] < 330), 9, 5, 0.9)
    side.note("thumb buttons above the thumb: forward ahead, back behind")
    arc = curve([(128, 214), (190, 200), (260, 196), (330, 202)], closed=False)
    xs = arc[:, 0]
    side.path("well-thumb", R(band(arc[(xs > 132) & (xs < 326)], 34)).opened(13), "dark")
    side.path("btn-forward", R(band(arc[(xs > 140) & (xs < 226)], 24)).opened(10))
    side.path("btn-back", R(band(arc[(xs > 232) & (xs < 318)], 24)).opened(10))
    return doc

