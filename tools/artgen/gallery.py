"""Regenerate model SVGs and a standalone visual review gallery.

Uses QtSvg for the same curves and flat theme tones as the application; the
private product-reference images are never needed by this command.
"""
from __future__ import annotations

from copy import deepcopy
import argparse
import hashlib
import html
import json
import os
from pathlib import Path
import sys
import textwrap
import xml.etree.ElementTree as ET

os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PyQt6.QtCore import QRectF,Qt
from PyQt6.QtGui import QGuiApplication,QImage,QPainter,QColor,QPen,QFont
from PyQt6.QtSvg import QSvgRenderer
from PIL import Image,ImageDraw,ImageFont

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from model_art import build,load_catalogue,write_docs

TONES={'body':'#2b3039','panel':'#3e4651','dark':'#14171c','line':'#5c6773',
       'glass':'#30dff7ff','accent':'#22d3ee'}
BG='#0f1115'
NS='{http://www.w3.org/2000/svg}'


def fragment(group,box,button_map=False):
    root=ET.Element(NS+'svg',{'viewBox':' '.join(map(str,box))})
    clone=deepcopy(group);root.append(clone)
    buttons=[e for e in clone.iter() if e.get('id','').startswith('btn-')]
    for element in clone.iter():
        if element.tag.replace(NS,'') not in ('path','rect','ellipse','circle'):continue
        ident=element.get('id','');role='button' if ident.startswith('btn-') else 'zone' if ident.startswith('zone-') else 'shell'
        tone=element.get('data-tone','panel' if role=='button' else 'body')
        colour='#22d3ee' if role=='zone' else TONES[tone]
        overlay=element.get('data-overlay')=='1'
        if role=='button' and button_map:colour=QColor.fromHsvF((buttons.index(element)*.618)%1,.55,.85).name()
        elif overlay:colour='none'
        element.set('fill',colour)
        stroke=element.get('data-stroke','1')!='0' and not (overlay and not button_map)
        element.set('stroke','#06080a' if stroke else 'none');element.set('stroke-width','1.15')
    return QSvgRenderer(ET.tostring(root))


def render(ident,svg,target,height=320):
    root=ET.fromstring(svg);groups=[g for g in root if g.get('id','').startswith('view-')]
    boxes=[tuple(map(float,g.get('data-viewbox').split())) for g in groups]
    scale=height/460;pad=18;header=42;gap=30
    width=pad+sum(round(box[2]*scale)+pad for box in boxes)
    canvas=QImage(width,header+2*height+gap+pad,QImage.Format.Format_ARGB32)
    canvas.fill(QColor(BG));p=QPainter(canvas);p.setRenderHint(QPainter.RenderHint.Antialiasing)
    font=QFont();font.setPixelSize(13);font.setBold(True);p.setFont(font);p.setPen(QColor('#edf2f7'))
    p.drawText(18,22,ident)
    left=pad;contact=[]
    for group,box in zip(groups,boxes):
        w=round(box[2]*scale);name=group.get('id')[5:]
        for row in range(2):
            renderer=fragment(group,box,row==1);top=header+row*(height+gap)
            renderer.render(p,QRectF(left,top,w,height))
            p.setPen(QColor('#91a1b1'));font.setPixelSize(10);p.setFont(font)
            p.drawText(left,top+height+13,name+(' — controls' if row else ''))
            if row:
                for element in group:
                    eid=element.get('id','')
                    if not eid.startswith('btn-'):continue
                    b=renderer.boundsOnElement(eid);cx=left+(b.center().x()-box[0])*scale;cy=top+(b.center().y()-box[1])*scale
                    rect=QRectF(cx-42,cy-8,84,16);p.setPen(QColor('#000000'));p.drawText(rect.translated(1,1),Qt.AlignmentFlag.AlignCenter,eid[4:])
                    p.setPen(QColor('#ffffff'));p.drawText(rect,Qt.AlignmentFlag.AlignCenter,eid[4:])
            elif name in ('top','left'):contact.append(canvas.copy(left,header,w,height))
        left+=w+pad
    p.end();canvas.save(str(target))
    return contact


