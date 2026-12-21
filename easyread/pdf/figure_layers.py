"""Read native PDF labels and render a bounded crop with optional SVG text."""
from __future__ import annotations

import base64
import ctypes
import io
import math
import re
import unicodedata
from contextlib import closing, contextmanager
from html import escape

import pypdfium2 as pdf

from .figures import crop_page, figure_box
from .pdfwork import open_pdf
from .render_limits import MAX_PIXELS, MAX_SIDE


@contextmanager
def _crop(ws, block):
    box = figure_box(block.get("abox")) or figure_box(block.get("box"))
    src = block.get("src", "")
    if not box or not src.startswith("figures/crop-"):
        raise ValueError("Missing PDF crop")
    # Layout matching can locate the figure on the page after its text block.
    page_number = crop_page(src) or block.get("page")
    if not isinstance(page_number, int) or page_number < 1:
        raise ValueError("Missing PDF crop page")
    with open_pdf(ws.source_pdf) as doc, closing(doc[page_number - 1]) as page:
        w, h = page.get_size()
        yield page, tuple(a * b for a, b in zip(box, (w, h, w, h)))


def _pieces(page, tp, bounds):
    left, top, right, bottom = bounds
    ox, _, _, ymax = page.get_bbox()
    for obj in page.get_objects([pdf.raw.FPDF_PAGEOBJ_TEXT], textpage=tp):
        # Form XObjects (including nested subfigures) have their own coordinates.
        parent, matrix = obj.container, pdf.PdfMatrix()
        while hasattr(parent, "get_matrix"):
            matrix = matrix.multiply(parent.get_matrix())
            parent = parent.container
        x, low, end, high = matrix.on_rect(*obj.get_bounds())
        x, end, y, base = x - ox, end - ox, ymax - high, ymax - low
        if not (left - .5 <= x < end <= right + .5 and top - .5 <= y < base <= bottom + .5):
            continue
        transform = obj.get_matrix().multiply(matrix)
        angle = round(-math.degrees(math.atan2(transform.b, transform.a)))
        size = obj.get_font_size() * math.hypot(transform.a, transform.b)
        if not 0 < size < 1000 or angle % 90:
            continue
        text = obj.extract()
        if not text or '\ufffd' in text:
            continue
        yield dict(obj=obj, text=text, x=x-left, y=y-top, r=end-left, b=base-top, size=size,
                   angle=angle, baseline=transform.f)


def _rows(page, tp, bounds):
    row = []
    for piece in _pieces(page, tp, bounds):
        if row:
            prev = row[-1]
            gap = piece["x"] - prev["r"]
            if (piece["angle"] or prev["angle"] or abs(piece["baseline"] - prev["baseline"]) > .35
                    or gap > piece["size"] * .66 or piece["x"] < prev["x"] - 1):
                yield row
                row = []
            elif gap > .18 * piece["size"]:
                piece["text"] = " " + piece["text"]
        row.append(piece)
    if row:
        yield row


def _labels(page, bounds):
    if page.get_rotation():
        return
    with closing(page.get_textpage()) as tp:
        for row in _rows(page, tp, bounds):
            text = " ".join("".join(p["text"] for p in row).split())
            # Standalone tags in model diagrams are syntax. Echoing a pair of
            # reasoning tags can also swallow the labels between them during parsing.
            if re.fullmatch(r"</?[\w.:-]+>", text):
                continue
            if not re.search(r"[^\W\d_]{2}", text) or len(text) > 400:
                continue
            yield text, row


def texts(ws, block):
    with _crop(ws, block) as (page, bounds):
        return list(dict.fromkeys(s for s, _ in _labels(page, bounds)))


