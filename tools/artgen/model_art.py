"""Model-specific mouse illustrations from measured outlines and control maps.

The geometry catalogue contains vector measurements, not embedded photos.
Shared mechanics (insets, wheel tread and keypad interpolation) do not select
a shell: every device explicitly names its own reference and layout.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from geom import R, above, band, below, curve, ellipse, rounded, cw, _inside
from parts import box, face_inset, grid, pill, rect_pts, wheel, wheel_steps
from svgw import Doc

HERE = Path(__file__).resolve().parent
DATA = HERE / 'models'
BOXES = {'top': (0, 0, 300, 460), 'left': (300, 0, 600, 460),
         'right': (900, 0, 600, 460), 'bottom': (1500, 0, 300, 460)}


def load_catalogue():
    return json.loads((DATA / 'catalogue.json').read_text())


def _point(bounds, point):
    x, y, w, h = bounds
    return np.array([x + point[0] * w, y + point[1] * h])


def _points(bounds, points):
    return np.array([_point(bounds, p) for p in points])


def _region(polygons):
    polys=[np.asarray(p,float) for p in polygons]
    # Qt's polygon export does not retain a hole's winding. Reconstruct the
    # nesting before boolean operations, so backlight rims remain hollow.
    oriented=[]
    for i,p in enumerate(polys):
        depth=sum(_inside(p[0],q) for j,q in enumerate(polys) if i!=j)
        oriented.append(cw(p) if depth%2==0 else cw(p)[::-1].copy())
    return R(*oriented)


def _control(bounds, value):
    """Control outlines use measured polygons or a cap's centre/size/angle."""
    if isinstance(value, dict):
        return R(rounded(_points(bounds, value['points']), value.get('radius', 1.8)))
    cx, cy, width, height, *angle = value
    point = _point(bounds, (cx, cy))
    return R(rounded(rect_pts(*point, bounds[2] * width, bounds[3] * height,
                             angle[0] if angle else 0), min(3, bounds[3] * height / 3)))


def _draw_cap(view, name, cap, body=None, inset=1.2, overlay=False):
    if body is not None:
        cap = cap & body.grow(-1.2)
    cap = cap.grow(-inset)
    if not cap.polys():
        raise ValueError(f'{view.name}/{name}: cap vanished')
    view.path('btn-' + name, cap, 'panel', True, tol=0.35)
    if overlay:
        view.items[-1][-1]['data-overlay'] = '1'
    return cap


def _seam(view, name, points, body, width=1.1, tone='dark'):
    shape = R(band(curve(points, closed=False), width)) & body.grow(-1)
    if shape.polys():
        view.path(name, shape, tone, False, tol=0.4)


def _material(view, bounds, definition, body):
    for i, item in enumerate(definition.get('panels', [])):
        panel = _region([_points(bounds, item['points'])]) & body.grow(-1.5)
        view.path(f'panel-{i}', panel, item.get('tone', 'dark'), True)
        if item.get('texture'):
            x, y, w, h = panel.bbox()
            strips = []
            spacing = item.get('spacing', 8)
            for yy in np.arange(y, y + h + w, spacing):
                strips.append(band(np.array([[x - 2, yy], [x + w + 2, yy - w * .7]]), .8))
            texture = R(*strips) & panel.grow(-2)
            if texture.polys():
                view.path(f'grip-texture-{i}', texture, 'line', False)


def _top(view, bounds, definition, body, buttons):
    face = body.grow(-2.0)
    view.path('face', face, 'body', True, tol=.6)
    _material(view, bounds, definition, body)
    seam = definition.get('seam', [[0, .45], [.25, .46], [.5, .43], [.75, .46], [1, .45]])
    split = curve(_points(bounds, seam), closed=False)
    bed = face & above(split)
    controls = definition.get('controls', {})
    wheel_value = definition.get('wheel', [.5, .17, .105, .16])
    wx, wy, ww, wh = wheel_value
    wc = _point(bounds, (wx, wy))
    channel_width = bounds[2] * ww + 12
    channel_top = bounds[1] - 10
    channel_bottom = max([wc[1] + wh * bounds[3] / 2 + 5,
                          *[_point(bounds, (v[0], v[1]))[1] + v[3] * bounds[3] / 2 + 5
                            for v in controls.values() if isinstance(v, list) and abs(v[0] - wx) < .1]])
    channel = R(rounded(rect_pts(wc[0], (channel_top + channel_bottom) / 2,
                                channel_width, channel_bottom - channel_top), 4))
    bed = bed - channel
    for value in controls.values():
        bed = bed - _control(bounds, value).grow(2.4)
    if 'g-shift' in buttons:
        gx = bounds[0] + bounds[2] * definition.get('g_shift_split', .72)
        cap = bed & box(gx, 0, 300, 460)
        _draw_cap(view, 'g-shift', cap)
        bed = bed - box(gx - 2.6, 0, 300, 460)
    for name, left, right in [('left', bounds[0] - 5, wc[0] - 1.3),
                             ('right', wc[0] + 1.3, bounds[0] + bounds[2] + 5)]:
        if name in buttons:
            cap = _control(bounds, definition['main_caps'][name]) if name in definition.get('main_caps',{}) \
                else bed & box(left, 0, right, 460)
            for value in controls.values():
                cap = cap - _control(bounds, value).grow(2.4)
            _draw_cap(view, name, cap, overlay=True)
    wheel_top = wc[1] - wh * bounds[3] / 2
    wheel_bottom = wc[1] + wh * bounds[3] / 2
    wheel(view, wc[0], wheel_top, wheel_bottom - wheel_top,
          w=ww * bounds[2], r=min(7, ww * bounds[2] / 2))
    if 'wheel-up' in buttons or 'wheel-down' in buttons:
        # Scroll directions occupy the wheel's actual front/back sectors.
        # They are input directions rather than extra fabricated case keys.
        for name, yy in [('wheel-up', wheel_top + 3.5), ('wheel-down', wheel_bottom - 3.5)]:
            if name in buttons:
                view.rect('btn-' + name, wc[0] - ww * bounds[2] / 2 + 1,
                          yy - 1.3, ww * bounds[2] - 2, 2.6, .8)
        # Middle click uses the central wheel surface so hit shapes remain disjoint.
        for i, item in enumerate(view.items):
            if item[0] == 'el' and item[2] == 'btn-middle':
                attrs = dict(item[-1]); attrs['y'] = str(wheel_top + 7.5)
                attrs['height'] = str(wheel_bottom - wheel_top - 15)
                view.items[i] = (*item[:-1], attrs)
    for name, value in controls.items():
        cap = _control(bounds, value)
        if name in buttons:
            _draw_cap(view, name, cap, body, inset=.2)
        else:
            view.path('control-' + name, cap & body.grow(-1.5), 'panel', True)
    for name in ('tilt-left', 'tilt-right'):
        if name in buttons:
            side = -1 if name.endswith('left') else 1
            x = wc[0] + side * (ww * bounds[2] / 2 + 5.4)
            view.rect('btn-' + name, x - 2, wc[1] - 10, 4, 20, 1.5)
    for i, line in enumerate(definition.get('seams', [])):
        _seam(view, f'seam-{i}', _points(bounds, line), body)


