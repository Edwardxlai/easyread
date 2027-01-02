from __future__ import annotations

import re
from collections import Counter
from statistics import median

from PIL import Image, ImageChops, ImageFilter, ImageStat

from .figure_layers import UnfitLabel, svg_line, svg_page, units, webp

_PAPER_TOLERANCE = 28
_LINE_SPACING = 1.15


def _shape(lines):
    first, last = lines[0], lines[-1]
    cjk = r"[\u2e80-\uffef]"
    above = .85 if re.search(cjk, first) else .73 if re.search(r"[^acegm-su-z\s.,;:_-]", first) else .53
    below = .21 if re.search(r"[gjpqy()\[\]{},;/|]", last) else .07 if re.search(cjk, last) else 0
    return above, below, above + below + 1.2 * (len(lines) - 1)


def _background(crop):
    colors = crop.getcolors(crop.width * crop.height)
    bins = Counter()
    for n, color in colors:
        bins[tuple(c >> 3 for c in color)] += n

    def similar(b):
        return [c for c in bins if max(abs(p - q) for p, q in zip(b, c)) <= 2]

    paper = max((b for b, _ in bins.most_common(8)), key=lambda b: sum(bins[c] for c in similar(b)))
    top = max(similar(paper), key=bins.get)
    return max((n, c) for n, c in colors if tuple(v >> 3 for v in c) == top)[1]


def _components(mask, w):
    start = mask.find(1)
    while start >= 0:
        mask[start] = 0
        stack, pixels = [start], []
        while stack:
            i = stack.pop()
            pixels.append(i)
            x = i % w
            for step in (-w, 0, w):
                for dx in (-1, 0, 1):
                    n = i + step + dx
                    if 0 <= x + dx < w and 0 <= n < len(mask) and mask[n]:
                        mask[n] = 0
                        stack.append(n)
        xs = [i % w for i in pixels]
        yield pixels, min(xs), min(pixels) // w, max(xs) + 1, max(pixels) // w + 1
        start = mask.find(1, start)


def _mask(components, w, h):
    flags = bytearray(w * h)
    for c in components:
        for i in c[0]:
            flags[i] = 255
    return Image.frombytes("L", (w, h), bytes(flags))


def _straight(mask, length, inside=None):
    out = Image.new("L", mask.size)
    run = re.compile(b"\xff{%d,}" % max(2, round(length)))
    for turn in (False, True):
        side = mask.transpose(Image.Transpose.TRANSPOSE) if turn else mask
        side = side.crop((0, 0, side.width + 1, side.height))
        found = bytearray(side.width * side.height)
        x0, y0, x1, y1 = (inside[1], inside[0], inside[3], inside[2]) if inside and turn else inside or (0, 0, 0, 0)
        for m in run.finditer(side.tobytes()):
            y, x = divmod(m.start(), side.width)
            if not (y0 <= y < y1 and x0 <= x and x + len(m.group()) <= x1):
                found[m.start():m.end()] = m.group()
        side = Image.frombytes("L", side.size, bytes(found)).crop((0, 0, side.width - 1, side.height))
        out = ImageChops.lighter(out, side.transpose(Image.Transpose.TRANSPOSE) if turn else side)
    return out


