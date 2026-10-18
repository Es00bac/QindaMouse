"""Measure product-reference surfaces as editable vector paths.

Authoring only: Pillow reads the private reference cache, never at runtime.
The resulting paths, reference hashes and hand-aligned control outlines are
stored separately from the original images. No image is embedded in an SVG.
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
import hashlib
import math

import numpy as np
from PIL import Image, ImageDraw, ImageFilter


def _area(points):
    p = np.asarray(points)
    return float(np.sum(p[:, 0] * np.roll(p[:, 1], -1)
                        - p[:, 1] * np.roll(p[:, 0], -1)) / 2)


def _rdp(points, tolerance):
    points = np.asarray(points, float)
    if len(points) < 3:
        return points
    start, end = points[0], points[-1]
    delta = end - start
    length = np.linalg.norm(delta)
    if length:
        distances = np.abs(delta[0] * (start[1] - points[:, 1])
                           - (start[0] - points[:, 0]) * delta[1]) / length
    else:
        distances = np.linalg.norm(points - start, axis=1)
    index = int(np.argmax(distances))
    if distances[index] <= tolerance:
        return points[[0, -1]]
    return np.vstack((_rdp(points[:index + 1], tolerance)[:-1],
                      _rdp(points[index:], tolerance)))


def contours(mask, tolerance=0.6, minimum_area=3.0):
    """Closed, consistently wound contours, including holes, of a pixel mask."""
    solid = np.pad(np.asarray(mask, bool), 1)
    edges = defaultdict(list)
    # Clockwise outer edges: occupied pixels remain on the right.
    for y, x in np.argwhere(solid[1:-1, 1:-1]):
        row, col = y + 1, x + 1
        if not solid[row - 1, col]:
            edges[(x, y)].append((x + 1, y))
        if not solid[row, col + 1]:
            edges[(x + 1, y)].append((x + 1, y + 1))
        if not solid[row + 1, col]:
            edges[(x + 1, y + 1)].append((x, y + 1))
        if not solid[row, col - 1]:
            edges[(x, y + 1)].append((x, y))
    result = []
    directions = {(1, 0): 0, (0, 1): 1, (-1, 0): 2, (0, -1): 3}
    while edges:
        start = next(iter(edges))
        current = start
        previous = (start[0] - 1, start[1])
        points = []
        while True:
            points.append(current)
            candidates = edges[current]
            incoming = directions[(current[0] - previous[0], current[1] - previous[1])]
            def order(candidate):
                outgoing = directions[(candidate[0] - current[0], candidate[1] - current[1])]
                return {1: 0, 0: 1, 3: 2, 2: 3}[(outgoing - incoming) % 4]
            following = min(candidates, key=order)
            candidates.remove(following)
            if not candidates:
                del edges[current]
            previous, current = current, following
            if current == start:
                break
        if len(points) < 4 or abs(_area(points)) < minimum_area:
            continue
        # Split the ring at its farthest point; avoid a degenerate RDP chord.
        p = np.asarray(points, float)
        opposite = int(np.argmax(np.linalg.norm(p - p[0], axis=1)))
        p = np.vstack((_rdp(p[:opposite + 1], tolerance)[:-1],
                       _rdp(np.vstack((p[opposite:], p[:1])), tolerance)[:-1]))
        if len(p) >= 3:
            result.append(p)
    return result


def _background_alpha(image, tolerance=90):
    rgba = np.asarray(image.convert('RGBA')).copy()
    if rgba[:, :, 3].min() < 200:
        return rgba
    # Official product galleries commonly use an opaque white background.
    # fromarray() can be a read-only memory view. Pillow floodfill silently
    # leaves such images unchanged; force an independently writable image.
    clean = Image.fromarray(rgba).copy()
    for point in ((0, 0), (image.width - 1, 0), (0, image.height - 1),
                  (image.width - 1, image.height - 1)):
        pixel = clean.getpixel(point)
        if pixel[3] and (min(pixel[:3]) > 235 or max(pixel[:3]) < 25):
            ImageDraw.floodfill(clean, point, (0, 0, 0, 0), thresh=tolerance)
    return np.asarray(clean).copy()


def surface(path: Path, view: str, *, crop=None, flip=False, rotate=0,
            levels=0, cable=True, line_art=False, erase=None, crop_body=None, remove_red=False,
            debug_path=None, trim_shadows=None, erase_orange=False, software_labels=False,
            preserve_components=False, mask_polygon=None, background_tolerance=90):
    """Return vector surface layers and the normalized image-to-view mapping.

    Crops are explicit source pixels; no perspective warping or made-up side
    elevations. Aspect ratio is preserved. Top/side references can therefore
    retain a photographed three-quarter projection where that is the source.
    """
    original = path.read_bytes()
    image = Image.open(path).convert('RGBA')
    if crop:
        image = image.crop(crop)
    if mask_polygon:
        solid=Image.new('L',image.size,0)
        ImageDraw.Draw(solid).polygon([tuple(p) for p in mask_polygon],fill=255)
        image.putalpha(solid)
    if software_labels:
        a=np.asarray(image).copy()
        white=(a[:,:,:3].min(axis=2)>195)&(a[:,:,3]>200)
        painter=ImageDraw.Draw(image)
        discs=[]
        if isinstance(software_labels,list):discs=software_labels
        else:
            for ring in contours(white,minimum_area=50):
                x0,y0=ring.min(axis=0);x1,y1=ring.max(axis=0);w,h=x1-x0,y1-y0
                if 12<w<42 and 12<h<42 and .7<w/h<1.35 and .64<_area(ring)/(w*h)<.88:
                    discs.append([(x0+x1)/2,(y0+y1)/2,max(w,h)/2+2])
        for cx,cy,r in discs:
            yy,xx=np.ogrid[:a.shape[0],:a.shape[1]];distance=(xx-cx)**2+(yy-cy)**2
            annulus=a[(distance>(r+2)**2)&(distance<(r+8)**2)]
            opaque=annulus[annulus[:,3]>200]
            fill=(tuple(int(v) for v in np.median(opaque,axis=0)) if len(opaque)>len(annulus)*.55 else (0,0,0,0))
            painter.ellipse((cx-r,cy-r,cx+r,cy+r),fill=fill)
    if line_art:
        # Remove a manual's complete coloured callout discs, including the
        # black letters inside them, before measuring the physical drawing.
        a=np.asarray(image)
        green=(a[:,:,1].astype(float)>a[:,:,0]+45.) & (a[:,:,1].astype(float)>a[:,:,2]+45.)
        painter=ImageDraw.Draw(image)
        for ring in contours(green,minimum_area=12):
            x0,y0=ring.min(axis=0);x1,y1=ring.max(axis=0)
            if min(x1-x0,y1-y0)<5:continue
            radius=max(x1-x0,y1-y0)/2+2
            cx,cy=(x0+x1)/2,(y0+y1)/2
            painter.ellipse((cx-radius,cy-radius,cx+radius,cy+radius),fill='white')
    if erase and not line_art:
        painter = ImageDraw.Draw(image)
        for cx, cy, radius in erase:
            painter.ellipse((cx-radius,cy-radius,cx+radius,cy+radius),fill='white')
    if line_art:
        # An official manual's closed outside stroke is the silhouette. Its
        # white interior is solid plastic, not a transparent hole.
        pixels=np.asarray(image).copy()
        colour=pixels[:,:,:3].max(axis=2).astype(float)-pixels[:,:,:3].min(axis=2)
        pixels[colour>45,:3]=255
        image=Image.fromarray(pixels)
        ink=(np.asarray(image.convert('L')) < 150)&(pixels[:,:,3]>100)
        # Manual callout masks can interrupt a thin outside stroke. The
        # per-row outside envelope retains both edges without mistaking a
        # closed foot or sensor drawing for the whole mouse.
        envelope=np.zeros(ink.shape,dtype='uint8')
        for y,row in enumerate(ink):
            xs=np.flatnonzero(row)
            if len(xs):envelope[y,xs[0]:xs[-1]+1]=255
        if mask_polygon:
            # A measured perimeter stays complete where a manual callout
            # interrupts the outside ink; the interior detail is independent.
            envelope=(pixels[:,:,3]>100).astype('uint8')*255
        solid=Image.fromarray(envelope).filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.MinFilter(3))
        image.putalpha(solid)
    if rotate:
        # Remove an opaque gallery background before rotation introduces
        # transparent corners. Otherwise the white rectangle becomes part of
        # the mouse silhouette and its controls are normalized incorrectly.
        image.thumbnail((900,900),Image.Resampling.LANCZOS)
        image=Image.fromarray(_background_alpha(image,background_tolerance))
        image = image.rotate(rotate, expand=True,resample=Image.Resampling.BICUBIC)
    if flip:
        image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    image.thumbnail((900,900),Image.Resampling.LANCZOS)
    rgba = _background_alpha(image,background_tolerance)
    if erase_orange:
        rgb=rgba[:,:,:3].astype(float)
        annotations=(rgb[:,:,0]>170)&(rgb[:,:,0]>rgb[:,:,1]*1.15)&(rgb[:,:,1]>rgb[:,:,2]*1.7)&(rgb[:,:,2]<100)
        median=np.asarray(Image.fromarray(rgba).convert('RGB').filter(ImageFilter.MedianFilter(21)))
        rgba[annotations,:3]=median[annotations]
        rgba[annotations,3]=0
    if remove_red:
        rgb=rgba[:,:,:3].astype(float)
        red=(rgb[:,:,0]>rgb[:,:,1]*1.4)&(rgb[:,:,0]>rgb[:,:,2]*1.4)
        rgba[red,3]=0
    alpha = Image.fromarray(rgba[:, :, 3]).filter(ImageFilter.GaussianBlur(.65))
    mask = np.asarray(alpha) > 100
    outer_mask=mask
    if trim_shadows is not None:
        outer_mask=mask & (rgba[:,:,:3].min(axis=2)<trim_shadows)
    if cable and view == 'top' and mask.any():
        widths = mask.sum(axis=1)
        broad = np.flatnonzero(widths > widths.max() * 0.3)
        if len(broad):
            mask[:max(0, int(broad[0]) - 4)] = False
    outer = contours(outer_mask, tolerance=1.2, minimum_area=50)
    if outer and not preserve_components:
        # Remove detached software callouts, arrows and neighbouring products.
        # A crop remains explicit when a reference contains multiple views.
        outline = max(outer, key=lambda p: abs(_area(p)))
        area_mask = Image.new('L', image.size, 0)
        ImageDraw.Draw(area_mask).polygon([tuple(p) for p in outline], fill=255)
        if erase_orange:mask=np.asarray(area_mask)>0
        else:mask &= np.asarray(area_mask) > 0
    ys, xs = np.where(mask)
    if not len(xs):
        raise ValueError(f'{path}: reference has no opaque body')
    bounds = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
    rgba[~mask, 3] = 0
    rgba[:, :, 3] = np.asarray(Image.fromarray((mask*255).astype('uint8'))
                              .filter(ImageFilter.GaussianBlur(.75)))
    image = Image.fromarray(rgba).crop(bounds)
    if crop_body:
        bw,bh=image.size
        image=image.crop((round(crop_body[0]*bw),round(crop_body[1]*bh),
                         round(crop_body[2]*bw),round(crop_body[3]*bh)))
    max_width, max_height = (266, 410) if view in ('top', 'bottom') else (552, 300)
    scale = min(max_width / image.width, max_height / image.height)
    target = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
    image = image.resize(target, Image.Resampling.LANCZOS)
    if debug_path:
        Path(debug_path).parent.mkdir(parents=True,exist_ok=True)
        image.save(debug_path)
    rgba = np.asarray(image)
    mask = rgba[:, :, 3] > 100
    # A small median filter removes JPEG speckle, retaining seams and grip texture.
    gray = np.asarray(image.convert('L').filter(ImageFilter.MedianFilter(3))
                      .filter(ImageFilter.GaussianBlur(0.8)), float)
    values = gray[mask]
    lo, hi = np.percentile(values, [3, 98])
    contrast = np.clip((gray - lo) / max(hi - lo, 20), 0, 1)
    smooth=np.asarray(Image.fromarray((contrast*255).astype('uint8')).filter(ImageFilter.GaussianBlur(4.5)))/255
    planes=[]
    if not line_art:
        for tone,field in [('dark',smooth<.20),('panel',smooth>.66)]:
            polys=contours(mask & field,tolerance=1.4,minimum_area=180)
            planes.append({'tone':tone,'polygons':polys})
    index = np.minimum(levels - 1, (contrast * levels).astype(int))
    origin = ((300 - target[0]) / 2, (460 - target[1]) / 2) \
        if view in ('top', 'bottom') else ((600 - target[0]) / 2, (460 - target[1]) / 2 + 12)
    layers = []
    for level in range(levels):
        polys = contours(mask & (index == level), tolerance=0.7, minimum_area=5.0)
        if polys:
            layers.append({'shade': round(-0.72 + level * 0.24, 3),
                           'polygons': [(p + origin).round(2).tolist() for p in polys]})
    outline = [(p + origin).round(2).tolist()
               for p in contours(mask, minimum_area=12)]
    planes=[{'tone':p['tone'],'polygons':[(q+origin).round(2).tolist() for q in p['polygons']]} for p in planes]
    rgb = rgba[:, :, :3].astype(float)
    maximum, minimum = rgb.max(axis=2), rgb.min(axis=2)
    colour = mask & ((maximum - minimum) > 45) & (maximum > 75)
    colours = [(p + origin).round(2).tolist()
               for p in contours(colour, minimum_area=2.5)]
    gray = np.asarray(image.convert('L').filter(ImageFilter.MedianFilter(3)), float)
    blurred = np.asarray(image.convert('L').filter(ImageFilter.GaussianBlur(1.8)), float)
    inner = np.asarray(Image.fromarray((mask * 255).astype('uint8')).filter(ImageFilter.MinFilter(5))) > 0
    details = [(p + origin).round(2).tolist() for p in
               contours(inner & (gray < blurred - 6.5), tolerance=.6, minimum_area=3.5)]
    highlights = [(p + origin).round(2).tolist() for p in
                  contours(inner & (gray > blurred + 11), tolerance=.6, minimum_area=4.5)]
    return {'source_sha256': hashlib.sha256(original).hexdigest(),
            'source_size': list(Image.open(path).size), 'crop': crop,
            'flip': flip, 'rotate': rotate, 'line_art':line_art, 'erase':erase,
            'crop_body':crop_body, 'bounds': bounds,
            'size': list(target), 'origin': list(origin),
            'outline': outline, 'layers': layers, 'colour': colours,
            'planes':planes,'details': details, 'highlights': highlights,
            'authoring':{'remove_red':remove_red,'trim_shadows':trim_shadows,
                         'erase_orange':erase_orange,'software_labels':software_labels,
                         'mask_polygon':mask_polygon,'preserve_components':preserve_components,
                         'background_tolerance':background_tolerance}}