def _side(view, bounds, definition, body, buttons):
    face = body.grow(-1.8)
    view.path('face', face, 'body', True, tol=.6)
    _material(view, bounds, definition, body)
    for i, line in enumerate(definition.get('seams', [])):
        _seam(view, f'seam-{i}', _points(bounds, line), body, 1.8)
    controls = definition.get('controls', {})
    for name, value in controls.items():
        cap = _control(bounds, value)
        if name in buttons:
            _draw_cap(view, name, cap, body)
        else:
            view.path('control-' + name, cap & body.grow(-1), 'panel', True)
    keypad = definition.get('keypad')
    if keypad:
        corners = _points(bounds, keypad['corners'])
        p0, p1, p2, p3 = corners
        cols, rows = keypad['columns'], keypad['rows']
        def at(u, v):
            return (1-u)*(1-v)*p0 + u*(1-v)*p1 + u*v*p2 + (1-u)*v*p3
        panel = R(rounded(corners, 5))
        view.path('keypad-rim', panel.grow(3), 'line', False)
        view.path('keypad-bed', panel, 'dark', True)
        order = keypad.get('order', [1 + col * rows + (rows - 1 - row)
                                     for row in range(rows) for col in range(cols)])
        for row in range(rows):
            for col in range(cols):
                index = row * cols + col
                name = f'side-{order[index]}'
                if name not in buttons:
                    continue
                u, v = col / cols, row / rows
                points = [at(u, v), at(u+1/cols, v), at(u+1/cols, v+1/rows), at(u, v+1/rows)]
                _draw_cap(view, name, R(rounded(points, 2.6)), inset=1.65)
        # The Scimitar's actual slider rail is a shell detail, not another key.
        if keypad.get('slider'):
            start, end = at(.08, 1.13), at(.92, 1.13)
            _seam(view, 'key-slider-rail', [start, end], body, 3, 'line')


def build(model_id: str, catalogue=None):
    catalogue = catalogue or load_catalogue()
    model = catalogue['models'][model_id]
    spec = json.loads((HERE.parents[1] / 'qindamouse/devices' / (model_id + '.json')).read_text())
    doc = Doc(model_id, spec['vendor'] + ' ' + spec['name'] + ' — model illustration')
    for name, definition in model['views'].items():
        geometry = catalogue['outlines'][definition['outline']]
        view = doc.view(name, BOXES[name])
        body = _region(geometry['outline'])
        bounds = body.bbox()
        buttons = {b['id'] for b in spec['buttons']
                   if model.get('button_views', {}).get(b['id'], b['view']) == name}
        view.note('Measured product silhouette; source and control map: tools/artgen/models/catalogue.json')
        view.path('shell', body, 'dark', True, tol=.8)
        if name == 'top':
            _top(view, bounds, definition, body, buttons)
        elif name == 'bottom':
            view.path('base', body.grow(-2.5), 'dark', True)
            for control, value in definition.get('controls', {}).items():
                _draw_cap(view, control, _control(bounds, value), body, inset=.3)
            for i, panel in enumerate(definition.get('panels', [])):
                view.path(f'foot-{i}', _control(bounds, panel), 'panel', True)
        else:
            _side(view, bounds, definition, body, buttons)
        if geometry.get('details'):
            view.path('reference-seams-and-grip', _region(geometry['details']), 'dark', False, tol=.7)
        if geometry.get('highlights'):
            view.path('reference-embossed-detail', _region(geometry['highlights']), 'line', False, tol=.7)
        # Light geometry is measured from the lit surfaces in the reference.
        for zone, polygons in definition.get('zones', {}).items():
            view.path('zone-' + zone, _region(polygons), 'dark', True, tol=.6)
        markings = [p for group in definition.get('markings', []) for p in group]
        if markings:
            view.path('markings', _region(markings), 'line', False, tol=.6)
    return doc


def regenerate(model_ids=None):
    catalogue = load_catalogue()
    output = HERE.parents[1] / 'qindamouse/art'
    for model_id in model_ids or sorted(catalogue['models']):
        print(build(model_id, catalogue).write(output), flush=True)


if __name__ == '__main__':
    import sys
    regenerate(sys.argv[1:])
