"""Refresh the editable model geometry from the private reference cache.

Run after fetching the documented official/vendor references. Images remain
outside git. This writes vector measurements and layout annotations; normal
regeneration uses model_art.py and needs no image files or network access.
"""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import hashlib
import json
import sys
from functools import lru_cache

import numpy as np
from PIL import Image

from reference import surface, _background_alpha
from geom import R, ellipse, rounded

ROOT = Path(__file__).resolve().parents[2]
CACHE = Path('~/.cache/qindamouse-art-20261017')
VENDOR = CACHE / 'references'
WEB = CACHE / 'web'
SPECS = {p.stem: json.loads(p.read_text()) for p in (ROOT / 'qindamouse/devices').glob('*.json')}


def vendor(family, pattern):
    matches = sorted((VENDOR / family).glob(pattern))
    if not matches:
        return None
    return matches[0]


def web(family, pattern):
    matches = sorted((WEB / family).glob(pattern))
    return matches[0] if matches else None


def source(path, **options):
    return {'path': path, **options}


@lru_cache(maxsize=None)
def _metrics(path):
    receipt=CACHE/'pose-metrics.json'
    saved=json.loads(receipt.read_text()) if receipt.exists() else {}
    key=str(path.relative_to(CACHE))
    if key in saved:return saved[key]
    with Image.open(path) as original:
        if min(original.size)<140:
            return None
        image=original.convert('RGBA')
        image.thumbnail((220,220))
    rgba=_background_alpha(image)
    alpha=Image.fromarray(rgba[:,:,3]).point(lambda x:255 if x>100 else 0)
    bounds=alpha.getbbox()
    if not bounds:return None
    result=((bounds[2]-bounds[0])/(bounds[3]-bounds[1]),
            bool(rgba[:,:,3].min()<100))
    saved[key]=result
    receipt.write_text(json.dumps(saved))
    return result


def pose(family, kind):
    """Choose a clean official gallery elevation; the selected file is recorded."""
    index = WEB / family / 'index.json'
    if not index.exists():
        return None
    records=json.loads(index.read_text())['images']
    if family=='venus-pro':
        records=[r for r in records if 'product_album' in r['url']]
    files = [WEB/family/r['file'] for r in records]
    ranked=[]
    for order,path in enumerate(files):
        try:
            with Image.open(path) as original:
                if min(original.size)<140:continue
                ratio=original.width/original.height
                transparent='A' in original.getbands()
            name=path.name.lower()
            if kind=='top':
                score=abs(ratio-.60)*8 + (3 if any(t in name for t in ['bottom','back-angle','profile']) else 0)
                if 'top-angle' in name or 'gallery-1.' in name:score-=2
            elif kind=='bottom':
                if not any(t in name for t in ['bottom','_28.','_20.']):continue
                score=abs(ratio-.60)*4
            else:
                score=abs(ratio-2.4)*2
                if any(t in name for t in ['profile-left','gallery-4.']):score-=5
                if 'bottom' in name or 'front-angle' in name:score+=5
            # A real alpha background separates the product from marketing cards.
            if not transparent:score+=1.8
            ranked.append((score,order,path))
        except Exception:
            continue
    return min(ranked)[2] if ranked else None


TOP = {'wheel': [.5, .17, .095, .15],
       'seam': [[0, .43], [.25, .45], [.5, .45], [.75, .45], [1, .43]]}
SIDE = {'controls': {'forward': [.36, .32, .17, .105, -9],
                     'back': [.54, .28, .17, .105, -6]},
        'seams': [[[.01, .44], [.16, .29], [.35, .17], [.56, .13]]]}


def layout(controls=None, **kwargs):
    return {**deepcopy(TOP), 'controls': controls or {}, **kwargs}


def side(controls=None, **kwargs):
    return {**deepcopy(SIDE), 'controls': deepcopy(SIDE['controls']) if controls is None else controls,
            **kwargs}


def keys(columns=4, rows=3, corners=None, **kwargs):
    return side({}, keypad={'columns': columns, 'rows': rows,
                            'corners': corners or [[.32,.26],[.72,.18],[.75,.76],[.34,.81]],
                            **kwargs})