def _lift(image, clean, box, source):
    W, H = image.size
    x0, y0, x1, y1 = (v / 1000 * n for v, n in zip(box, (W, H, W, H)))
    em = (y1 - y0) / _shape(source)[2]
    side = 2.5 * em
    left, top = max(0, int(x0 - side)), max(0, int(y0 - em))
    window = image.crop((left, top, min(W, int(x1 + side) + 1), min(H, int(y1 + em) + 1)))
    w, h = window.size
    x0, x1, y0, y1 = x0 - left, x1 - left, y0 - top, y1 - top
    bg = _background(window.crop((int(x0), int(y0), max(int(x0) + 1, int(x1)), max(int(y0) + 1, int(y1)))))
    r, g, b = ImageChops.difference(window, Image.new("RGB", window.size, bg)).split()
    ink = ImageChops.lighter(ImageChops.lighter(r, g), b)
    found = sorted(v for v in ink.crop((int(x0), int(y0), int(x1), int(y1))).tobytes() if v >= _PAPER_TOLERANCE)
    if not found:
        raise UnfitLabel(source[0])
    cutoff = max(_PAPER_TOLERANCE, found[len(found) * 3 // 4] // 2)
    strong = ink.point([0] * cutoff + [255] * (256 - cutoff))

    lines = _straight(strong, 1.5 * em)
    letters = ImageChops.subtract(strong, lines)

    def cut(c):
        return (c[1] == 0 < left or c[2] == 0 < top or (c[3] == w and left + w < W) or (c[4] == h and top + h < H)
                or c[4] - c[2] > 1.4 * em or c[3] - c[1] > x1 - x0 + .5 * em)

    def in_rows(c, t, u):
        slack = .25 * em if c[3] - c[1] <= .3 * em else 0
        return t - slack <= (c[2] + c[4]) / 2 <= u + .6 * slack

    glyphs = [c for c in _components(bytearray(letters.point(lambda v: v > 0).tobytes()), w) if not cut(c)]
    if len("".join(source)) > 1:
        glyphs = [c for c in glyphs if c[3] - c[1] < .6 * (x1 - x0)
                  or not any(c[1] < o[1] and c[2] < o[2] and c[3] > o[3] and c[4] > o[4] for o in glyphs)]
    text = [c for c in glyphs if x0 <= (c[1] + c[3]) / 2 <= x1 and in_rows(c, y0, y1)]

    edge = lines.filter(ImageFilter.MaxFilter(5)).tobytes()
    hangs = [c for c in glyphs if any(edge[i] for i in c[0])]
    tallest = max((c[4] - c[2] for c in text if c not in hangs), default=0)
    if tall := [c for c in text if c not in hangs and c[4] - c[2] >= .5 * tallest]:
        t, u = min(c[2] for c in tall) - .1 * tallest, max(c[4] for c in tall) + .1 * tallest
        drawing = [c for c in glyphs if (c in hangs or c[3] - c[1] > .3 * em) and not t <= (c[2] + c[4]) / 2 <= u
                   or c in hangs and c[2] < t and c[4] > u and c[3] - c[1] <= .4 * tallest]
        glyphs, text = ([c for c in group if c not in drawing] for group in (glyphs, text))
        letters.paste(0, mask=_mask(drawing, w, h))
    if not text:
        raise UnfitLabel(source[0])

    rest = [c for c in glyphs if c not in text]

    def belongs(c):
        if not in_rows(c, t, u):
            return False
        if a <= (c[1] + c[3]) / 2 <= d:
            return True
        gap = .3 * em if min(c[3], x1) - max(c[1], x0) > .2 * (c[3] - c[1]) else .19 * em
        return c[4] - c[2] >= .25 * em and c[3] - c[1] <= 2 * em and c[1] - d <= gap and a - c[3] <= gap

    hit = text[0]
    while hit:
        letter = [c for c in text if c[4] - c[2] >= .25 * em] or text
        a, d = min(c[1] for c in text), max(c[3] for c in text)
        t, u = min(c[2] for c in letter), max(c[4] for c in letter)
        if hit := next(filter(belongs, rest), None):
            rest.remove(hit)
            text.append(hit)
    if len(source) > 1 and u - t < max(.6 * (y1 - y0), (len(source) - .4) * max(c[4] - c[2] for c in text)):
        raise UnfitLabel(source[0])
    if u - t > 1.5 * (y1 - y0):
        raise UnfitLabel(source[0])

    erase = _mask(text, w, h)
    slack = max(2, .1 * (u - t) / len(source))
    erase = ImageChops.lighter(erase, ImageChops.subtract(lines, _straight(strong, 1.5 * em, (a - slack, t - slack, d + slack, u + slack))))
    a, t, d, u = erase.getbbox()
    kept = ImageChops.subtract(strong, erase)
    above, below, total = _shape(source)
    em = (u - t) / total
    stray = ImageChops.subtract(letters, erase)
    if stray.crop((min(a, int(x0)), t, max(d, int(x1)), u)).histogram()[255] > .04 * em * em:
        raise UnfitLabel(source[0])
    strongest = ImageChops.multiply(ink, erase)
    peak = strongest.getextrema()[1]
    fill = ImageStat.Stat(window, strongest.point(lambda v: 255 if v >= .8 * peak else 0)).median
    halo = erase.filter(ImageFilter.MaxFilter(2 * max(1, round(.08 * em)) + 1))
    clean.paste(bg, (left, top), ImageChops.subtract(halo, kept))

    middle = ((t + above * em) + (u - below * em)) / 2 - .37 * em
    reach = max(.4 * em, (u - t) / 2 - .3 * em)
    rows = max(0, int(middle - reach)), min(h, int(middle + reach) + 1)
    before, after = kept.crop((0, rows[0], a, rows[1])).getbbox(), kept.crop((d, rows[0], w, rows[1])).getbbox()
    free = (a - (before[2] if before else 0)) / 2, (after[0] if after else w - d) / 2
    return dict(box=(left + a, top + t, left + d, top + u), em=em, fill="#" + "".join(f"{round(c):02x}" for c in fill),
                free=free, middle=top + middle, kept=kept, origin=(left, top))


def _overlap(p, q):
    size = [min(p[i + 2], q[i + 2]) - max(p[i], q[i]) for i in (0, 1)]
    return min(size) > 0 and size[0] * size[1] > .3 * min((b[2] - b[0]) * (b[3] - b[1]) for b in (p, q))


def _hits_ink(spot, label, size):
    x0, _, x1, _ = spot["box"]
    left, top = spot["origin"]
    wide = max(map(units, label["target"])) * size
    tall = ((len(label["target"]) - 1) * _LINE_SPACING + .8) * size
    x = x0 if label["left"] else (x0 + x1 - wide) / 2
    y = spot["middle"] - tall / 2
    under = spot["kept"].crop(tuple(round(v) for v in (x - left, y - top, x + wide - left, y + tall - top)))
    return under.histogram()[255] > .01 * wide * tall


def render(source, labels):
    """labels: [{box in thousandths, source lines, target lines, left, bold}]. Return SVG bytes and hit regions."""
    with Image.open(source) as opened:
        image = opened.convert("RGB")
    clean, placed = image.copy(), []
    for label in labels:
        spot = _lift(image, clean, label["box"], label["source"])
        x0, y0, x1, y1 = spot["box"]
        if any(_overlap(spot["box"], other["box"]) for other in placed):
            raise UnfitLabel(label["source"][0])
        lines, em = label["target"], spot["em"]
        before, after = spot["free"]
        room = x1 - x0 + (after if label["left"] else 2 * min(before, after))
        size = min(em, room / max(map(units, lines)), 1.1 * max((y1 - y0) / _LINE_SPACING, em) / len(lines))
        while size >= .4 * em and _hits_ink(spot, label, size):
            size *= .92
        if size < .4 * em:
            raise UnfitLabel(label["source"][0])
        placed.append({**spot, **label, "box": spot["box"], "size": size})

    group = []
    for spot in [*sorted(placed, key=lambda s: s["em"]), None]:
        if spot and (not group or spot["em"] <= 1.2 * group[0]["em"]):
            group.append(spot)
            continue
        floor = .8 * median(s["em"] for s in group)
        shared = min((s["size"] for s in group if s["size"] >= floor), default=0)
        for s in group:
            if shared:
                s["size"] = min(s["size"], shared)
        group = [spot]

    W, H = image.size
    texts, regions = [], []
    for s in placed:
        x0, y0, x1, y1 = s["box"]
        for i, line in enumerate(s["target"]):
            width = units(line) * s["size"]
            x = x0 + width / 2 if s["left"] else (x0 + x1) / 2
            dy = (i - (len(s["target"]) - 1) / 2) * _LINE_SPACING * s["size"]
            texts.append(svg_line(line, s["size"], width, x, s["middle"], dy, weight=700 if s["bold"] else 400, fill=s["fill"]))
        regions.append([" ".join(s["source"]), [round(v, 6) for v in (x0 / W, y0 / H, x1 / W, y1 / H)]])
    return svg_page(webp(clean), clean.size, W, H, texts), regions
