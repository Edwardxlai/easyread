"""按需放大已保存的 PDF 插图，裁剪范围和页码以实际截图为准。"""
from __future__ import annotations

import io
import math
from contextlib import closing

from .figures import crop_page, figure_box
from .pdfwork import open_pdf
from .render_limits import MAX_PIXELS, MAX_SIDE


def variant(ws, src: str, width: int) -> bytes:
    """Only the original saved crop has a corresponding high-resolution PDF region."""
    if width not in (1024, 2048, 3072, 4096) or not src.startswith("figures/crop-"):
        raise ValueError("Invalid figure request")
    block = next((b for b in ws.load("paper").get("blocks", [])
                  if b.get("type") == "figure" and b.get("src") == src), None)
    if block is None:
        raise ValueError("Missing figure")
    box = figure_box(block.get("abox")) or figure_box(block.get("box"))
    # A caption may belong to the previous page. Older crops have no encoded page.
    page_number = crop_page(src) or block.get("page")
    if not box or not isinstance(page_number, int) or page_number < 1:
        raise ValueError("Missing PDF crop")
    with open_pdf(ws.source_pdf) as doc, closing(doc[page_number - 1]) as page:
        pw, ph = page.get_size()
        left, top, right, bottom = (v * size for v, size in zip(box, (pw, ph, pw, ph)))
        w, h = right - left, bottom - top
        scale = min(width / w, (MAX_SIDE - 1) / max(w, h),
                    math.sqrt((MAX_PIXELS - 2 * MAX_SIDE) / w / h))
        crop = (left, ph - bottom, pw - right, top)
        with closing(page.render(scale=scale, crop=crop, limit_image_cache=True)) as bitmap:
            with bitmap.to_pil() as raw:
                image = raw.convert("RGB")
    buf = io.BytesIO()
    with image:
        image.save(buf, "WEBP", quality=94, method=3)
    return buf.getvalue()