def dpi_pair(profile=False):
    result = {'dpi-up': [.5,.34,.095,.055], 'dpi-down': [.5,.411,.095,.055]}
    if profile:
        result['profile'] = [.5,.482,.095,.055]
    return result


def build_definitions():
    definitions = {}
    def add(ids, top_source, left_source, top=None, left=None, **options):
        for ident in ids:
            definitions[ident] = {'top': top_source, 'left': left_source,
                                  'top_layout': deepcopy(top or layout()),
                                  'left_layout': deepcopy(left or side()), **deepcopy(options)}

    # Exact named renders from RDCfg's own model table, including OEM numbers.
    redragon = {
        '2710-g':'2710-G', '2710-h':'2710-H', '2732-3327':'2732 3327',
        '2776-3327':'2776 3327', '2819':'2819', '2858':'2858', '2866-3327':'2866 3327',
        '2890':'2890', '2903-1':'2903-1', '2903-3389':'2903 3389',
        '2903-3395':'2903 3395', '2903-3399':'2903 3399', '2915':'2915',
        '2928':'2928', '2931-a-v1':'2931-A V1', '2935-3395':'2935 3395',
        'emperor':'EMPEROR', 'lavawolf':'LAVAWOLF', 'legend-2':'LEGEND2',
        'm711-cobra-fps-2':'M711-FPS-2', 'm711-cobra-fps':'M711-FPS-1',
        'm711-cobra':'M711', 'm715':'M715', 'm716':'M716', 'm719-invader':'INVADER',
        'm720-rgb':'M720-RGB', 'm721-rgb':'M721-RGB', 'm808-rgb':'M808-RGB',
        'm908-impact':'IMPACT', 'm910-ranger':'RANGER', 'm990-legend':'LEGEND',
        'm998-rgb':'M998-RGB', 'perdition-3':'PERDITION3', 'perdition':'PERDITION', 'tiger':'TIGER',
    }
    for suffix, image in redragon.items():
        ident = 'redragon-' + suffix
        buttons = {b['id'] for b in SPECS[ident]['buttons']}
        controls = {k:v for k,v in dpi_pair('profile' in buttons).items() if k in buttons}
        if 'dpi' in buttons:
            controls['dpi'] = [.5,.36,.09,.075]
        if 'fire' in buttons:
            controls['fire'] = [.13,.19,.065,.14]
        if any(b.startswith('side-') for b in buttons):
            left = keys(4, 4 if 'side-16' in buttons else 3)
        else:
            left = side()
            if 'sniper' in buttons:
                left['controls']['sniper'] = [.21,.57,.115,.18]
        add([ident], source(vendor('redragon-m908', f'**/mouse/{image}.png')),
            source(vendor('redragon-m908', f'**/mouse/{image}_Side.png')),
            layout(controls), left)

    # Armoury model-specific front and flank renders. Cosmetic editions are
    # separately recorded even when the physical shell is shared.
    asus = {
        'asus-rog-gladius-ii': ('ROG Gladius II','mouse_top.png'),
        'asus-rog-gladius-ii-origin': ('ROG Gladius II Origin','mouse_top.png'),
        'asus-rog-gladius-ii-origin-cod': ('ROG Gladius II Origin COD','gladius duty_top.png'),
        'asus-rog-gladius-ii-origin-pnk': ('ROG Gladius II Origin PNK LTD','504_pinktop.png'),
        'asus-rog-gladius-ii-wireless': ('ROG Gladius II WIRELESS','702_top.png'),
        'asus-rog-gladius-ii-core': ('ROG GLADIUS II CORE','702_top.png'),
        'asus-rog-pugio': ('ROG Pugio','graphic_top.png'),
        'asus-rog-pugio-ii': ('ROG PUGIO II','705_top.png'),
        'asus-rog-strix-impact-ii': ('ROG STRIX IMPACT II','506-top.png'),
        'asus-tuf-gaming-m3': ('TUF GAMING M3','p305top.png'),
        'asus-tuf-gaming-m5': ('TUF GAMING M5','mouse_top.png'),
    }
    for ident, (folder, image) in asus.items():
        buttons = {b['id'] for b in SPECS[ident]['buttons']}
        controls = {}
        if 'dpi' in buttons: controls['dpi'] = [.5,.322,.085,.075]
        controls.update({k:v for k,v in dpi_pair().items() if k in buttons})
        left_image = 'graphic_left.png' if ident == 'asus-rog-pugio' else 'mouse_side.png'
        left = side()
        if 'dpi-target' in buttons: left['controls']['dpi-target'] = [.31,.68,.09,.15]
        add([ident], source(vendor('asus-rog-armoury-ii',f'**/{folder}/**/Image/{image}')),
            source(vendor('asus-rog-armoury-ii',f'**/{folder}/**/Image/{left_image}')),
            layout(controls, seam=[[0,.40],[.26,.46],[.5,.52],[.75,.46],[1,.4]]), left)
    spatha_top = layout({'side-1':[.22,.16,.05,.12], 'side-2':[.22,.30,.05,.12],
                         'dpi':[.54,.423,.065,.045]}, wheel=[.54,.264,.075,.158],
                        seam=[[0,.48],[.3,.57],[.52,.48],[.78,.54],[1,.57]],
                        main_caps={
                            'left':{'points':[[.25,.07],[.49,.02],[.49,.46],[.25,.55],[.18,.36],[.20,.08]]},
                            'right':{'points':[[.61,.02],[.86,.02],[.90,.39],[.85,.45],[.60,.40]]}},
                        panels=[{'points':[[.04,.41],[.16,.36],[.28,.86],[.17,.88],[.03,.74]],'tone':'dark'}])
    spatha_left = side({
        'side-3': {'points':[[.265,.44],[.449,.17],[.522,.39],[.413,.45]],'radius':1.1},
        'side-4': {'points':[[.471,.16],[.572,.13],[.630,.30],[.543,.38]],'radius':1.1},
        'side-5': {'points':[[.257,.47],[.399,.48],[.442,.56],[.373,.60]],'radius':1.1},
        'side-6': {'points':[[.457,.46],[.659,.40],[.620,.61],[.489,.66]],'radius':1.1},
        'side-7': {'points':[[.261,.52],[.370,.65],[.337,.71],[.268,.65]],'radius':1.1},
        'side-8': {'points':[[.391,.67],[.486,.71],[.591,.65],[.525,.78],[.413,.77]],'radius':1.1},
    })
    add(['asus-rog-spatha','asus-rog-spatha-wireless'],
        source(vendor('asus-rog-armoury-ii','**/ROG Spatha/**/mouse_top.png')),
        source(vendor('asus-rog-armoury-ii','**/ROG Spatha/**/mouse_side.png')),
        spatha_top, spatha_left, button_views={'side-1':'top','side-2':'top'})

    # The manufacturer's imported ATK assets identify the actual F1/X1/A9/R1
    # mould; USB/sensor variants retain their own catalogue entries.
    atk_map = json.loads((CACHE/'atk-image-map.json').read_text())
    for prefix, asset in [('atk-a9','a9/black.webp'), ('atk-f1','f1/black.webp'),
                          ('atk-x1','x1/black.webp'), ('vxe-r1','r1/black.webp')]:
        filename = next(v for k,v in atk_map.items() if k.endswith('/'+asset))
        top = source(vendor('atk-hub','**/'+filename))
        for ident in SPECS:
            if ident.startswith(prefix):
                add([ident], top, None, layout(), button_views={'dpi':'bottom'})
    definitions['atk-dragonfly-f1'] = deepcopy(definitions['atk-f1-pro'])
    for ident, definition in definitions.items():
        if ident.startswith(('atk-','vxe-')):
            family = ('atk-x1-side' if ident.startswith('atk-x1') else 'atk-a9-side'
                      if ident.startswith('atk-a9') else 'vxe-r1-side' if ident.startswith('vxe-') else 'atk-f1-side')
            definition['left']=source(pose(family,'left'))
            definition['bottom']=source(vendor('atk-hub','**/mouse-back-CxaJkiSG.webp'))
            definition['bottom_layout']={'controls':{'dpi':[.23,.495,.075,.055]},
                                         'panels':[[.5,.12,.78,.19],[.5,.85,.72,.13]]}

    corsair_groups = {
        'dark-core': ['corsair-dark-core-rgb-pro','corsair-dark-core-rgb-pro-se'],
        'glaive': ['corsair-glaive-rgb','corsair-glaive-rgb-pro'],
        'harpoon': ['corsair-harpoon-rgb','corsair-harpoon-rgb-pro'],
        'harpoon-wireless':['corsair-harpoon-rgb-wireless'],
        'ironclaw':['corsair-ironclaw-rgb'],
        'ironclaw-wireless':['corsair-ironclaw-rgb-wireless'],
        'katar':['corsair-katar','corsair-katar-pro','corsair-katar-pro-xt','corsair-katar-pro-wireless'],
        'katar-elite':['corsair-katar-elite-wireless'],
        'm55':['corsair-m55-rgb-pro'],
        'm65-pro':['corsair-m65-pro-rgb','corsair-m65-rgb'],
        'm65-elite':['corsair-m65-rgb-elite','corsair-m65-rgb-elite-ig'],
        'm65-ultra':['corsair-m65-rgb-ultra','corsair-m65-rgb-ultra-wireless','corsair-m65-rgb-ultra-wireless-white'],
        'nightsword':['corsair-nightsword-rgb'],
        'sabre':['corsair-sabre-pro','corsair-sabre-rgb-pro','corsair-sabre-rgb-pro-wireless'],
        'sabre-old':['corsair-sabre','corsair-sabre-rgb','corsair-sabre-rgb-laser','corsair-sabre-rgb-optical'],
        'scimitar':['corsair-scimitar','corsair-scimitar-pro-rgb','corsair-scimitar-rgb-elite'],
    }
    for group, ids in corsair_groups.items():
        family='corsair-'+group
        top_source=pose(family,'top');left_source=pose(family,'left')
        if group=='scimitar':
            top_source=web(family,'*Scimitar_ELITE_BLK_20.webp')
            left_source=web(family,'*Scimitar_ELITE_BLK_26.webp')
        for ident in ids:
            buttons={b['id'] for b in SPECS[ident]['buttons']}
            controls={k:v for k,v in dpi_pair('profile' in buttons).items() if k in buttons}
            if 'dpi' in buttons:controls['dpi']=[.5,.345,.085,.06]
            if group in ['dark-core','nightsword','ironclaw-wireless']:
                if 'dpi-up' in buttons:controls['dpi-up']=[.18,.13,.07,.075]
                if 'dpi-down' in buttons:controls['dpi-down']=[.17,.225,.07,.075]
                if 'profile' in buttons:controls['profile']=[.5,.35,.09,.06]
            left=side()
            if 'sniper' in buttons:left['controls']['sniper']=[.28,.64,.12,.22]
            if group=='scimitar':
                left=keys(corners=[[.38,.23],[.83,.13],[.86,.80],[.39,.87]],slider=True)
            add([ident],source(top_source),source(left_source),layout(controls),left)
            if 'back-right' in buttons:
                definitions[ident]['right']=source(left_source,flip=True)
                definitions[ident]['right_layout']=side({'forward-right':[.64,.32,.17,.105,9],
                                                        'back-right':[.46,.28,.17,.105,6]})

    # Logitech's actual chassis families and their control placement.
    for group, ids in {
        'logitech-g305':['logitech-g305','logitech-g203'],
        'g403':['logitech-g403','logitech-g703'],
        'g502-hero':['logitech-g502-hero','logitech-g502-lightspeed'],
        'logitech-g502-x':['logitech-g502-x','logitech-g502-x-plus'],
        'g903':['logitech-g903'],
        'logitech-pro-wireless':['logitech-g-pro-wireless'],
        'logitech-superlight':['logitech-pro-x-superlight','logitech-pro-x-superlight-2'],
    }.items():
        top_source=pose(group,'top');left_source=pose(group,'left')
        for ident in ids:
            buttons={b['id'] for b in SPECS[ident]['buttons']}
            controls={}
            for b in ['dpi','dpi-up','profile']:
                if b in buttons:controls[b]=[.5,.33 if b!='profile' else .44,.09,.06]
            left=side()
            if ident.startswith('logitech-g502'):
                controls={'dpi-up':[.19,.12,.07,.10],'dpi-down':[.17,.24,.07,.10],
                          'profile':[.54,.43,.075,.065],'scroll-mode':[.54,.33,.085,.065]}
                left['controls']['sniper']=[.27,.62,.15,.19]
            add([ident],source(top_source),source(left_source),layout(controls),left)
            if ident=='logitech-g-pro-wireless':
                definitions[ident]['button_views']={'dpi':'bottom'}
                definitions[ident]['top_layout']['controls'].pop('dpi',None)
                definitions[ident]['bottom']=source(pose(group,'bottom'))
                definitions[ident]['bottom_layout']={'controls':{'dpi':[.76,.43,.09,.055]},
                                                    'panels':[[.5,.12,.75,.13],[.5,.86,.75,.13]]}
            if 'back-right' in buttons:
                definitions[ident]['right']=source(left_source,flip=True)
                definitions[ident]['right_layout']=side({'forward-right':[.64,.32,.17,.105,9],
                                                        'back-right':[.46,.28,.17,.105,6]})
    g600=vendor('logitech-lgs9','**/G600/Images/G600_full.png')
    add(['logitech-g600'],source(g600,rotate=-135),source(g600),
        layout({'dpi':[.5,.34,.09,.06],'profile':[.5,.42,.09,.06]},g_shift_split=.71),
        keys(corners=[[.65,.46],[.89,.24],[.90,.56],[.72,.88]]))

    for ident, family in [('razer-naga-pro','razer-naga-pro'),
                          ('razer-naga-v2-pro','razer-naga-v2-pro'),
                          ('razer-naga-v2-hyperspeed','razer-naga-v2-hyperspeed'),
                          ('razer-basilisk-v3-pro','razer-basilisk'),
                          ('razer-basilisk-v3','razer-basilisk'),
                          ('razer-deathadder-v3-pro','razer-deathadder-pro')]:
        buttons={b['id'] for b in SPECS[ident]['buttons']}
        controls={k:v for k,v in dpi_pair().items() if k in buttons}
        left=keys(order=[1,2,3,4,5,6,7,8,9,10,11,12]) if 'side-12' in buttons else side()
        if 'sniper' in buttons:left['controls']['sniper']=[.25,.62,.15,.20]
        if 'scroll-mode' in buttons:controls['scroll-mode']=[.5,.33,.09,.055]
        add([ident],source(pose(family,'top')),source(pose(family,'left')),
            layout(controls),left)
        if 'profile' in buttons:
            definitions[ident]['button_views']={'profile':'bottom'}
            definitions[ident]['bottom']=source(pose(family,'bottom'))
            definitions[ident]['bottom_layout']={'controls':{'profile':[.75,.51,.085,.055]}}

    for ident, group, pattern in [
        ('attackshark-r1','attackshark-r1','**/ms_1/mouse/mouse_control_1.png'),
        ('attackshark-x3','attackshark-x3','**/mouse_control_1.png'),
    ]:
        top=vendor(group,pattern)
        add([ident],source(top),None,layout({'dpi':[.5,.34,.085,.06]} if ident.endswith('r1') else {}))
    for ident in ['delux-m800-m900-pro-3395','delux-m800-m900-pro-3950']:
        add([ident],source(vendor('delux-gaming-driver','**/Buttoninterface/mouse4.png')),None,
            layout({'dpi':[.5,.34,.085,.055]}))
    for ident, family in [('fantech-aria-xd7','fantech'),('glorious-model-o','glorious'),
                          ('pulsar-x2-crazylight','pulsar-x2'),('pulsar-xlite-crazylight','pulsar-xlite')]:
        add([ident],source(pose(family,'top')),source(pose(family,'left')),layout(),
            button_views={'dpi':'bottom'})
        definitions[ident]['bottom']=source(pose(family,'bottom'))
        definitions[ident]['bottom_layout']={'controls':{'dpi':[.25,.5,.085,.055]}}
    definitions['glorious-model-o']['button_views']={}
    definitions['glorious-model-o']['top_layout']['controls']={'dpi':[.5,.34,.085,.055]}
    definitions['glorious-model-o'].pop('bottom',None)
    add(['asus-rog-strix-carry'],source(pose('asus-carry','top')),source(pose('asus-carry','left')),
        layout({'dpi':[.5,.34,.085,.065]}))
    add(['madcatz-mmo-7-plus'],source(pose('madcatz','top')),source(pose('madcatz','left')),
        layout({**dpi_pair(True),'fire':[.15,.19,.075,.12]}),keys())
    add(['trust-gxt-970'],source(vendor('trust-gxt970','**/mouse/mouse_nr.png'),crop=[0,0,214,440]),
        source(vendor('trust-gxt970','**/mouse/mouse_nr.png'),crop=[210,0,418,440]),
        layout(dpi_pair()),keys(3,3))
    add(['redragon-m913'],source(vendor('redragon-m913','**/mouse_nr.png')),
        source(vendor('redragon-m908','**/mouse/IMPACT_Side.png')),
        layout({'fire':[.14,.18,.07,.12]}),keys())
    add(['utechsmart-venus-pro'],source(pose('venus-pro','top')),source(pose('venus-pro','left')),
        layout({'fire':[.14,.18,.07,.12]}),keys())
    add(['utechsmart-venus-mmo'],source(pose('venus-pro','top')),source(pose('venus-pro','left')),
        layout({**dpi_pair(True),'fire':[.14,.18,.07,.12]}),keys())
    from reviewed import apply
    return apply(definitions,SPECS,CACHE,vendor,web,source,layout,side,keys)


