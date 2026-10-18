"""Regression checks for source-backed model art and real control layouts."""
from pathlib import Path
import json
import sys
import unittest

from qindamouse import art
from tests.test_art import path_polygons,_bbox

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools/artgen'))


class ModelIllustrations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalogue=json.loads((ROOT/'tools/artgen/models/catalogue.json').read_text())
        cls.specs={p.stem:json.loads(p.read_text()) for p in (ROOT/'qindamouse/devices').glob('*.json')}

    def test_every_device_selects_its_model_art(self):
        self.assertEqual(set(self.catalogue['models']),set(self.specs))
        for ident,spec in self.specs.items():
            self.assertEqual(spec['art'],ident,ident)
            self.assertTrue((art.ART_DIR/(ident+'.svg')).is_file(),ident)

    def test_all_established_physical_controls_remain_selectable(self):
        for ident,spec in self.specs.items():
            drawing=art.load_art(ident)
            found={e.ref for v in drawing.values() for e in v.elements if e.role=='button'}
            undrawn=set(self.catalogue['models'][ident].get('undrawn_controls',[]))
            expected={b['id'] for b in spec['buttons']}
            self.assertEqual(found,expected-undrawn,ident)
            for button in spec['buttons']:
                if button['id'] in undrawn:
                    self.assertTrue(button.get('driver',{}).get('art_hidden'),(ident,button['id']))

    def test_geometry_has_inspectable_sources_and_no_raster_payload(self):
        for geometry in self.catalogue['outlines'].values():
            ref=geometry['reference']
            self.assertRegex(ref['sha256'],r'^[0-9a-f]{64}$')
            self.assertTrue(ref.get('url') or ref.get('vendor_path_on_qinda') or
                            ref.get('vendor_resource') or ref.get('manual'),ref)
        for ident in self.specs:
            svg=(art.ART_DIR/(ident+'.svg')).read_text()
            self.assertNotIn('<image',svg,ident)
            self.assertNotIn('base64',svg,ident)

    def test_spatha_has_two_upper_keys_and_six_irregular_thumb_keys(self):
        views=art.load_art('asus-rog-spatha')
        self.assertTrue({'side-1','side-2'} <= {e.ref for e in views['top'].elements if e.role=='button'})
        self.assertEqual({e.ref for e in views['left'].elements if e.role=='button'},
                         {f'side-{n}' for n in range(3,9)})
        widths=[]
        for e in views['left'].elements:
            if e.role=='button':
                x0,_,x1,_=_bbox(path_polygons(e.d)[0]);widths.append(x1-x0)
        self.assertGreater(max(widths)/min(widths),1.8)

    def test_mmo_numbering_matches_column_legends(self):
        for ident in ['corsair-scimitar-rgb-elite','redragon-m908-impact','logitech-g600','razer-naga-pro']:
            elems={e.ref:e for e in art.load_art(ident)['left'].elements if e.role=='button'}
            boxes={k:_bbox(path_polygons(v.d)[0]) for k,v in elems.items()}
            self.assertGreater(boxes['side-1'][1],boxes['side-2'][1],ident)
            self.assertGreater(boxes['side-2'][1],boxes['side-3'][1],ident)
            self.assertLess(boxes['side-1'][0],boxes['side-4'][0],ident)

    def test_base_controls_are_on_the_underside(self):
        for ident,button in [('logitech-g-pro-wireless','dpi'),('razer-naga-pro','profile'),
                             ('razer-naga-v2-pro','profile'),('atk-f1-pro','dpi')]:
            views=art.load_art(ident)
            self.assertIn(button,{e.ref for e in views['bottom'].elements if e.role=='button'})
            self.assertNotIn(button,{e.ref for e in views['top'].elements if e.role=='button'})

    def test_delux_has_both_physical_shell_choices(self):
        for ident in ['delux-m800-m900-pro-3395','delux-m800-m900-pro-3950']:
            views=art.load_art(ident)
            self.assertIn('m900',views)
            a=next(e.d for e in views['top'].elements if e.id=='shell')
            b=next(e.d for e in views['m900'].elements if e.id=='shell')
            self.assertNotEqual(a,b)

    def test_repeated_controls_have_view_specific_callout_bounds(self):
        from qindamouse.ui.editors import svg_bounds
        bounds=svg_bounds('delux-m800-m900-pro-3395')
        primary=bounds('btn-left','top')
        alternate=bounds('btn-left','m900')
        self.assertLess(primary[0],300)
        self.assertGreater(alternate[0],900)


class ReferenceGeometry(unittest.TestCase):
    def test_a_closed_curve_with_one_corner_retains_its_area(self):
        import numpy as np
        from geom import poly_d
        t=np.linspace(0,2*np.pi,100,endpoint=False)
        r=20*(1-np.cos(t))
        points=np.stack([40+r*np.sin(t),60+r*np.cos(t)],axis=1)
        polygons=path_polygons(poly_d(points),.5)
        self.assertEqual(len(polygons),1)
        p=np.asarray(polygons[0]);x,y=p[:,0],p[:,1]
        area=abs(np.sum(x*np.roll(y,-1)-np.roll(x,-1)*y)/2)
        self.assertGreater(area,1800)
        self.assertLess(area,1950)

    def test_opaque_background_is_removed_from_writable_and_shared_images(self):
        import numpy as np
        from PIL import Image
        from reference import _background_alpha
        pixels=np.full((30,30,4),255,dtype='uint8')
        pixels[8:22,10:20,:3]=35
        result=_background_alpha(Image.fromarray(pixels))
        self.assertEqual(result[0,0,3],0)
        self.assertEqual(result[15,15,3],255)

    def test_nested_rims_keep_their_hole(self):
        from model_art import _region
        from PyQt6.QtCore import QPointF
        region=_region([[[0,0],[20,0],[20,20],[0,20]],[[4,4],[16,4],[16,16],[4,16]]])
        self.assertTrue(region.qp.contains(QPointF(2,2)))
        self.assertFalse(region.qp.contains(QPointF(10,10)))


if __name__=='__main__':unittest.main()
