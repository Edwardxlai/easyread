"""Compare PDF extraction, selection and chat attachments with the pre-print strings."""
from __future__ import annotations

import json
from hashlib import sha256
import os
import re
from pathlib import Path
import shutil
import sys
import tempfile
import unicodedata


def normalized(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def typeset(source: Path, rows):
    """Second independent exporter for --typst. Only this test needs typst."""
    import typst
    from easyread.app.languages import LANGUAGES, direction

    fonts = {"ar": "Times New Roman", "ur": "Urdu Typesetting", "fa": "Tahoma", "bn": "Nirmala UI",
             "hi": "Nirmala UI", "dv": "MV Boli", "th": "Leelawadee UI", "pa-Arab": "Urdu Typesetting"}
    pages = []
    for code, text in rows:
        if code not in LANGUAGES:
            raise ValueError("Unknown test language")
        font = fonts.get(code, "Arial")
        language = code.split("-", 1)[0]
        layout = (f'#set text(font: ("{font}","Segoe UI","Times New Roman","Nirmala UI"),'
                  f'size:16pt,lang:"{language}",dir:{direction(code)})\n')
        # Text literals only. Do not interpolate a passage as Typst markup.
        parts = [json.dumps(line, ensure_ascii=False) for line in text.splitlines()]
        if len(parts) == 2:
            pages.append(layout + "#grid(columns:(1fr,1fr),column-gutter:30pt," + ",".join(parts) + ")")
        else:
            pages.append(layout + "#" + parts[0])
    document = ("#set page(width:640pt,height:310pt,margin:42pt)\n#set par(justify:false,leading:0.8em)\n"
                + "\n#pagebreak()\n".join(pages))
    typst.compile(document.encode("utf-8"), output=str(source), root=str(source.parent))


def positioned(source: Path, rows):
    """Untagged, individually positioned glyphs. Windows fonts are test inputs only."""
    from fpdf import FPDF
    from fontTools.ttLib import TTFont
    from easyread.app.languages import LANGUAGES, RTL

    fonts = {"ar": "times", "fa": "tahoma", "ur": "tahoma", "bn": "Nirmala", "hi": "Nirmala",
             "dv": "mvboli", "th": "leelawui", "pa-Arab": "tahoma"}
    font_dir = Path(os.environ.get("GLOBAL_FONT_DIR", Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"))
    doc = FPDF(unit="pt", format=(360, 660), orientation="L")
    doc.set_margins(40, 38, 40)
    doc.set_auto_page_break(False)
    coverage = {}
    for code, text in rows:
        if code not in LANGUAGES:
            raise ValueError("Unknown test language")
        name = fonts.get(code, "arial")
        if name not in coverage:
            path = next(font_dir.glob(name + ".tt[fc]"), None)
            if path is None:
                raise FileNotFoundError("Missing font for test PDF: " + name)
            with TTFont(path, fontNumber=0) as font:
                coverage[name] = set(font.getBestCmap())
            doc.add_font("sample" + name, fname=str(path))
        if any(ord(c) not in coverage[name] for c in text):
            raise ValueError("Test font lacks a required glyph for " + code)
        doc.add_page()
        doc.set_font("sample" + name, size=16)
        doc.set_text_shaping(True, language=code.split("-")[0])
        doc.multi_cell(w=580, h=27, text=text, align="R" if code in RTL else "L")
    doc.output(str(source))


def export_fixture(source, scratch, results):
    """Build an offline copy of the same PDF for whole-document search."""
    from easyread.export.build import build
    from easyread.library.store import Workspace, empty_reader, empty_discussion, write_json_atomic
    from easyread.pdf.pdfwork import render_pages

    path = scratch / "source.pdf"
    shutil.copyfile(source, path)
    pages = render_pages(path, scratch / "pages", scale=1.8, quality=90)
    meta = dict(title_en="EasyRead · PDF", title_zh="", source_sha256=sha256(path.read_bytes()).hexdigest(),
                pages=pages, page_count=len(pages), pdf="source.pdf")
    paper = dict(schema=2, meta=meta, blocks=[], translation=dict(done_pages=[]))
    for key, data in dict(paper=paper, reader=empty_reader(), discussion=empty_discussion(), layout={}).items():
        write_json_atomic(scratch / (key + ".json"), data)
    book = build(Workspace(scratch), source.with_suffix(".html"), lang="zh")
    html = book.read_text(encoding="utf-8")
    payload = json.loads(html.split('<script id="pr-data" type="application/json">')[1].split("</script>", 1)[0])
    assert len(payload["pdf_chars"]) == len(payload["images"]) == len(results)
    for row in results:
        glyphs = payload["pdf_chars"][str(row["page"])]
        assert "".join(g[0] for g in glyphs) == row["selected"], row["page"]


def check(out: Path, rows, scratch: Path, browser_fixture: Path | None = None, *,
          tagged=False, placed=False, challenge=False, offline=False):
    from easyread.app.languages import LANGUAGES
    from easyread.chat import documents
    from easyread.pdf import pdfwork, selectable_text

    if not (tagged or placed):
        assert [row[0] for row in rows[:len(LANGUAGES)]] == list(LANGUAGES)
    source = out / "global-text.pdf"
    if tagged:
        typeset(source, rows)
    elif placed:
        positioned(source, rows)
    count = pdfwork.extract_text(source, scratch / "extract")
    if len(rows) != count:
        raise RuntimeError(f"Expected {len(rows)} pages, received {count}")
    attached, partial = documents._pdf_text(source.read_bytes())
    chunks = re.split(r"(?m)^\[(\d+)\] ", attached)
    by_page = {int(n): text.rstrip("\r\n") for n, text in zip(chunks[1::2], chunks[2::2])}
    assert not partial and list(by_page) == list(range(1, count + 1)), "Attachment truncated or missing pages"
    results = []
    for page, (code, expected) in enumerate(rows, 1):
        text = (scratch / f"extract/page-{page:03d}.txt").read_text("utf-8")
        cache = selectable_text.page_file(scratch, source, page)
        glyphs = json.loads(cache.read_text("utf-8"))
        if browser_fixture:
            (browser_fixture / f"{page}.json").write_bytes(cache.read_bytes())
        assert all(0 <= value <= 1 for row in glyphs for value in row[1:]), (page, code)
        selected = "".join(g[0] for g in glyphs)
        # Physical wrapping can split words or replace their separating spaces.
        # Count such cases separately, never discard punctuation or joiners.
        def match(actual):
            if " ".join(normalized(actual).split()) == " ".join(normalized(expected).split()):
                return "match"
            if "".join(normalized(actual).split()) == "".join(normalized(expected).split()):
                return "spacing"
            return "different"
        results.append(dict(page=page, language=code, expected=expected, text=text, selected=selected,
                            attached=by_page[page], extracted=match(text), selectable=match(selected),
                            attachment=match(by_page[page])))
    if challenge:
        # Negative control: fpdf2 2.9.0 paints the closing quote and one
        # parenthesis on the wrong side of this Arabic quotation. Preserve
        # all three raw outputs and count this as a mismatch in the report.
        row = results[44]
        painted = "For a definition, see «( »اللُّغَةُ العَرَبِيَّةُ2026)."
        if all(row[key] == painted for key in ("text", "selected", "attached")):
            row["source_mismatch"] = True
            print("REVIEW: extra page 45 has misplaced punctuation in the printed PDF.")
    (out / "global-text.json").write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    failed, spacing = [], []
    for result in results:
        if result.get("source_mismatch"):
            continue
        labels = {result["extracted"], result["selectable"], result["attachment"]}
        if "different" in labels:
            failed.append(result)
        elif "spacing" in labels:
            spacing.append((result["page"], result["language"]))
    if failed:
        raise AssertionError(f"{len(failed)} pages differed. First failure: {failed[0]}")
    matched = count - sum(bool(r.get("source_mismatch")) for r in results)
    if offline:
        export_fixture(source, scratch, results)
    print(f"{matched}/{count} pages, {len({r[0] for r in rows})} languages/variants, import/selection/attachment. Spacing differences: {spacing}")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    with tempfile.TemporaryDirectory(prefix="easyread-global-pdf-check-") as temp:
        os.environ.update(EASYREAD_HOME=temp, EASYREAD_LIBRARY=str(Path(temp) / "library"))
        check(Path(sys.argv[1]), json.loads(sys.stdin.buffer.read()), Path(temp),
              Path(sys.argv[2]) if len(sys.argv) > 2 else None,
              tagged="--typst" in sys.argv, placed="--fpdf" in sys.argv or "--challenge" in sys.argv,
              challenge="--challenge" in sys.argv, offline="--offline" in sys.argv)