def _svg_label(row, value, w, h):
    first = row[0]
    obj = first["obj"]
    x, y = min(p["x"] for p in row), min(p["y"] for p in row)
    r, b = max(p["r"] for p in row), max(p["b"] for p in row)
    angle = first["angle"]
    length, height = (b-y, r-x) if angle % 180 else (r-x, b-y)
    color = [ctypes.c_uint() for _ in range(4)]
    if not pdf.raw.FPDFPageObj_GetFillColor(obj, *color) or not color[3].value:
        return None
    fill = "#" + "".join(f"{c.value:02x}" for c in color[:3])
    font = (obj.get_font().get_base_name() or "").lower()
    family = "serif" if "times" in font or ("serif" in font and "sans" not in font) else "sans-serif"
    weight = 700 if "bold" in font else 400
    # Fit the translation to the original rectangle. A tall box can take two lines.
    def units(line):
        return sum(1 if unicodedata.east_asian_width(c) in ("W", "F") else .54 for c in line)

    def fit(lines):
        return min(first["size"], height * 1.12 / len(lines), length * 1.12 / max(map(units, lines)))

    lines = [value]
    size = fit(lines)
    if size < first["size"] * .75:
        breaks = [m.start() for m in re.finditer(r"\s|(?<=[一-鿿ぁ-ヿ가-힣])", value)]
        if breaks:
            i = min(breaks, key=lambda n: abs(n - len(value)/2))
            pair = [value[:i].strip(), value[i:].strip()]
            if all(pair) and fit(pair) > size:
                lines, size = pair, fit(pair)
    if size < first["size"] * .5:
        return None
    svg = ""
    for i, line in enumerate(lines):
        width = min(length, units(line) * size)
        dy = (i - (len(lines)-1)/2) * size
        svg += (f'<text transform="translate({(x+r)/2:.3f} {(y+b)/2:.3f}) rotate({angle})" y="{dy:.3f}" '
                f'font-family="{family}" font-weight="{weight}" font-size="{size:.3f}" fill="{fill}" '
                f'textLength="{width:.3f}" lengthAdjust="spacingAndGlyphs">{escape(line)}</text>')
    return svg, [round(v, 6) for v in (x/w, y/h, r/w, b/h)]


def render(ws, block, width=0, translations=None):
    """Return image bytes and normalized hit regions. No native handles escape the PDF lock."""
    labels, hits = [], []
    with _crop(ws, block) as (page, bounds):
        l, t, r, b = bounds
        w, h = r-l, b-t
        if translations is not None:
            for key, row in _labels(page, bounds):
                value = translations.get(key)
                if not value or value == key:
                    continue
                label = _svg_label(row, value, w, h)
                if not label:
                    continue
                svg, rect = label
                for piece in row:
                    if not pdf.raw.FPDFPageObj_SetIsActive(piece["obj"], False):
                        raise ValueError("Cannot isolate PDF text")
                labels.append(svg)
                hits.append([key, rect])
            if not labels:
                raise ValueError("No matching PDF labels")
        scale = min(width / w if width else 3, (MAX_SIDE-1)/max(w,h),
                    math.sqrt((MAX_PIXELS-2*MAX_SIDE)/w/h))
        crop = (l, page.get_height()-b, page.get_width()-r, t)
        with closing(page.render(scale=scale, crop=crop, limit_image_cache=True)) as bitmap:
            with bitmap.to_pil() as raw:
                image = raw.convert("RGB")
    buf = io.BytesIO()
    with image:
        image.save(buf, "WEBP", quality=94, method=3)
    if not labels:
        return buf.getvalue(), hits
    data = base64.b64encode(buf.getvalue()).decode("ascii")
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{image.width}" height="{image.height}" '
           f'viewBox="0 0 {w} {h}" preserveAspectRatio="none" text-anchor="middle" dominant-baseline="central">'
           f'<image width="{w}" height="{h}" preserveAspectRatio="none" href="data:image/webp;base64,{data}"/>'
           + "".join(labels) + "</svg>")
    return svg.encode(), hits


def variant(ws, query):
    """Only render saved paper crops, never arbitrary page geometry from the URL."""
    width = int(query["w"][0])
    if width not in (1024, 2048, 3072, 4096):
        raise ValueError("Invalid image width")
    src = query["src"][0]
    for block in ws.load("paper").get("blocks", []):
        if block.get("type") != "figure":
            continue
        if src == block.get("src"):
            return render(ws, block, width)[0], "image/webp"
        translated = block.get("translated_image") or {}
        if (src == translated.get("src") and translated.get("source") == block.get("src")
                and translated.get("labels")):
            return render(ws, block, width, translated["labels"])[0], "image/svg+xml"
    raise ValueError("Missing figure")
