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


def _background_alpha(image):
    rgba = np.asarray(image.convert('RGBA')).copy()
    if rgba[:, :, 3].min() < 200:
        return rgba
    # Official product galleries commonly use an opaque white background.
    clean = Image.fromarray(rgba)
    for point in ((0, 0), (image.width - 1, 0), (0, image.height - 1),
                  (image.width - 1, image.height - 1)):
        pixel = clean.getpixel(point)
        if pixel[3] and (min(pixel[:3]) > 235 or max(pixel[:3]) < 25):
            ImageDraw.floodfill(clean, point, (0, 0, 0, 0), thresh=16)
    return np.asarray(clean).copy()


def surface(path: Path, view: str, *, crop=None, flip=False, rotate=0,
            levels=0, cable=True):
    """Return vector surface layers and the normalized image-to-view mapping.

    Crops are explicit source pixels; no perspective warping or made-up side
    elevations. Aspect ratio is preserved. Top/side references can therefore
    retain a photographed three-quarter projection where that is the source.
    """
    original = path.read_bytes()
    image = Image.open(path).convert('RGBA')
    if crop:
        image = image.crop(crop)
    if rotate:
        image = image.rotate(rotate, expand=True)
    if flip:
        image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    rgba = _background_alpha(image)
    alpha = Image.fromarray(rgba[:, :, 3]).filter(ImageFilter.GaussianBlur(.65))
    mask = np.asarray(alpha) > 100
    if cable and view == 'top' and mask.any():
        widths = mask.sum(axis=1)
        broad = np.flatnonzero(widths > widths.max() * 0.3)
        if len(broad):
            mask[:max(0, int(broad[0]) - 4)] = False
    outer = contours(mask, tolerance=1.2, minimum_area=50)
    if outer:
        # Remove detached software callouts, arrows and neighbouring products.
        # A crop remains explicit when a reference contains multiple views.
        outline = max(outer, key=lambda p: abs(_area(p)))
        area_mask = Image.new('L', image.size, 0)
        ImageDraw.Draw(area_mask).polygon([tuple(p) for p in outline], fill=255)
        mask &= np.asarray(area_mask) > 0
    ys, xs = np.where(mask)
    if not len(xs):
        raise ValueError(f'{path}: reference has no opaque body')
    bounds = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]
    rgba[~mask, 3] = 0
    rgba[:, :, 3] = np.asarray(Image.fromarray((mask*255).astype('uint8'))
                              .filter(ImageFilter.GaussianBlur(.75)))
    image = Image.fromarray(rgba).crop(bounds)
    max_width, max_height = (266, 410) if view in ('top', 'bottom') else (552, 300)
    scale = min(max_width / image.width, max_height / image.height)
    target = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
    image = image.resize(target, Image.Resampling.LANCZOS)
    rgba = np.asarray(image)
    mask = rgba[:, :, 3] > 100
    # A small median filter removes JPEG speckle, retaining seams and grip texture.
    gray = np.asarray(image.convert('L').filter(ImageFilter.MedianFilter(3))
                      .filter(ImageFilter.GaussianBlur(0.8)), float)
    values = gray[mask]
    lo, hi = np.percentile(values, [3, 98])
    contrast = np.clip((gray - lo) / max(hi - lo, 20), 0, 1)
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
            'flip': flip, 'rotate': rotate, 'bounds': bounds,
            'size': list(target), 'origin': list(origin),
            'outline': outline, 'layers': layers, 'colour': colours,
            'details': details, 'highlights': highlights}
