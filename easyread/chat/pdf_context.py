"""Read only pages explicitly referenced from the native PDF reader."""
from contextlib import closing
import re

from ..pdf.pdfwork import open_pdf


def page_context(ws, anchors):
    requested = []
    for anchor in anchors:
        match = re.fullmatch(r"pdf-([1-9][0-9]{0,6})", str(anchor))
        if match and int(match[1]) not in requested:
            requested.append(int(match[1]))
    if not requested:
        return []
    lines = []
    try:
        with open_pdf(ws.source_pdf) as doc:
            focus = [n for n in requested if n <= len(doc)][:12]
            # Prioritize selected pages, then adjacent ones. Bound both PDF
            # work and prompt length even for many overlapping selections.
            pages = dict.fromkeys(focus + [p for n in focus for p in (n - 1, n + 1) if 1 <= p <= len(doc)])
            pages = list(pages)[:12]
            limit = min(6000, 18000 // max(1, len(pages)))
            for n in pages:
                with closing(doc[n - 1]) as page, closing(page.get_textpage()) as text:
                    value = text.get_text_bounded().strip()
                label = "引用页" if n in focus else "相邻页"  # i18n-ok
                excerpt = value[:limit] + ("…" if len(value) > limit else "")
                lines.append(f"[pdf-{n}] {label} {n}\n" + (excerpt or "本页没有可提取的文字。"))  # i18n-ok
    except Exception:
        # A missing linked original must not discard a selected quote or crop.
        lines.append("PDF 原页文字读取失败，请仅依据已有的引用或附图回答。")  # i18n-ok
    return lines