def provenance(path):
    result = {'file': str(path.relative_to(CACHE)),
              'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
    if path.is_relative_to(WEB):
        index = json.loads((path.parent/'index.json').read_text())
        result['page'] = index['page']
        match = next((r for r in index['images'] if r['file'] == path.name), None)
        if match: result['url'] = match['url']
    elif path.is_relative_to(VENDOR) and path.parent.name!='madcatz-assets':
        result['vendor_path_on_qinda'] = '/mnt/storage/qindamouse-vendor/' + str(path.relative_to(VENDOR))
    elif path.parent.name=='madcatz-assets':
        result['vendor_resource']='MadCatz H.U.D. v1.0.38 / mcz.allinone.devices.dll'
        result['png_offset']=int(path.stem.rsplit('-',1)[1])
        result['guide']='https://madcatz.com/FileUploads/SupportFile/Quick%20Start%20Guide%20%28M.M.O.7Plus%29%20web%20version.pdf'
    elif path.is_relative_to(CACHE/'tmp/pdfs'):
        sources=json.loads((CACHE/'tmp/pdfs/sources.json').read_text())
        key=next((k for k in sources if path.name.startswith(k.removesuffix('.pdf'))),None)
        if path.name.startswith('venus-photo'):key='venus-wired'
        if path.name.startswith('trust-'):key='trust-970.pdf'
        if path.name.startswith('fantech-photo'):key='fantech-aria.pdf'
        if path.name.startswith('basilisk-v3-'):key='basilisk-v3.pdf'
        result['manual']=sources.get(key,'')
        manual_path=CACHE/'tmp/pdfs'/(key if key and key.endswith('.pdf') else (str(key)+'.pdf'))
        if key and manual_path.exists():
            result['manual_sha256']=hashlib.sha256(manual_path.read_bytes()).hexdigest()
        result['extraction']=('Poppler page 5 at 1600 px; model-specific detachable plate' if '-plates' in path.name
                              else 'Poppler page 1 at 6000 px' if 'front-hi' in path.name
                              else 'Poppler page 4 at 1600 px' if 'overview' in path.name
                              else 'Poppler original embedded image, with its alpha mask where supplied')
    else:
        raise ValueError(f'Unrecorded source: {path}')
    return result


def assemble(definitions):
    catalogue = {'version':1, 'models':{}, 'outlines':{}}
    previous_file=Path(__file__).parent/'models/catalogue.json'
    previous=json.loads(previous_file.read_text()).get('outlines',{}) if previous_file.exists() else {}
    for ident, definition in definitions.items():
        if ident not in SPECS:
            continue
        model = {'views':{}, 'button_views':definition.get('button_views',{}),'notes':definition.get('notes',[]),
                 'undrawn_controls':definition.get('undrawn_controls',[])}
        views={view:{'source':definition.get(view),'layout':definition.get(view+'_layout',TOP if view=='top' else SIDE)}
               for view in ('top','left','right','bottom')}
        views.update(definition.get('extra_views',{}))
        for view,entry in views.items():
            ref = entry['source']
            if ref is None:
                continue
            if ref['path'] is None:
                raise ValueError(f'{ident}: missing {view} reference')
            path = ref['path']
            options = {k:v for k,v in ref.items() if k!='path'}
            drawing=deepcopy(entry['layout'])
            kind=drawing.get('kind',view)
            with Image.open(path) as original:
                opaque=('A' not in original.getbands() or original.getchannel('A').getextrema()[0]>=200)
            key = hashlib.sha256(('writable-alpha-v4'+str(path)+kind+json.dumps(options,sort_keys=True)+
                                  ('line-envelope-labels-v6' if options.get('line_art') else '')+
                                  ('measured-perimeter-v1' if options.get('line_art') and options.get('mask_polygon') else '')+
                                  ('alpha-before-rotation-v3' if options.get('rotate') else '')+
                                  ('opaque-margin-v5' if opaque and not options.get('line_art') else '')).encode()).hexdigest()[:16]
            if key not in catalogue['outlines']:
                if key in previous:
                    data=previous[key]
                else:
                    print('measure',ident,view,flush=True)
                    data = surface(path, kind, **options)
                    data.pop('layers')
                data['reference'] = provenance(path)
                catalogue['outlines'][key] = data
            geometry = catalogue['outlines'][key]
            drawing['outline'] = key
            drawing['zones'] = {}
            zones = [z['id'] for z in SPECS[ident].get('lighting',{}).get('zones',[])]
            # Device JSON uses a top-level zones list in the current schema.
            if not zones:
                zones = [z['id'] for z in SPECS[ident].get('zones',[])]
            ox,oy=geometry['origin'];w,h=geometry['size']
            for polygon in geometry['colour']:
                p=np.asarray(polygon);cx,cy=p.mean(axis=0)
                from reference import _area
                # A coloured plastic shell is not a giant lighting zone.
                if abs(_area(p))>w*h*.065:continue
                px,py=(cx-ox)/w,(cy-oy)/h
                roi=drawing.get('lighting_roi',[0,0,1,1])
                if drawing.get('colour_as_markings') or not (roi[0]<=px<=roi[2] and roi[1]<=py<=roi[3]):
                    drawing.setdefault('markings',[]).append([polygon])
                    continue
                candidate = ('wheel' if view=='top' and abs(px-.5)<.16 and py<.31 else
                             'dpi' if view=='top' and abs(px-.5)<.13 and .31<py<.53 else
                             'logo' if view=='top' and .25<px<.8 and py>.55 else
                             'front' if view=='top' and py<.12 else
                             'side' if view!='top' else 'base')
                if candidate=='base' and 'base' not in zones and 'strip' in zones:
                    candidate='strip'
                if len(zones)==1:
                    candidate=zones[0]
                if candidate in zones:
                    drawing['zones'].setdefault(candidate,[]).append(polygon)
                else:
                    drawing.setdefault('markings',[]).append([polygon])
            # Unlit reference photos still identify the actual wheel and badge
            # location. Zone geometry is explicit; no generic pentagon badges.
            for zone in zones:
                if zone in drawing['zones']:
                    continue
                if zone=='wheel' and view=='top':
                    x,y,bw,bh=drawing.get('wheel',TOP['wheel'])
                    cx,cy=ox+x*w,oy+y*h
                    strips=[]
                    for sx in [-1,1]:
                        xx=cx+sx*(bw*w/2-2.0)
                        strips.append(rounded([[xx-1,cy-bh*h*.32],[xx+1,cy-bh*h*.32],
                                               [xx+1,cy+bh*h*.32],[xx-1,cy+bh*h*.32]],1))
                    drawing['zones'][zone]=[p.round(2).tolist() for p in strips]
                elif zone=='receiver' and view=='top':
                    drawing['zones'][zone]=[rounded([[278,408],[290,408],[290,429],[278,429]],2).tolist()]
                elif zone in ('base','underglow') and view=='top':
                    body=R(*(np.asarray(p) for p in geometry['outline']))
                    ring=body.grow(-1)-body.grow(-3.8)
                    drawing['zones'][zone]=[p.round(2).tolist() for p in ring.polys()]
                elif zone=='logo' and view=='top':
                    glyph=[]
                    for polygon in geometry['details']+geometry['highlights']:
                        p=np.asarray(polygon);cx,cy=p.mean(axis=0)
                        px,py=(cx-ox)/w,(cy-oy)/h
                        if .27<px<.79 and .69<py<.95:
                            glyph.append(polygon)
                    if glyph:
                        drawing['zones'][zone]=glyph
                elif zone=='side' and view=='left' and drawing.get('controls'):
                    from model_art import _control
                    bounds=(ox,oy,w,h)
                    caps=[_control(bounds,v) for k,v in drawing['controls'].items() if k.startswith('side-')]
                    if caps:
                        cluster=caps[0]
                        for cap in caps[1:]:cluster=cluster|cap
                        ring=cluster.grow(1.7)-cluster
                        drawing['zones'][zone]=[p.round(2).tolist() for p in ring.polys()]
            if drawing.get('outline_only'):
                drawing['zones']={}
            model['views'][view]=drawing
        missing_zones=set(z['id'] for z in SPECS[ident].get('lighting',{}).get('zones',[])) - set(
            z for drawing in model['views'].values() for z in drawing['zones'])
        if ident=='logitech-g600' and 'side' in missing_zones:
            drawing=model['views']['left'];g=catalogue['outlines'][drawing['outline']]
            ox,oy=g['origin'];w,h=g['size']
            glyphs=[p for p in g['highlights'] if .65<(np.asarray(p).mean(axis=0)[0]-ox)/w<.95
                    and .24<(np.asarray(p).mean(axis=0)[1]-oy)/h<.91]
            if glyphs:drawing['zones']['side']=glyphs;missing_zones.remove('side')
        for index,zone in enumerate(sorted(missing_zones)):
            # A UI swatch is preferable to inventing an emitter position that
            # the reference does not show. It sits outside the shell.
            model['views']['top']['zones'][zone]=[ellipse(290,438-index*17,6,6).round(2).tolist()]
            model.setdefault('zone_swatches',[]).append(zone)
        if missing_zones:
            model['notes'].append('Lighting selectors below-right are separate swatches: the available reference does not expose these emitting surfaces.')
        catalogue['models'][ident]=model
    return catalogue


def main():
    definitions = build_definitions()
    if '--build' in sys.argv:
        wanted=sys.argv[sys.argv.index('--build')+1:]
        if wanted:
            definitions={k:v for k,v in definitions.items() if k in wanted}
        catalogue=assemble(definitions)
        target=Path(__file__).parent/'models/catalogue.json'
        import os
        temp=target.with_suffix(f'.json.{os.getpid()}.tmp')
        try:
            temp.write_text(json.dumps(catalogue,separators=(',',':'))+'\n')
            temp.replace(target)
        finally:temp.unlink(missing_ok=True)
        print('wrote',len(catalogue['models']),'model maps,',len(catalogue['outlines']),'measured outlines')
        return
    print('defined',len(set(definitions)&set(SPECS)), 'of',len(SPECS),'models')
    for ident in sorted(set(SPECS)-set(definitions)):
        print('missing model',ident)
    for ident, definition in sorted(definitions.items()):
        if ident not in SPECS: continue
        for view in ('top','left'):
            ref = definition.get(view)
            if ref is not None and ref['path'] is None:
                print('missing reference',ident,view)


if __name__ == '__main__':
    main()
