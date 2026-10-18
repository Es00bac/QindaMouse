"""Model-specific mouse illustrations from measured outlines and control maps.

The geometry catalogue contains vector measurements, not embedded photos.
Shared mechanics (insets, wheel tread and keypad interpolation) do not select
a shell: every device explicitly names its own reference and layout.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from geom import R, above, band, below, curve, ellipse, rounded, cw, _inside,area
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
    if not polys:return R()
    boxes=np.asarray([[p[:,0].min(),p[:,1].min(),p[:,0].max(),p[:,1].max()] for p in polys])
    oriented=[]
    for i,p in enumerate(polys):
        b=boxes[i]
        candidates=np.flatnonzero((boxes[:,0]<=b[0]) & (boxes[:,1]<=b[1]) &
                                  (boxes[:,2]>=b[2]) & (boxes[:,3]>=b[3]))
        depth=sum(_inside(p[0],polys[j]) for j in candidates if i!=j)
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


def _draw_cap(view, name, cap, body=None, inset=1.2, overlay=True):
    measured=cap
    if body is not None:
        cap = cap & body.grow(-1.2)
    cap = cap.grow(-inset)
    valid=[p for p in cap.polys() if len(p)>=3 and abs(area(p))>.5]
    if not valid and overlay and body is not None:
        # A real cap seen edge-on can be narrower than the normal inset.
        # Preserve that measured surface rather than collapsing it to a line.
        cap=(measured & body).grow(-.1)
        valid=[p for p in cap.polys() if len(p)>=3 and abs(area(p))>.5]
    if not valid:
        raise ValueError(f'{view.name}/{name}: cap vanished')
    if len(valid)>1:
        outer=max(valid,key=lambda p:abs(area(p)))
        for hole in valid:
            if hole is outer or not _inside(hole[0],outer):continue
            # Keep an interior neighbouring key outside the hit region. Open
            # a narrow route to the closest cap edge so the selectable cap is
            # still one continuous outline rather than filling its cutout.
            distances=np.sum((hole[:,None,:]-outer[None,:,:])**2,axis=2)
            h,o=np.unravel_index(np.argmin(distances),distances.shape)
            start,end=hole[h],outer[o];delta=end-start
            cap=cap-R(band(np.array([start-delta*.05,end+delta*.05]),2.4))
        valid=[p for p in cap.polys() if len(p)>=3 and abs(area(p))>.5]
    # A clipped sliver of a neighbouring frame is not another click target.
    # Keep the actual cap's largest connected visible surface.
    if len(valid)!=1 or len(cap.polys())!=1:
        cap=R(max(valid,key=lambda p:abs(area(p))))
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
    channel_width = bounds[2] * ww + (20 if buttons & {'tilt-left','tilt-right'} else 12)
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
        cap = (_control(bounds,definition['main_caps']['g-shift']) if 'g-shift' in definition.get('main_caps',{})
               else bed & box(gx, 0, 300, 460))
        _draw_cap(view, 'g-shift', cap)
        bed = bed - cap.grow(2.6)
    for name, left, right in [('left', bounds[0] - 5, wc[0] - 1.3),
                             ('right', wc[0] + 1.3, bounds[0] + bounds[2] + 5)]:
        if name in buttons:
            cap = _control(bounds, definition['main_caps'][name]) if name in definition.get('main_caps',{}) \
                else bed & box(left, 0, right, 460)
            cap=cap-channel
            for value in controls.values():
                cap = cap - _control(bounds, value).grow(2.4)
            if 'g-shift' in definition.get('main_caps',{}):
                cap=cap-_control(bounds,definition['main_caps']['g-shift']).grow(2.6)
            _draw_cap(view, name, cap, overlay=True)
    wheel_top = wc[1] - wh * bounds[3] / 2
    wheel_bottom = wc[1] + wh * bounds[3] / 2
    # The reference provides the wheel's real housing and tread. These are
    # transparent input regions, not a replacement wheel drawn over it.
    if 'middle' in buttons:
        view.rect('btn-middle',wc[0]-ww*bounds[2]/2,wheel_top,
                  ww*bounds[2],wheel_bottom-wheel_top,2)
        view.items[-1][-1]['data-overlay']='1'
    if 'wheel-up' in buttons or 'wheel-down' in buttons:
        # Scroll directions occupy the wheel's actual front/back sectors.
        # They are input directions rather than extra fabricated case keys.
        for name, yy in [('wheel-up', wheel_top + 3.5), ('wheel-down', wheel_bottom - 3.5)]:
            if name in buttons:
                view.rect('btn-' + name, wc[0] - ww * bounds[2] / 2 + 1,
                          yy - 1.3, ww * bounds[2] - 2, 2.6, .8)
                view.items[-1][-1]['data-overlay']='1'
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
    for name in ('tilt-left', 'tilt-right'):
        if name in buttons:
            side = -1 if name.endswith('left') else 1
            x = wc[0] + side * (ww * bounds[2] / 2 + 5.4)
            view.rect('btn-' + name, x - 2, wc[1] - 10, 4, 20, 1.5)
            view.items[-1][-1]['data-overlay']='1'
    for i, line in enumerate(definition.get('draw_seams', [])):
        _seam(view, f'seam-{i}', _points(bounds, line), body)


def _side(view, bounds, definition, body, buttons):
    face = body.grow(-1.8)
    view.path('face', face, 'body', True, tol=.6)
    _material(view, bounds, definition, body)
    for i, line in enumerate(definition.get('draw_seams', [])):
        _seam(view, f'seam-{i}', _points(bounds, line), body, 1.8)
    controls = definition.get('controls', {})
    for name, value in controls.items():
        cap = _control(bounds, value)
        if name in buttons:
            _draw_cap(view, name, cap, body)
    keypad = definition.get('keypad')
    if keypad:
        corners = _points(bounds, keypad['corners'])
        p0, p1, p2, p3 = corners
        cols, rows = keypad['columns'], keypad['rows']
        def at(u, v):
            return (1-u)*(1-v)*p0 + u*(1-v)*p1 + u*v*p2 + (1-u)*v*p3
        panel = R(rounded(corners, 5))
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
        if keypad.get('slider') and keypad.get('illustrate'):
            start, end = at(.08, 1.13), at(.92, 1.13)
            _seam(view, 'key-slider-rail', [start, end], body, 3, 'line')


def build(model_id: str, catalogue=None):
    catalogue = catalogue or load_catalogue()
    model = catalogue['models'][model_id]
    spec = json.loads((HERE.parents[1] / 'qindamouse/devices' / (model_id + '.json')).read_text())
    doc = Doc(model_id, spec['vendor'] + ' ' + spec['name'] + ' — model illustration')
    cursor=0
    for name, definition in model['views'].items():
        geometry = catalogue['outlines'][definition['outline']]
        kind=definition.get('kind',name)
        width=300 if kind in ('top','bottom') else 600
        view = doc.view(name,(cursor,0,width,460));view.kind=kind;cursor+=width
        body = _region(geometry['outline'])
        bounds = body.bbox()
        buttons = {b['id'] for b in spec['buttons']
                   if model.get('button_views', {}).get(b['id'], b['view']) == definition.get('buttons_from',name)}
        view.note('Measured product silhouette; source and control map: tools/artgen/models/catalogue.json')
        view.path('shell', body, 'dark', True, tol=.8)
        if kind == 'top':
            _top(view, bounds, definition, body, buttons)
        elif kind == 'bottom':
            view.path('base', body.grow(-2.5), 'dark', True)
            for control, value in definition.get('controls', {}).items():
                if control in buttons:_draw_cap(view, control, _control(bounds, value), body, inset=.3)
            for i, panel in enumerate(definition.get('panels', [])):
                view.path(f'foot-{i}', _control(bounds, panel), 'panel', True)
        else:
            _side(view, bounds, definition, body, buttons)
        for i,plane in enumerate([] if definition.get('outline_only') else geometry.get('planes',[])):
            if plane['polygons']:
                view.path(f'material-plane-{i}',_region(plane['polygons']) & body.grow(-1),plane['tone'],False,tol=1.0)
        if geometry.get('details') and not definition.get('outline_only'):
            view.path('reference-seams-and-grip', _region(geometry['details']), 'dark', False, tol=.7)
        if geometry.get('highlights') and not definition.get('outline_only'):
            view.path('reference-embossed-detail', _region(geometry['highlights']), 'line', False, tol=.7)
        if geometry.get('line_art') or geometry.get('authoring',{}).get('software_labels'):
            # Reconstruct cap edges hidden by the manual's callout discs from
            # their measured control map, including the interrupted wheel tread.
            for control,value in definition.get('controls',{}).items():
                cap=_control(bounds,value) & body.grow(-1)
                if cap.polys():view.path('reference-cap-'+control,cap,'panel',True)
            if kind=='top':
                wx,wy,ww,wh=definition['wheel'];point=_point(bounds,(wx,wy))
                wheel(view,point[0],point[1]-wh*bounds[3]/2,wh*bounds[3],w=ww*bounds[2],
                      r=3,ident='reference-wheel')
        # Light geometry is measured from the lit surfaces in the reference.
        for zone, polygons in definition.get('zones', {}).items():
            view.path('zone-' + zone, _region(polygons), 'dark', True, tol=.6)
        markings = [] if definition.get('outline_only') else [p for group in definition.get('markings', []) for p in group]
        if markings:
            view.path('markings', _region(markings), 'line', False, tol=.6)
        # Hit regions stay on top of the illustration. Their resting fill is
        # transparent; theme selection/hover can therefore follow each cap.
        buttons_items=[item for item in view.items if item[0]=='el' and item[2].startswith('btn-')]
        view.items=[item for item in view.items if item not in buttons_items]+buttons_items
    return doc


def regenerate(model_ids=None):
    catalogue = load_catalogue()
    output = HERE.parents[1] / 'qindamouse/art'
    failures=[]
    for model_id in model_ids or sorted(catalogue['models']):
        try:print(build(model_id, catalogue).write(output), flush=True)
        except ValueError as exc:
            failures.append((model_id,str(exc)));print('FAILED',model_id,exc,flush=True)
    if failures:raise ValueError(failures)


def write_docs():
    """Generate the inspectable model/element/source index beside ART.md."""
    from qindamouse.art import load_art
    catalogue=load_catalogue()
    lines=['# Model illustration catalogue','',
           'Generated from the editable measurements in `tools/artgen/models/catalogue.json`.',
           'Regenerate with `python3 tools/artgen/build.py`. Reference imports are a separate authoring operation.',
           '', 'Every device selects its model ID. The reference projection is retained; a thumb detail can be a crop of its overview.',
           'Colour is provided by the application theme. Controls are transparent overlays at rest.', '']
    for ident,model in sorted(catalogue['models'].items()):
        lines.extend([f'## `{ident}`',''])
        for note in model.get('notes',[]):lines.extend([note,''])
        seen=set()
        for name,drawing in model['views'].items():
            geometry=catalogue['outlines'][drawing['outline']];ref=geometry['reference']
            label=ref['file']
            url=ref.get('page') or ref.get('manual') or ref.get('guide')
            source=f'[{label}]({url})' if url else f'`{ref.get("vendor_path_on_qinda",ref.get("vendor_resource",label))}`'
            lines.append(f'- {name}: {source}; SHA-256 `{ref["sha256"]}`; crop `{geometry.get("crop") or geometry.get("crop_body")}`; rotation `{geometry["rotate"]}`°.')
            seen.add(drawing['outline'])
        lines.extend(['','| View | Element | Control or zone |','|---|---|---|'])
        for view in load_art(ident).values():
            for element in view.elements:
                if element.role!='shell':lines.append(f'| {view.name} | `{element.id}` | {element.ref} |')
        lines.append('')
    (HERE.parents[1]/'docs/ART_MODELS.md').write_text('\n'.join(lines).rstrip()+'\n')


if __name__ == '__main__':
    import sys
    regenerate(sys.argv[1:])
