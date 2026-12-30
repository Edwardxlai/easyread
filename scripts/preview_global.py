"""Disposable bilingual papers used by tests/browser/global-reading.cjs. No model or network."""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import logging
import os
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TITLE = ("Finding your place on the page", "كيف تعود إلى موضعك في الصفحة؟")
SAMPLES = [
    (1, "heading", "Two ways to read", "طريقتان لقراءة النص"),
    (1, "para", "Does reading change on a screen? ‖ We compare two ways of displaying the same passage.",
     "هل تتغيّر القِراءة على الشاشة؟ ‖ نقارن بين طريقتين لعرض المقطع نفسه."),
    (1, "para", "In this example, 24 people read a short text and then return to its first paragraph. ‖ Half of them see both languages together.",
     "في هذا المثال، يقرأ 24 شخصًا نصًا قصيرًا ثم يعودون إلى الفقرة الأولى. ‖ يرى نصفهم اللغتين معًا."),
    (1, "para", "PDF pages keep the original layout. ‖ Reflow allows the reader to choose a larger text size without losing a bookmark.",
     "PDF هو تنسيق يحافظ على تخطيط الصفحات الأصلية. ‖ يتيح انسياب النص للقارئ تكبير الخط دون أن يفقد موضع الإشارة المرجعية."),
    (1, "para", "Try selecting a phrase in the first sentence. ‖ Highlight it, then switch the order of the two languages.",
     "جرّب تحديد عبارة من الجملة الأولى. ‖ ميّزها ثم بدّل ترتيب اللغتين."),
    (2, "heading", "Time and position", "الوقت والموضع"),
    (2, "para", "A clock starts when a reader opens the second page. ‖ It stops when the reader finds the same sentence again.",
     "يبدأ المؤقّت عندما يفتح القارئ الصفحة الثانية. ‖ ويتوقّف عندما يعثر القارئ على الجملة نفسها مجددًا."),
    (2, "para", "Write the two times as $t_1$ and $t_2$. ‖ The elapsed time is their difference.",
     "لنرمز إلى الوقتين بالرمزين $t_1$ و$t_2$. ‖ الوقت المنقضي هو الفرق بينهما."),
    (2, "para", "For example, if the clock starts at 09:15:00 and stops at 09:15:08, the elapsed time is 8 seconds.",
     "مثلًا، إذا بدأ المؤقّت عند 09:15:00 وتوقّف عند 09:15:08، فالوقت المنقضي 8 ثوانٍ."),
    (2, "para", "This is a fictional example for checking the reader. ‖ The numbers are illustrative, and do not describe a real study.",
     "هذا مثال افتراضي لاختبار القارئ. ‖ الأرقام للتوضيح ولا تصف دراسة حقيقية."),
]
PAIRS = {"en-ar": ("en", "ar"), "ar-en": ("ar", "en")}


def source_html(pair):
    source = PAIRS[pair][0]
    ar = source == "ar"
    doc = f'<!DOCTYPE html><html lang="{source}" dir="{"rtl" if ar else "ltr"}"><meta charset="utf-8">'
    doc += f"<title>{html.escape(TITLE[ar])}</title>"
    doc += """<style>@page{size:A4;margin:24mm}
    body{font:21px/1.8 Arial;color:#242f36}h1,h2{font-size:1.35em;line-height:1.35}
    h1{font-size:1.9em}section+section{break-before:page}small{color:#57696f}</style>"""
    for page in [1, 2]:
        doc += f'<section><small>EasyRead · {page} / 2</small>'
        if page == 1:
            doc += "<h1>" + TITLE[ar] + "</h1>"
        for n, kind, en, translation in SAMPLES:
            if n == page:
                body = (translation if ar else en).replace(" ‖ ", " ").replace("$", "")
                tag = "h2" if kind == "heading" else "p"
                doc += f"<{tag}>{html.escape(body)}</{tag}>"
        doc += "</section>"
    return doc + "</html>"


