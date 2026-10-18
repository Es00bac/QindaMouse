"""Reviewed reference selections and physical layouts, keyed by model.

Coordinates describe the photographed projection, not an invented elevation.
A cropped detail keeps the source's projection when no clean flank is supplied.
"""
from copy import deepcopy
import json
from pathlib import Path


def apply(defs, specs, cache, vendor, web, source, layout, side, keys):
    def image(family, prefix):
        entries=json.loads((cache/'web'/family/'index.json').read_text())['images']
        found=[cache/'web'/family/r['file'] for r in entries if r['file'].startswith(prefix)]
        if not found:raise ValueError((family,prefix))
        return found[0]
    def set_views(ident, top=None, left=None, **kw):
        d=defs[ident]
        if top is not None:d['top']=source(top) if isinstance(top,Path) else top
        if left is not None:d['left']=source(left) if isinstance(left,Path) else left
        d.update(kw)
        return d
    def detail(ident, crop=(0,.10,.35,.72)):
        d=defs[ident];d['left']={**d['top'],'crop_body':list(crop)}
        d['left_layout']=side({'forward':[.26,.37,.18,.12], 'back':[.26,.57,.18,.12]})
        if any(b['id']=='sniper' for b in specs[ident]['buttons']):
            d['left_layout']['controls']['sniper']=[.40,.79,.22,.14]
        d.setdefault('notes',[]).append('Thumb detail retains the overview projection; no invented side elevation.')
    # RDCfg supplies real model overviews but several *_Side.png resources are
    # just the same top picture with software labels. Do not call these flanks.
    true_flanks=['m908-impact','m990-legend','legend-2','perdition','perdition-3']
    angled=['2858','2915','2928','2931-a-v1','2935-3395','m808-rgb','m998-rgb']
    for ident,d in defs.items():
        if not ident.startswith('redragon-') or ident=='redragon-m913':continue
        suffix=ident.removeprefix('redragon-')
        if suffix in angled:
            d['top']['rotate']=-135
            # Keep the actual three-quarter flank, with the real thumb caps.
            d['left']={**d['top'],'rotate':0}
            d['left_layout']=side({'forward':[.51,.63,.14,.08,-37],
                                          'back':[.64,.46,.14,.08,-37]})
            if suffix=='2858':
                d['left_layout']=keys(corners=[[.57,.48],[.85,.20],[.87,.62],[.62,.88]])
            d['top_layout']['wheel']=[.48,.26,.08,.13]
            projected={
                '2915':([.81,.25,.09,.22],{'dpi-up':[.80,.46,.08,.07],'dpi-down':[.77,.58,.08,.07]}),
                '2928':([.78,.27,.09,.24],{'dpi':[.73,.55,.08,.11]}),
                '2931-a-v1':([.80,.25,.10,.23],{'dpi':[.77,.53,.09,.12]}),
                '2935-3395':([.77,.26,.11,.24],{'dpi':[.76,.535,.09,.11]}),
                'm808-rgb':([.78,.28,.10,.23],{'dpi-up':[.76,.53,.08,.065],'dpi-down':[.71,.63,.08,.065],'profile':[.65,.74,.08,.065]}),
                'm998-rgb':([.78,.28,.10,.23],{'dpi-up':[.76,.53,.08,.065],'dpi-down':[.71,.63,.08,.065],'profile':[.65,.74,.08,.065]})}
            if suffix in projected:
                d['top_layout']['wheel'],d['top_layout']['controls']=projected[suffix]
                d['top_layout']['main_caps']={
                    'left':{'points':[[.48,.05],[.70,.01],[.70,.48],[.48,.51],[.31,.44],[.32,.26]]},
                    'right':{'points':[[.85,.03],[.93,.12],[.99,.43],[.84,.58],[.82,.44],[.87,.22]]}}
            if suffix=='2858':
                d['top_layout']['wheel']=[.78,.31,.10,.22]
                d['top_layout']['controls']={'fire':[.49,.36,.065,.10],
                    'dpi-up':[.77,.52,.08,.07], 'dpi-down':[.75,.64,.08,.07],
                    'profile':[.69,.77,.09,.06]}
                d['top_layout']['main_caps']={
                    'left':{'points':[[.48,.05],[.70,.01],[.70,.50],[.48,.52],[.31,.44],[.32,.26]]},
                    'right':{'points':[[.85,.03],[.93,.12],[.99,.43],[.84,.58],[.82,.44],[.87,.22]]}}
        elif suffix not in true_flanks:
            detail(ident)
        if suffix=='lavawolf':
            discs=[[65,90,15],[166,90,15],[115,105,15],[18,178,15],[20,216,15],[115,156,15],[116,189,15]]
            d['top']['software_labels']=discs
            d['left']['software_labels']=discs
            d['top_layout']['wheel']=[.50,.165,.10,.18]
            d['top_layout']['controls']={'dpi-up':[.50,.30,.12,.08],'dpi-down':[.50,.39,.12,.08]}
        if any(b['id']=='sniper' for b in specs[ident]['buttons']):
            d['left_layout']['controls'].pop('sniper',None)
            d['undrawn_controls']=['sniper']
            d.setdefault('notes',[]).append('The controller Sniper binding remains in the inspector: the supplied model render does not establish a separate actuator position.')
        if suffix in ('m990-legend','legend-2'):
            d['left_layout']=keys(4,4,corners=[[.30,.22],[.68,.22],[.68,.86],[.30,.86]])
        elif suffix=='m908-impact':
            d['left_layout']=keys(corners=[[.41,.16],[.73,.13],[.76,.78],[.43,.84]])
        elif suffix in ('perdition','perdition-3'):
            d['left_layout']=keys(corners=[[.37,.22],[.68,.20],[.68,.83],[.37,.84]])
    # Armoury carries a Gladius placeholder in the Impact/Pugio/TUF folders.
    # Their public product galleries identify the actual shell.
    set_views('asus-rog-pugio-ii',image('asus-pugio2','gallery-00'),image('asus-pugio2','gallery-08'))
    set_views('asus-rog-strix-impact-ii',image('asus-impact2','gallery-00'),image('asus-impact2','gallery-06'))
    set_views('asus-tuf-gaming-m3',image('asus-tufm3','gallery-01'),
              source(image('asus-tufm3','gallery-00'),rotate=0))
    set_views('asus-tuf-gaming-m5',image('asus-tufm5','gallery-00'),
              source(image('asus-tufm5','gallery-01'),flip=True))
    for ident in ['asus-rog-strix-impact-ii','asus-rog-pugio-ii']:
        d=defs[ident];d['button_views']={'dpi':'bottom'};d['top_layout']['controls'].pop('dpi',None)
        if ident.endswith('impact-ii'):
            d['bottom']=source(image('asus-impact2','gallery-07'))
            d['bottom_layout']={'controls':{'dpi':[.40,.39,.075,.05]}}
        else:
            d['bottom']=source(cache/'tmp/pdfs/pugio2-front-hi.png',crop=[858,1965,1143,2493],line_art=True)
            d['bottom_layout']={'controls':{'dpi':[.22,.31,.09,.10]}}
    for ident in ['asus-rog-pugio','asus-rog-pugio-ii']:
        d=defs[ident]
        d['right']=(source(vendor('asus-rog-armoury-ii','**/ROG Pugio/**/graphic_right.png'))
                    if ident=='asus-rog-pugio' else {**d['left'],'flip':True})
        d['right_layout']=side({'forward-right':[.65,.35,.16,.09,7], 'back-right':[.48,.32,.16,.09,4]})
    d=defs['asus-rog-gladius-ii-origin-pnk']
    d['left']=deepcopy(defs['asus-rog-gladius-ii-origin']['left'])
    # Gladius top caps, including their diagonal joint and substantial wheel.
    for ident,d in defs.items():
        if ident.startswith('asus-rog-gladius-ii'):
            d['top_layout']['wheel']=[.51,.19,.10,.17]
            if 'dpi' in d['top_layout']['controls']:d['top_layout']['controls']['dpi']=[.51,.36,.10,.09]
            d['left_layout']['controls'].update({'forward':[.36,.39,.17,.07,-10],'back':[.52,.35,.15,.07,-6]})
    # Carry's small ergonomic shell and actual side; crop out dimension leaders.
    carry=image('asus-carry','06-')
    d=set_views('asus-rog-strix-carry',source(carry,rotate=-35),source(image('asus-carry','03-'),crop_body=[0,0,1,.80]))
    d['top_layout']=layout({'dpi':[.48,.32,.10,.065]},wheel=[.48,.20,.10,.15])
    # The gallery sequence is reviewed explicitly. Shape-ranking cannot tell
    # a mouse's underside from its top or a USB receiver from a mouse.
    corsair={
        'dark-core':('00-','18-'), 'glaive':('00-','00-'),
        'harpoon':('00-','00-'), 'harpoon-wireless':('06-','02-'),
        'ironclaw':('03-','04-'), 'ironclaw-wireless':('00-','00-'),
        'katar':('00-','17-'), 'katar-elite':('00-','08-'),
        'm55':('00-','01-'), 'm65-pro':('08-','10-'),
        'm65-elite':('03-','04-'), 'm65-ultra':('00-','18-'),
        'nightsword':('00-','07-'), 'sabre':('00-','12-'),
        'sabre-old':('00-','00-'), 'scimitar':('17-','23-')}
    for ident,d in defs.items():
        if not ident.startswith('corsair-'):continue
        old=d['top']['path']
        group=next(k for k in corsair if old and old.parent.name=='corsair-'+k)
        tp,lf=corsair[group];d['top']=source(image('corsair-'+group,tp));d['left']=source(image('corsair-'+group,lf))
        if group in ('glaive','harpoon','sabre-old'):
            d['top']['rotate']=-45
            d['top_layout']['wheel']=[.48,.23,.08,.12]
            d['left_layout']=side({'forward':[.30,.48,.095,.07,35],'back':[.42,.58,.095,.07,35]})
            d['top_layout']['wheel']=[.67 if group=='glaive' else .63 if group=='harpoon' else .71,.13,.10,.15]
            for key in d['top_layout']['controls']:
                d['top_layout']['controls'][key]=[.74 if group=='glaive' else .70,.27,.09,.08]
            if group=='sabre-old':
                for key,y in [('dpi-up',.23),('dpi-down',.35)]:
                    if key in d['top_layout']['controls']:d['top_layout']['controls'][key]=[.32,y,.065,.09]
        if group=='ironclaw-wireless':
            d['left']={**d['top'],'crop_body':[0,.04,.50,.65]}
            d['left_layout']=side({'forward':[.36,.49,.20,.09], 'back':[.39,.68,.20,.09],
                                  'sniper':[.56,.72,.16,.12]})
        if group.startswith('m65'):
            d['top_layout']['wheel']=[.52,.20,.105,.17]
            d['top_layout']['controls']={k:[.52,.36 if k=='dpi-up' else .43,.10,.06]
                                         for k in d['top_layout']['controls']}
            d['left_layout']=side({'forward':[.48,.28,.14,.06,-9], 'back':[.62,.25,.14,.06,-6],
                                  'sniper':[.53,.60,.12,.26,-16]})
        if group=='dark-core':
            d['top_layout']['wheel']=[.53,.20,.10,.16]
            d['left_layout']=side({'forward':[.42,.36,.14,.10,-9],'back':[.57,.35,.14,.10,-4]})
        if group=='nightsword':
            for key,y in [('dpi-up',.14),('dpi-down',.24)]:
                if key in d['top_layout']['controls']:d['top_layout']['controls'][key]=[.40,y,.055,.065]
            d['top_layout']['wheel']=[.60,.17,.09,.18]
            if 'profile' in d['top_layout']['controls']:d['top_layout']['controls']['profile']=[.60,.34,.09,.06]
        if group=='scimitar':
            d['top_layout']['wheel']=[.50,.22,.085,.14]
            d['top_layout']['controls']={k:[.50,.37 if k=='dpi-up' else .44,.09,.06]
                                         for k in d['top_layout']['controls']}
            d['left_layout']=keys(corners=[[.37,.29],[.79,.15],[.82,.80],[.43,.93]],slider=True)
        if group=='m55' and d.get('right'):
            d['right']=source(image('corsair-m55','02-'))
    # Original KATAR has no thumb keys and a different shell from KATAR PRO.
    d=set_views('corsair-katar',source(image('katar-original','01-'),rotate=-45))
    d['left']=None;d['top_layout']=layout({'dpi':[.68,.26,.10,.07]},wheel=[.62,.10,.11,.13])
    d=set_views('corsair-glaive-rgb-pro',image('corsair-glaive-pro','00-'))
    d['top_layout']=layout({'dpi-up':[.60,.33,.075,.055],'dpi-down':[.60,.405,.075,.055]},wheel=[.60,.18,.09,.17])
    # Pixel measurements of the manufacturer's cleanly visible profile in its
    # own scene photo. Exclude the desk/wall rather than borrowing another SKU.
    edge=[(10,103),(33,89),(51,77),(67,70),(78,53),(87,42),(103,36),(122,36),
          (140,39),(149,30),(153,18),(170,13),(190,10),(208,9),(232,12),(253,13),
          (278,17),(301,25),(323,37),(344,54),(362,76),(377,97),(391,119),(397,128),
          (405,142),(411,151),(409,157),(392,160),(324,163),(231,168),(131,174),
          (57,167),(35,163),(27,158),(23,148),(16,142),(12,132),(16,123),(13,114)]
    d['left']=source(image('corsair-glaive-pro','08-'),crop=[720,752,1840,1248],
                     mask_polygon=[[round(x*8/3,2),round(y*8/3,2)] for x,y in edge])
    d['left_layout']=side({
        'forward':{'points':[[.506,.358],[.643,.291],[.643,.442],[.519,.509]]},
        'back':{'points':[[.658,.297],[.763,.321],[.760,.424],[.658,.448]]}})
    set_views('corsair-katar-pro-wireless',image('corsair-katar-wireless','00-'),image('corsair-katar-wireless','21-'))
    d=defs['corsair-katar-pro-wireless'];d['top_layout']=layout({'dpi':[.50,.34,.09,.07]},wheel=[.50,.18,.10,.15])
    d=set_views('corsair-sabre-pro',image('corsair-sabre-norgb','00-'),image('corsair-sabre-norgb','12-'))
    d['top_layout']=layout({},wheel=[.50,.17,.09,.17]);d['button_views']={'dpi':'bottom'}
    d['bottom']=source(image('corsair-sabre-norgb','11-'));d['bottom_layout']={'controls':{'dpi':[.50,.65,.09,.055]}}
    d=set_views('corsair-sabre-rgb-pro-wireless',image('corsair-sabre-wireless','00-'),image('corsair-sabre-wireless','08-'))
    d['top_layout']=layout({'dpi':[.50,.345,.09,.07]},wheel=[.50,.17,.09,.17])
    # Choose neutral/black product elevations, preserving each chassis family.
    for group,ids in {
        'logitech-g305':['logitech-g305'], 'logitech-g203':['logitech-g203'],
        'g403':['logitech-g403','logitech-g703'],
        'g502-hero':['logitech-g502-hero','logitech-g502-lightspeed'],
        'logitech-g502-x':['logitech-g502-x','logitech-g502-x-plus'],
        'g903':['logitech-g903'],'logitech-pro-wireless':['logitech-g-pro-wireless'],
        'logitech-superlight':['logitech-pro-x-superlight','logitech-pro-x-superlight-2']}.items():
        records=json.loads((cache/'web'/group/'index.json').read_text())['images']
        def named(*parts):
            return next((cache/'web'/group/r['file'] for r in records if all(x in r['file'].lower() for x in parts)),None)
        top=named('top-angle','black') or named('gallery-1') or named('top-angle')
        left=named('profile-left','black') or named('profile-left') or named('gallery-4') or named('gallery-2')
        if group=='logitech-superlight':
            top=named('top-angle','black') or named('top-angle','white');left=named('profile','black') or named('profile','magenta')
        if not top or not left:raise ValueError(('Logitech elevations',group,top,left))
        for ident in ids:
            d=set_views(ident,top,left)
            if group=='g903':
                d['left']=source(image(group,'05-'))
            if ident=='logitech-g-pro-wireless':
                d['bottom']=source(named('gallery-5'))
                d['bottom_layout']={'controls':{'dpi':[.30,.35,.085,.055]}}
    # Logitech G600 has three finger caps and a 4 by 3 thumb grid.
    set_views('logitech-g502-x',image('logitech-g502-x-wired','01-'),image('logitech-g502-x-wired','07-'))
    # The current gallery opens with a purple decorative-plastic variant.
    # Use the neutral black shell so its coloured grips are not lighting.
    defs['logitech-g502-x-plus']['top']=source(image('logitech-g502-x','02-'))
    defs['logitech-g502-x-plus']['top_layout']['lighting_roi']=[0,.55,1,.92]
    defs['logitech-g502-x-plus']['left_layout']['colour_as_markings']=True
    g600=vendor('logitech-lgs9','**/G600/Images/G600_full.png')
    d=set_views('logitech-g600',source(g600,rotate=-135),source(g600))
    d['top_layout']=layout({'dpi':[.75,.485,.08,.06],'profile':[.72,.57,.08,.06]},wheel=[.78,.35,.075,.19],g_shift_split=.87,
        main_caps={'g-shift':{'points':[[.89,.13],[.97,.21],[.98,.54],[.89,.72],[.85,.67],[.91,.43]]},
                   'left':{'points':[[.52,.02],[.64,.01],[.64,.24],[.72,.25],[.71,.43],[.58,.44],[.43,.34],[.43,.19]]},
                   'right':{'points':[[.68,.01],[.88,.04],[.91,.12],[.91,.31],[.87,.49],[.82,.69],[.78,.71],[.73,.62],[.74,.44],[.69,.40]]}})
    d['left_layout']=keys(corners=[[.65,.43],[.89,.225],[.925,.54],[.70,.79]])
    # Razer manuals distinguish the two-button DPI Naga Pro, V2's mode switch,
    # HyperSpeed's left-edge DPI pair, and each model's underside profile key.
    pdf=cache/'tmp/pdfs'
    for ident,n in [('razer-naga-pro','naga-pro'),('razer-naga-v2-pro','naga-v2-pro'),('razer-naga-v2-hyperspeed','naga-v2-hs')]:
        d=defs[ident]
        if n=='naga-pro':
            d['top']=source(pdf/(n+'-overview.png'),crop=[207,328,583,923],line_art=True,
                             mask_polygon=[[140,0],[99,14],[60,27],[35,43],[22,61],[16,90],[15,130],
                                 [19,170],[35,218],[3,235],[0,257],[12,259],[0,276],[0,296],[12,302],
                                 [0,324],[0,342],[12,348],[0,367],[1,386],[18,400],[30,398],[27,431],
                                 [35,480],[60,531],[93,560],[132,579],[190,589],[237,580],[285,554],
                                 [327,514],[345,465],[362,409],[369,349],[374,250],[374,178],[370,166],
                                 [340,138],[326,114],[315,82],[306,53],[293,40],[245,26],[200,11],[198,2]],
                             erase=[[86,84,22],[241,87,22],[161,136,23],[115,189,21],[220,191,22],[193,243,24],[193,294,24]])
            d['bottom']=source(pdf/(n+'-overview.png'),crop=[644,328,1019,923],line_art=True,
                                erase=[[101,133,25],[273,133,25],[67,286,25],[226,322,24],[133,343,24],[133,392,23],[200,373,24],[83,465,25],[289,465,25]])
            d['bottom_layout']={'controls':{'profile':[.26,.585,.10,.055]}}
            d['top_layout']=layout({'dpi-up':[.45,.41,.10,.065],'dpi-down':[.45,.49,.10,.065]},wheel=[.45,.22,.11,.18])
        elif n=='naga-v2-pro':
            d['top']=source(pdf/(n+'-overview.png'),crop=[241,255,591,810],line_art=True,
                             mask_polygon=[[130,0],[95,13],[58,24],[32,40],[20,58],[14,86],[14,126],
                                 [20,167],[33,202],[12,207],[0,218],[0,239],[12,245],[0,260],[0,280],
                                 [12,287],[0,302],[0,322],[12,329],[0,347],[0,367],[16,376],[24,373],
                                 [16,401],[26,446],[47,490],[75,522],[110,542],[149,551],[188,549],
                                 [228,538],[267,514],[294,482],[312,440],[328,390],[339,335],[345,268],
                                 [347,204],[345,165],[337,154],[310,128],[296,103],[289,73],[281,45],
                                 [267,34],[220,20],[185,8],[183,1]],
                             erase=[[80,61,21],[226,58,23],[157,109,24],[100,125,24],[209,125,24],[184,219,23],[183,261,23]])
            d['bottom']=source(pdf/(n+'-overview.png'),crop=[647,259,997,817],line_art=True,
                                erase=[[188,20,23],[99,122,24],[267,121,24],[245,210,23],[131,254,24],[189,256,24],[263,282,24],[189,402,25],[189,502,24]])
            d['bottom_layout']={'controls':{'profile':[.72,.51,.10,.06]}}
            d['top_layout']=layout({'dpi-up':[.45,.47,.10,.065]},wheel=[.45,.23,.11,.18])
        else:
            d['top']=source(image('razer-naga-v2-hyperspeed','00-'))
            d['top_layout']=layout({'dpi-up':[.12,.17,.065,.09],'dpi-down':[.12,.29,.065,.09]},wheel=[.46,.22,.10,.17])
        # The guide's side is a true elevation rotated nose-left. Its numbering
        # is column bottom-to-top: 1/2/3 at the front, 10/11/12 at the back.
        if n=='naga-pro':
            d['left']=source(pdf/'naga-pro-plates.png',crop=[165,187,366,728],rotate=90,line_art=True,
                mask_polygon=[[9,51],[81,2],[164,155],[189,226],[195,284],[188,351],[159,412],[116,480],[78,538],[5,491]])
            d['left_layout']=keys(corners=[[.29,.25],[.55,.14],[.65,.67],[.38,.875]])
        elif n=='naga-v2-pro':
            d['left']=source(pdf/'naga-v2-pro-plates.png',crop=[244,165,414,660],rotate=90,line_art=True,
                mask_polygon=[[6,46],[74,5],[130,134],[168,228],[161,297],[131,366],[78,442],[52,493],[2,453]])
            d['left_layout']=keys(corners=[[.29,.25],[.56,.15],[.64,.72],[.36,.88]])
        else:
            d['left']=source(pdf/'naga-v2-hs-overview.png',crop=[516,275,708,801],rotate=90,line_art=True)
            d['left_layout']=keys(corners=[[.39,.20],[.67,.12],[.70,.78],[.44,.84]])
        if n!='naga-v2-hs':d['notes']=['Thumb view isolates this model’s actual 12-button detachable plate from its guide’s exploded drawing.']
    d=defs['razer-basilisk-v3-pro']
    d['top']=source(pdf/'basilisk-overview.png',crop=[153,450,470,1008],line_art=True,
                    erase=[[113,141,20],[167,169,20],[260,141,20],[207,224,20],[207,270,20]])
    d['top_layout']=layout({'scroll-mode':[.58,.405,.10,.06],'dpi-up':[.58,.475,.10,.06]},wheel=[.58,.265,.11,.18])
    d['left']=source(pdf/'basilisk-overview.png',crop=[535,450,725,1008],rotate=90,line_art=True,
                     erase=[[67,194,20],[128,255,20],[142,330,20]])
    d['left_layout']=side({'forward':[.46,.34,.12,.15,-10],'back':[.59,.26,.12,.15,-10],'sniper':[.35,.65,.12,.14]})
    d['bottom']=source(pdf/'basilisk-overview.png',crop=[779,449,1109,1008],line_art=True,
                       erase=[[137,54,20],[76,134,20],[198,135,20],[85,245,20],[142,262,20],
                              [227,242,20],[231,285,20],[276,334,20],[141,447,20],[143,499,20]])
    d['bottom_layout']={'controls':{'profile':[.61,.50,.08,.07]}}
    d=defs['razer-basilisk-v3']
    d['top']=source(pdf/'basilisk-v3-overview.png',crop=[150,581,417,1028],line_art=True,
        mask_polygon=[[135,15],[173,1],[222,35],[245,68],[252,112],[257,153],[263,188],
                      [258,233],[251,294],[239,350],[219,391],[187,420],[155,436],
                      [116,442],[84,436],[58,424],[35,405],[18,383],[4,350],[0,303],
                      [2,251],[12,208],[37,178],[44,125],[50,82],[73,57],[109,29]])
    d['top_layout']=layout({'scroll-mode':[.58,.405,.09,.055],'dpi-up':[.58,.475,.09,.055]},
                           wheel=[.58,.265,.10,.18],seam=[[.22,.607],[.60,.50],[.97,.349]])
    d['top_layout']['main_caps']={
        'left':{'points':[[.51,.03],[.205,.174],[.175,.292],[.175,.45],[.232,.606],[.517,.525],[.517,.03]]},
        'right':{'points':[[.654,.009],[.916,.113],[.966,.271],[.977,.346],[.662,.464],[.646,.009]]}}
    d['left']=source(pdf/'basilisk-v3-overview.png',crop=[534,585,690,1028],rotate=90,line_art=True)
    d['left_layout']=side({'sniper':[.34,.64,.10,.18],
                           'forward':[.46,.38,.13,.20],'back':[.61,.38,.13,.20]})
    d['bottom']=source(pdf/'basilisk-v3-overview.png',crop=[809,583,1073,1031],line_art=True)
    d['bottom_layout']={'controls':{'profile':[.43,.80,.10,.05]}}
    d.setdefault('notes',[]).append('Wired Basilisk V3 masterguide, not the V3 Pro: own shell, wheel controls, thumb trigger and underside profile button.')
    d=defs['razer-deathadder-v3-pro']
    d['top']=source(image('razer-deathadder-pro','04-'),mask_polygon=[
        [309,116],[310,123],[333,123],[335,116],[352,120],[376,130],[390,139],[394,148],
        [394,205],[394,248],[397,283],[399,311],[396,337],[389,358],[377,376],[360,391],
        [341,400],[323,403],[304,402],[285,396],[268,384],[257,369],[250,351],[247,333],
        [248,313],[251,296],[252,251],[252,195],[251,151],[250,137],[262,129],[284,122]])
    d['top_layout']=layout({},wheel=[.50,.185,.08,.16],
        seam=[[0,.49],[.2,.51],[.5,.51],[.8,.51],[1,.49]])
    detail('razer-deathadder-v3-pro',crop=(0,.25,.21,.73))
    d['left_layout']=side({'forward':[.24,.255,.20,.26],'back':[.24,.62,.20,.26]})
    # Attack Shark has clean model-specific product elevations. X3's physical
    # DPI button is not currently exposed by this device contract.
    for ident in ['attackshark-r1','attackshark-x3']:
        group=ident
        if ident.endswith('r1'):
            d=set_views(ident,image(group,'01-'));detail(ident)
            d['top_layout']=layout({'dpi':[.51,.36,.08,.08]},wheel=[.51,.18,.10,.15])
            d['left_layout']=side({'forward':[.21,.48,.075,.20],'back':[.21,.73,.075,.20]})
        else:
            d=set_views(ident,image(group,'06-'),source(image(group,'07-'),rotate=90))
            d['top_layout']=layout({},wheel=[.51,.18,.09,.14]);d['left_layout']=side({'forward':[.40,.34,.17,.08,-5],'back':[.57,.34,.17,.08]})
    # ATK's actual top mould, enlarged thumb edge, own perimeter underneath.
    defs['atk-f1-ultra']['top']=source(vendor('atk-hub','**/black-ultimate-DEN0qvsS.webp'))
    for ident,d in defs.items():
        if not ident.startswith(('atk-','vxe-')):continue
        detail(ident)
        d['top_layout']=layout({},wheel=[.50,.17,.09,.14])
        d['bottom']={**d['top']};d['bottom_layout']={'controls':{'dpi':[.23,.495,.075,.055]},'outline_only':True}
        d.setdefault('notes',[]).append('Base switch diagram uses this model shell perimeter and the ATK Hub base map; feet and labels omitted.')
    # Delux's broad controller IDs need both actual shapes in the view picker.
    for ident in ['delux-m800-m900-pro-3395','delux-m800-m900-pro-3950']:
        d=defs[ident];d['top']=source(vendor('delux-gaming-driver','**/Buttoninterface/mouse4.png'))
        detail(ident)
        m900=image('delux-m900','product-01')
        d['extra_views']={'m900':{'source':source(m900),
                                'layout':layout({'dpi':[.5,.345,.09,.06]},kind='top',buttons_from='top')},
                          'm900-thumb':{'source':source(m900,crop_body=[0,.10,.35,.72]),
                                        'layout':side({'forward':[.26,.37,.18,.12], 'back':[.26,.57,.18,.12]},
                                                      kind='left',buttons_from='left')}}
        d['notes']=['Controller family includes M800/M900 shells; both utility moulds are available in the view selector.']
    d=defs['fantech-aria-xd7'];d['top']=source(image('fantech','01-'))
    d['button_views']={'dpi':'bottom'};detail('fantech-aria-xd7')
    d['bottom']=source(pdf/'fantech-photo-000.png');d['bottom_layout']={'controls':{'dpi':[.73,.74,.12,.05]}}
    d=defs['glorious-model-o'];guide=image('glorious','model-o-guide-layout')
    d['top']=source(guide,crop=[225,80,530,680],erase_orange=True)
    d['left']=source(guide,crop=[720,220,1392,435],erase_orange=True)
    d['left_layout']=side({'forward':[.43,.51,.12,.09,-10],'back':[.56,.44,.12,.09,-8]})
    d['top_layout']=layout({'dpi':[.5,.35,.065,.08]},wheel=[.5,.20,.10,.16],
                           seam=[[0,.44],[.25,.49],[.5,.5],[.75,.49],[1,.44]])
    for ident,group in [('pulsar-x2-crazylight','pulsar-x2'),('pulsar-xlite-crazylight','pulsar-xlite')]:
        d=defs[ident];d['top']=source(image(group,'00-'));d['bottom']=source(image(group,'01-'))
        d['left']=source(image(group,'03-' if group=='pulsar-x2' else '02-'),rotate=90)
        d['left_layout']=side({'forward':[.38,.34,.16,.09,-4],'back':[.55,.34,.16,.09]})
        d['bottom_layout']={'controls':{'dpi':[.72,.47,.075,.055]}}
    # Mad Catz's five-direction actuator and thumb wheel are distinct parts.
    d=defs['madcatz-mmo-7-plus']
    d['top']=source(vendor('madcatz-assets','mcz.allinone.devices-312038.png'),preserve_components=True)
    d['left']=source(vendor('madcatz-assets','mcz.allinone.devices-807995.png'),rotate=90,preserve_components=True)
    d['top_layout']=layout({
        'fire':{'points':[[.29,.04],[.27,.25],[.30,.33],[.25,.29],[.22,.22],[.25,.06]]},
        'dpi-up':{'points':[[.57,.31],[.67,.34],[.68,.42],[.57,.38]]},
        'dpi-down':{'points':[[.45,.25],[.55,.22],[.55,.38],[.46,.37]]},
        'profile':{'points':[[.70,.23],[.78,.28],[.78,.46],[.70,.41]]},
        'side-11':[.10,.55,.09,.15]},wheel=[.62,.20,.11,.20],
        main_caps={
            'left':{'points':[[.33,.02],[.56,.01],[.55,.20],[.43,.24],[.44,.40],[.55,.42],[.55,.48],[.31,.41]]},
            'right':{'points':[[.72,.02],[.93,.11],[.98,.44],[.93,.58],[.62,.49],[.62,.44],[.81,.49],[.80,.27],[.71,.22]]}})
    d['button_views']={'side-11':'top'}
    d['left_layout']=side({'side-1':[.57,.46,.16,.06,-14], 'side-3':[.76,.405,.15,.06,-3],
                           'side-2':[.65,.55,.024,.04], 'side-5':[.65,.64,.025,.055],
                           'side-4':[.62,.64,.018,.05], 'side-6':[.68,.64,.018,.05],
                           'side-8':[.65,.73,.024,.04],
                           'side-7':[.60,.27,.055,.16], 'side-9':[.67,.27,.055,.16],
                           'side-10':[.47,.72,.14,.15,-10], 'side-12':[.83,.60,.12,.16,-7]})
    # Trust exposes a nine-button cluster, not an MMO twelve-key grid.
    d=defs['trust-gxt-970'];d['top']=source(pdf/'trust-970-clean-top.png')
    d['left']=source(pdf/'trust-970-clean-left.png')
    d['left_layout']=keys(3,3,corners=[[.29,.30],[.57,.22],[.63,.72],[.36,.80]],order=[1,2,3,4,5,6,7,8,9])
    # Wireless M913's actual overview: receiver is excluded by largest-component
    # selection. The enlarged thumb detail retains the photographed projection.
    d=set_views('redragon-m913',image('redragon-m913','00-'),image('redragon-m913','01-'))
    d['top_layout']=layout({'fire':[.18,.15,.07,.12]},wheel=[.48,.18,.09,.16])
    d['left_layout']=keys(corners=[[.08,.32],[.26,.37],[.30,.67],[.12,.62]])
    # Venus Pro and wired Venus have visibly different shell/front designs.
    hero=image('venus-pro','08-')
    d=set_views('utechsmart-venus-pro',source(hero,crop=[35,350,1980,1510],rotate=-135,trim_shadows=180),
                  source(hero,crop=[35,350,1980,1510],trim_shadows=180))
    d['top_layout']=layout({'fire':[.53,.55,.06,.17]},wheel=[.82,.39,.105,.26],
        main_caps={'left':{'points':[[.46,.15],[.64,.12],[.75,.27],[.67,.68],[.48,.64],[.36,.36]]},
                   'right':{'points':[[.80,.15],[.94,.20],[.99,.43],[.90,.70],[.83,.69],[.88,.47]]}})
    d['left_layout']=keys(corners=[[.742,.295],[.90,.10],[.93,.50],[.76,.69]])
    wired=pdf/'venus-photo-000.png'
    d=set_views('utechsmart-venus-mmo',source(wired,rotate=-135,remove_red=True),source(wired,remove_red=True))
    d['top_layout']=layout({'fire':[.466,.256,.06,.17],'dpi-up':[.752,.527,.09,.09],
                            'dpi-down':[.729,.626,.09,.09]},wheel=[.767,.278,.105,.25],
        main_caps={'left':{'points':[[.42,.05],[.64,.01],[.68,.08],[.63,.70],[.43,.59],[.36,.30]]},
                   'right':{'points':[[.85,.08],[.98,.20],[.99,.50],[.83,.69],[.80,.48],[.86,.35]]}})
    d['undrawn_controls']=['profile']
    d['notes']=['The pending hardware record 19 has no established physical cap or vendor writer. It stays in the inspector; no fictitious profile key is drawn.']
    d['left_layout']=keys(corners=[[.61,.59],[.81,.33],[.87,.66],[.67,.91]])
    return defs
