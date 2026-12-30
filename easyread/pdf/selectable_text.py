"""Versioned per-page selectable text, independent of legacy layout caches."""
from contextlib import closing
from hashlib import sha256
import logging
from pathlib import Path
import re
import threading

from .pdfwork import open_pdf, read_page_text
from .marked_text import tagged_pages
from ..library.store import write_json_atomic

_LOCK = threading.Lock()
MAX_PAGE_CHARS = 100_000


def search_pages(root: Path, numbers: str) -> dict[int, str]:
    """Return already extracted text only. No query, model, PDF rendering or cache writes."""
    if not re.fullmatch(r"[1-9][0-9]{0,5}(?:,[1-9][0-9]{0,5}){0,31}", numbers):
        raise ValueError("Invalid page numbers")
    result = {}
    base = root.resolve()
    for n in dict.fromkeys(map(int, numbers.split(","))):
        try:
            path = (base / "extract" / f"page-{n:03d}.txt").resolve()
            if not path.is_relative_to(base) or not path.is_file():
                continue
            with path.open(encoding="utf-8") as stream:
                result[n] = stream.read(MAX_PAGE_CHARS)
        except (OSError, UnicodeError, RuntimeError):
            # An import may still be preparing this page. A later search can retry.
            continue
    return result


def offline_pages(ws, numbers: list[int], source_digest: str) -> dict[int, list]:
    """Add selection to raw page images in offline readers, never a linked replacement PDF.

    Keep the export usable even without the source. Restrict the layer to
    the actual pending pages shipped in the export and omit file paths.
    """
    pages = {}
    if not numbers or not source_digest:
        return pages
    try:
        source = ws.source_pdf
        digest = sha256()
        with source.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != source_digest:
            return pages
        with open_pdf(source) as doc, tagged_pages(doc, source) as tagged:
            for n in sorted(set(numbers)):
                if not 1 <= n <= len(doc):
                    continue
                with closing(doc[n - 1]) as page, closing(page.get_textpage()) as text:
                    if text.count_chars() > MAX_PAGE_CHARS:
                        continue
                    _, rows = read_page_text(page, text, selectable=True, tagged=tagged, page_index=n-1)
                    pages[n] = rows
    except Exception:  # Optional layer. Keep original page images on a PDF read failure.
        logging.getLogger(__name__).warning("Unable to export the optional PDF selection layer", exc_info=True)
    return pages


def page_file(root: Path, source: Path, number: int) -> Path:
    stat = source.stat()
    cache = root / "extract" / f"select-v2-{number:03d}.json"
    stamp = root / "extract" / f"select-v2-{number:03d}.stamp"
    identity = f"bidi5:{source.resolve()}:{stat.st_size}:{stat.st_mtime_ns}"
    with _LOCK:
        if cache.exists() and stamp.exists() and stamp.read_text(encoding="utf-8") == identity:
            return cache
        with open_pdf(source) as doc, tagged_pages(doc, source) as tagged:
            if not 1 <= number <= len(doc):
                raise ValueError("Invalid PDF page")
            with closing(doc[number - 1]) as page, closing(page.get_textpage()) as text:
                _, rows = read_page_text(page, text, selectable=True, tagged=tagged, page_index=number-1)
        cache.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(cache, rows)
        stamp.write_text(identity, encoding="utf-8")
        return cache