def sample_paper(folder, pair):
    from easyread.library.store import Workspace, empty_reader, empty_discussion, write_json_atomic
    from easyread.pdf import pdfwork, selectable_text
    from easyread.translate import sentences

    source, target = PAIRS[pair]
    ar = source == "ar"
    blocks = []
    for i, (page, kind, en, translation) in enumerate(SAMPLES):
        b = dict(id=f"p{i}", type=kind, page=page, en=translation if ar else en, zh=en if ar else translation)
        if kind == "heading":
            b.update(level=1, num=str(page))
        blocks.append(b)
        if i == 7:
            blocks.append(dict(id="eq1", type="math", page=2, tex=r"\Delta t = t_2 - t_1", tag="1"))
    actions = [("Choose a phrase.", "اختر عبارة."), ("Return to your bookmark.", "عُد إلى إشارتك المرجعية.")]
    blocks.insert(-1, dict(id="steps", type="list", ordered=True, page=2,
                           items=[dict(en=action[ar], zh=action[not ar]) for action in actions]))
    blocks.insert(-1, dict(id="times", type="table", num="1", page=2, head=[["A", "B", "Δt"]],
                           rows=[["09:15:00", "09:15:08", "8 s"]], caption_pos="above",
                           caption_en=("جدول 1. مثال للتوقيت" if ar else "Table 1. Example times"),
                           caption_zh=("Table 1. Example times" if ar else "جدول 1. مثال للتوقيت")))
    sentences.attach(blocks)
    assert all(b.get("sents") for b in blocks if b["id"] in ("p1", "p2", "p6"))
    ws = Workspace(folder)
    pages = pdfwork.prepare(folder)
    assert len(pages) == 2, pages
    paper = dict(schema=2, meta=dict(title_en=TITLE[ar], title_zh=TITLE[not ar], source_lang=source,
                 target=target, page_count=2, pages=pages, pdf="source.pdf", venue="EasyRead", date="2026",
                 source_sha256=hashlib.sha256((folder / "source.pdf").read_bytes()).hexdigest()),
                 blocks=blocks, translation=dict(done_pages=[1, 2], gaps_checked=True))
    for name, data in {"paper": paper, "reader": empty_reader(), "discussion": empty_discussion()}.items():
        write_json_atomic(folder / f"{name}.json", data)
    layout = pdfwork.locate(folder)
    # Compare every sample, including line breaks, diacritics, Latin variables,
    # time stamps and the last paragraph, in both independent PDF text streams.
    for n in (1, 2):
        text = (folder / f"extract/page-{n:03d}.txt").read_text(encoding="utf8")
        selected = selectable_text.page_file(folder, folder / "source.pdf", n)
        layer = "".join(g[0] for g in json.loads(selected.read_text(encoding="utf-8")))
        for pn, _, en, translated in SAMPLES:
            if pn == n:
                expected = (translated if ar else en).replace(" ‖ ", " ").replace("$", "")
                for stream in (text, layer):
                    assert expected in " ".join(stream.split()), (n, expected, stream)
    assert all(layout.get(key, {}).get("page") == pn for key, pn in [("p1", 1), ("p2", 1), ("p6", 2)]), layout
    return ws