def main():
    app=QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',nargs='?',type=Path,default=ROOT/'artifacts/illustrations-20261017')
    parser.add_argument('--render-existing',action='store_true',help='Render the existing SVGs without regenerating geometry.')
    args=parser.parse_args();out=args.output
    previews=out/'previews';previews.mkdir(parents=True,exist_ok=True)
    catalogue=load_catalogue();cards=[];manifest=[];font=ImageFont.load_default(size=12)
    for ident in sorted(catalogue['models']):
        path=ROOT/'qindamouse/art'/(ident+'.svg')
        if not args.render_existing:path=build(ident,catalogue).write(ROOT/'qindamouse/art')
        svg=path.read_text()
        thumb_views=render(ident,svg,previews/(ident+'.png'))
        card=Image.new('RGB',(360,250),BG);draw=ImageDraw.Draw(card)
        for i,view in enumerate(thumb_views[:2]):
            # QImage -> PNG bytes keeps the contact sheet a rendering of our
            # own SVG, with no dependency on a manufacturer bitmap.
            from PyQt6.QtCore import QBuffer,QIODevice
            import io
            buffer=QBuffer();buffer.open(QIODevice.OpenModeFlag.WriteOnly);view.save(buffer,'PNG')
            image=Image.open(io.BytesIO(bytes(buffer.data()))).convert('RGB');image.thumbnail((175,205))
            card.paste(image,(i*180+(180-image.width)//2,0))
        for row,line in enumerate(textwrap.wrap(ident,44)):draw.text((6,210+row*15),line,font=font,fill='#e7edf5')
        cards.append(card)
        manifest.append({'model':ident,'svg_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
                         'views':list(catalogue['models'][ident]['views']),
                         'inspector_only':catalogue['models'][ident].get('undrawn_controls',[])})
        print('rendered',ident,flush=True)
    pages=[]
    for start in range(0,len(cards),24):
        sheet=Image.new('RGB',(1440,1500),BG)
        for i,card in enumerate(cards[start:start+24]):sheet.paste(card,((i%4)*360,(i//4)*250))
        name=f'catalogue-{start//24+1:02d}.png';sheet.save(out/name);pages.append(name)
    write_docs()
    (out/'manifest.json').write_text(json.dumps({'models':len(manifest),'catalogue_sha256':hashlib.sha256((ROOT/'tools/artgen/models/catalogue.json').read_bytes()).hexdigest(),'illustrations':manifest},indent=2)+'\n')
    sections=[]
    for row in manifest:
        ident=row['model'];notes=' '.join(catalogue['models'][ident].get('notes',[]))
        sections.append(f'<article data-name="{ident}"><h2>{ident}</h2><a href="previews/{ident}.png"><img loading="lazy" src="previews/{ident}.png" alt="{ident}: illustration and control map"></a><p>{html.escape(notes)}</p><a href="../../qindamouse/art/{ident}.svg">SVG source</a></article>')
    page='''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>QindaMouse model illustrations</title><style>body{font:16px system-ui;background:#0f1115;color:#e7edf5;margin:24px}a{color:#55cde5}input{padding:12px;background:#252d36;color:white;border:1px solid #596674;width:min(80%,600px)}article{margin:28px 0;padding:16px;border:1px solid #364150;border-radius:10px}h2{font-size:17px}img{max-width:100%;max-height:750px}p{max-width:1000px;color:#acbacb}</style><h1>MODEL_COUNT model illustrations</h1><p>Measured model geometry in theme colours. Upper row: illustration. Lower row: selectable control map. Manufacturer source records and any limits are in <a href="../../docs/ART_MODELS.md">the model catalogue</a>.</p><input id="filter" placeholder="Filter by model or manufacturer" aria-label="Filter illustrations">'''+''.join(sections)+'''<script>document.querySelector('#filter').addEventListener('input',e=>{const q=e.target.value.toLowerCase();document.querySelectorAll('article').forEach(a=>a.hidden=!a.dataset.name.includes(q))});</script></html>'''
    (out/'index.html').write_text(page.replace('MODEL_COUNT',str(len(manifest))))
    print('complete:',len(manifest),'models;',len(pages),'contact sheets',flush=True)


if __name__=='__main__':main()