def _article(folder: Path, content: str, rows: list, lang: str):
    from bs4 import BeautifulSoup
    from easyread.library.store import Workspace, empty_discussion, empty_reader, write_json_atomic
    from easyread.weblog.snapshot import freeze

    folder.mkdir(parents=True)
    markup, meta, blocks = freeze(BeautifulSoup(content, "html.parser"), "https://example.invalid/" + folder.name)
    assert meta["source_lang"] == lang
    meta.update(target="zh", title_zh=rows[0][1], venue="EasyRead",
                source_sha256=hashlib.sha256(markup.encode("utf-8")).hexdigest())
    translations = dict(rows)
    for b in blocks:
        if "web_runs" not in b:
            continue
        for run in b["web_runs"]:
            run["zh"] = translations[run["en"]]
        b["zh"] = "".join(run["zh"] for run in b["web_runs"])
    (folder / "source.html").write_text(markup, encoding="utf-8")
    pages = sorted({b["page"] for b in blocks})
    paper = dict(schema=2, meta=meta, blocks=blocks, translation=dict(done_pages=pages, gaps_checked=True))
    for name, data in {"paper": paper, "reader": empty_reader(), "discussion": empty_discussion()}.items():
        write_json_atomic(folder / f"{name}.json", data)
    return Workspace(folder)


def web_sample(folder: Path):
    """Exercise the real snapshotter, inline runs, Arabic → Chinese and code."""
    rows = [
        ("التنقّل بين اللغات", "在不同语言之间切换"),
        ("عندما تتغيّر ", "当"),
        ("لغةُ القِراءة", "阅读语言"),
        (" يبقى موضع الملاحظة محفوظًا.", "改变时，批注仍然保存在原来的位置。"),
        ("تأمّل كيف يلتقي النص العربي، الذي يُقرأ من اليمين إلى اليسار، بترجمة صينية تبدأ من الطرف الآخر من الصفحة.",
         "试着观察两段文字的起点。阿拉伯语从右往左读，中文译文则从页面的另一侧开始。"),
        ("جرّب البحث عن كلمة من الجملة الأولى ثمّ بدّل بين النص الأصلي والترجمة. يمكنك أيضًا تغيير حجم الخط في وضع القراءة.",
         "可以搜索第一句里的词，再切换原文和译文。阅读模式下还可以调整字号。"),
        ("لا يتغيّر ترتيب الأرقام في هذا المثال، سواء قرأت الصفحة بالعربية أو بالصينية.",
         "不管用阿拉伯语还是中文阅读，这个示例里的数字顺序都不会改变。"),
    ]
    content = f"""<!doctype html><html lang="ar-EG" dir="rtl"><head><title>{rows[0][0]}</title>
    <style>body {{background:#fbfaf7;color:#292723;margin:0 auto;padding:0 6%;max-width:38em;font:20px/1.85 system-ui}}
    h1 {{font-size:1.6em;border-bottom:1px solid #bcac92}}strong {{color:#206372}}
    pre {{padding:.6em 1em;background:#f2eee7;overflow:auto;border-radius:6px}}</style></head>
    <body><article><h1>{rows[0][0]}</h1><p>{rows[1][0]}<strong>{rows[2][0]}</strong>{rows[3][0]}</p>
    <p>{rows[4][0]}</p><p>{rows[5][0]}</p><p>{rows[6][0]}</p><pre>elapsed = 12 - 4</pre></article></body></html>"""
    return _article(folder, content, rows, "ar")


def world_sample(folder: Path, *, complete=False):
    from easyread.app import languages

    samples = json.loads(Path(__file__).with_name("global_passages.json").read_text(encoding="utf-8"))
    if complete:
        samples.update(json.loads(Path(__file__).with_name("global_script_samples.json").read_text(encoding="utf-8")))
        assert set(samples) == languages.LANGUAGES.keys() - {"zh"}
    title = ("Reading across languages", f"{len(samples)} 段原文与中文对照")
    parts = [f"""<!doctype html><html lang="en"><head><title>{title[0]}</title>
    <style>
    body {{background:#fbfaf7;color:#272624;margin:0 auto;padding:2em 6% 6em;max-width:34em;font:19px/1.85 system-ui}}
    article>small {{font:600 .75rem/1.6 system-ui;letter-spacing:.16em;color:#246974}}
    h1 {{margin:.35em 0 1.15em;line-height:1.55;font-size:clamp(26px,5vw,36px)}}
    h1 [lang=en] {{font:italic normal .75em/1.55 Georgia,serif;color:#736b60}}
    p {{border-top:1px solid #d4c9b8;margin:0;padding:.9em 0 1.25em;overflow-wrap:anywhere}}
    p::before {{content:attr(data-locale);display:block;font:600 14px/1.8 system-ui;
      direction:ltr;text-align:left;color:#246974;margin-bottom:.6em;unicode-bidi:isolate}}
    p [dir=rtl] {{font-size:1.12em;line-height:2}}
    p [lang=zh-CN] {{font-size:.92em;color:#665e53}}
    </style></head><body><article><small translate="no">EASYREAD · {len(samples) + 1} LANGUAGES</small>
    <h1>{title[0]}</h1>"""]
    for code, (text, _) in samples.items():
        native, _, name = languages.LANGUAGES[code]
        label = html.escape(f"{native}  ·  {name}", quote=True)
        parts.append(f'<p lang="{code}" data-locale="{label}">{html.escape(text)}</p>')
    parts.append("</article></body></html>")
    return _article(folder, "".join(parts), [title, *samples.values()], "en")


def serve_sample(home: Path, files: Path, out: Path):
    library = home / "library"
    os.environ.pop("EASYREAD_LANG", None)
    os.environ.update(EASYREAD_HOME=str(home), EASYREAD_LIBRARY=str(library), EASYREAD_SYSTEM_LANG="en-US")
    sys.path.insert(0, str(ROOT))
    from easyread.app import prefs
    from easyread.export.build import build
    from easyread.export.epub import build_epub
    from easyread.server.launch import serve
    from easyread.library.store import write_json_atomic
    write_json_atomic(home / "config.json", {"engine": "none", "auto_translate": False, "target": "ar",
                                            "check_updates": False, "library_dir": str(library)})
    prefs.save({"reader": {"mode": "bi", "biOrder": "original"}})
    out.mkdir(parents=True, exist_ok=True)
    for pair in PAIRS:
        folder = library / pair
        folder.mkdir(parents=True)
        shutil.copyfile(files / (pair + ".pdf"), folder / "source.pdf")
        ws = sample_paper(folder, pair)
        build(ws, out / (pair + ".html"), lang="ar")
        if pair == "en-ar":
            build(ws, out / "en-ar-mobile.html", lang="ar", mobile=True)
        if pair == "ar-en":
            # Reuse the exact two PDF pages without a single processed block.
            raw = library / "ar-raw"
            shutil.copytree(folder, raw)
            from easyread.library.store import Workspace
            source = Workspace(raw)
            raw_paper = source.load("paper")
            raw_paper.update(blocks=[], translation={"done_pages": []})
            raw_paper["meta"].update(title_zh="", title_en="PDF")
            write_json_atomic(source.paper_path, raw_paper)
            write_json_atomic(raw / "layout.json", {})
            build(source, out / "ar-raw.html", lang="ar")
            build(source, out / "ar-raw-mobile.html", lang="zh", mobile=True)
        build_epub(ws, out / (pair + ".epub"))
    web = web_sample(library / "web-ar-zh")
    build(web, out / "web-ar-zh.html", lang="zh")
    world = world_sample(library / "world")
    build(world, out / "world.html", lang="zh")
    build_epub(world, out / "world.epub")
    atlas = world_sample(home / "atlas", complete=True)
    build(atlas, out / "atlas.html", lang="zh")
    build_epub(atlas, out / "atlas.epub")
    prefs.save({"ui": {"lang": "en"}, "reader": {"mode": "bi", "biOrder": "translation"}})
    try:
        serve(0)
    finally:
        logging.shutdown()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", action="store_true")
    parser.add_argument("--files", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.sources:
        print(json.dumps({pid: source_html(pid) for pid in PAIRS}, ensure_ascii=False))
    else:
        with tempfile.TemporaryDirectory(prefix="easyread-world-") as tmp:
            serve_sample(Path(tmp), args.files, args.out)
