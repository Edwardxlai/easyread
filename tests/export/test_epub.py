"""EPUB 3.0 导出测试：ZIP 结构、严格 XML 校验、双语正文、批注划线、插图、论文笔记与 HTTP 接口。"""
from __future__ import annotations

import io
import os
import tempfile
import threading
import unittest
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

from easyread.app import config
from easyread.export.epub import build_epub
from easyread.library.store import Workspace, write_json_atomic
from easyread.server import server


class EpubExportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = Workspace(Path(self.tmp.name) / "paper001")
        (self.ws.root / "figures").mkdir(parents=True)
        (self.ws.root / "figures" / "fig1.png").write_bytes(b"\x89PNG\r\n\x1a\nfake-png-bytes")
        (self.ws.root / "figures" / "fig1-zh.webp").write_bytes(b"RIFF\x00\x00\x00\x00WEBPVP8 fake")

        write_json_atomic(self.ws.paper_path, {
            "schema": 2,
            "meta": {
                "title_zh": "给评测加上误差条：$\\alpha < \\beta$ & 统计学方法",
                "short_zh": "误差条评测",
                "title_en": "Adding Error Bars to Evals: Statistical Methods",
                "authors": "Evan Miller",
                "affiliation": "Anthropic",
                "date": "2024-11-04",
                "venue": "arXiv:2411.00640",
                "target": "zh",
                "pages": [{"n": 1, "img": "pages/p1.webp"}],
            },
            "translation": {"done_pages": [1]},
            "references": [
                {"id": "1", "text": "Smith et al. (2024). Evaluation Stats. https://example.com/paper"},
                {"id": "Miller-2024", "text": "Miller, E. (2024). Error bars."},
            ],
            "blocks": [
                {
                    "id": "abs",
                    "type": "para",
                    "role": "abstract",
                    "page": 1,
                    "zh": "这是摘要，包含 **粗体**、*斜体*、行内公式 $a < b & c > d$ 和代码 `<div & x>`。",
                    "en": "This is the abstract with **bold**, $a < b & c > d$, and `code`.",
                },
                {
                    "id": "h1",
                    "type": "heading",
                    "level": 1,
                    "num": "1",
                    "page": 1,
                    "zh": "引言",
                    "en": "Introduction",
                },
                {
                    "id": "p1",
                    "type": "para",
                    "page": 1,
                    "zh": "第一段原始译文，引用了[图 1](#fig:1)和[文献 1](#cite:1)，含特殊符号 & < >。\x07",
                    "en": "First paragraph original English text referencing [Figure 1](#fig:1).",
                },
                {
                    "id": "p-en-only",
                    "type": "para",
                    "page": 1,
                    "en": "An untranslated English-only paragraph with $x < y$.",
                },
                {
                    "id": "h1-1",
                    "type": "heading",
                    "level": 2,
                    "num": "1.1",
                    "page": 1,
                    "zh": "方法细节",
                    "en": "Method Details",
                },
                {
                    "id": "lst1",
                    "type": "para",
                    "role": "listing",
                    "num": "1",
                    "page": 1,
                    "zh": "def score(a, b):\n    return a < b and b > 0",
                    "en": "def score(a, b):\n    return a < b and b > 0",
                },
                {
                    "id": "eq1",
                    "type": "math",
                    "tag": "1",
                    "page": 1,
                    "tex": r"\text{SE} = \sqrt{\frac{p(1-p)}{n}} & \alpha < 0.05",
                },
                {
                    "id": "l1",
                    "type": "list",
                    "ordered": False,
                    "page": 1,
                    "items": [
                        {"zh": "第一条列表项", "en": "First list item"},
                        {"zh": "第二条列表项", "en": "Second list item"},
                    ],
                },
                {
                    "id": "t1",
                    "type": "table",
                    "num": "1",
                    "page": 1,
                    "align": "lr",
                    "head": [["模型", "准确率"]],
                    "rows": [["  Baseline", "82.1%\n(±1.2%)"], ["注：所有结果取均值。", ""]],
                    "caption_zh": "表 1：评测结果对比",
                    "caption_en": "Table 1: Benchmark comparison",
                },
                {
                    "id": "f1",
                    "type": "figure",
                    "num": "1",
                    "page": 1,
                    "src": "figures/fig1.png",
                    "translated_image": {"src": "figures/fig1-zh.webp", "source": "figures/fig1.png"},
                    "caption_zh": "图 1：误差条示意图",
                    "caption_en": "Figure 1: Error bar diagram",
                },
            ],
        })

        write_json_atomic(self.ws.reader_path, {
            "schema": 2,
            "rev": 3,
            "edits": {
                "p1": {"zh": "第一段修订译文，重点关注**误差条**与[图 1](#fig:1)以及[文献 1](#cite:1)。"},
            },
            "notes": {
                "n-hl": {
                    "id": "n-hl",
                    "anchor": "p1",
                    "key": "p1",
                    "side": "zh",
                    "kind": "highlight",
                    "color": "yellow",
                    "quote": "重点关注误差条",
                    "body": "",
                    "deleted": False,
                },
                "n-note": {
                    "id": "n-note",
                    "anchor": "p1",
                    "key": "p1",
                    "side": "zh",
                    "kind": "note",
                    "color": "blue",
                    "quote": "修订译文",
                    "body": "这里要核对公式 $x < y$ 的推导。",
                    "deleted": False,
                },
                "n-del": {
                    "id": "n-del",
                    "anchor": "p1",
                    "key": "p1",
                    "side": "zh",
                    "kind": "note",
                    "body": "这条已删除，不应出现",
                    "deleted": True,
                },
            },
            "paper_note": {
                "body": "# 总结\n\n这篇论文非常实用，给出了样本量估算方法。\n\n- 要点 1：中心极限定理\n- 要点 2：配对检验\n\n```python\nassert 1 < 2\n```",
            },
        })

        write_json_atomic(self.ws.discussion_path, {
            "schema": 2,
            "entries": [
                {"id": "d1", "anchor": "p1", "kind": "explain", "title": "补充解释", "body": "标准误随 $\\sqrt{n}$ 缩小。"},
            ],
        })

    def _assert_valid_epub_archive(self, epub_bytes: bytes) -> dict[str, bytes]:
        with zipfile.ZipFile(io.BytesIO(epub_bytes), "r") as zf:
            infos = zf.infolist()
            self.assertGreater(len(infos), 5)
            # 1. mimetype 必须是第一个条目且不压缩
            self.assertEqual(infos[0].filename, "mimetype")
            self.assertEqual(infos[0].compress_type, zipfile.ZIP_STORED)
            self.assertEqual(zf.read("mimetype"), b"application/epub+zip")

            files = {info.filename: zf.read(info.filename) for info in infos}

        for required in ("META-INF/container.xml", "OEBPS/content.opf", "OEBPS/nav.xhtml", "OEBPS/toc.ncx", "OEBPS/style.css"):
            self.assertIn(required, files, f"Missing required EPUB entry: {required}")

        # 2. 每个 XML / XHTML / OPF / NCX 都必须严格通过 ET.fromstring
        for name, data in files.items():
            if name.endswith((".xhtml", ".opf", ".ncx", ".xml")):
                with self.subTest(xml_entry=name):
                    try:
                        ET.fromstring(data)
                    except ET.ParseError as exc:
                        self.fail(f"Invalid XML in {name}: {exc}\n{data.decode('utf-8', errors='replace')}")
        return files

    def test_arabic_book_has_rtl_navigation_and_independent_original_languages(self):
        write_json_atomic(self.ws.paper_path, {
            "meta":{"title_zh":"القراءة", "title_en":"Reading", "source_lang":"fr","target":"ar"},
            "blocks":[{"id":"en","type":"para","page":1,"en":"Paper 24.","zh":"بحث 24."},
                      {"id":"he","type":"para","page":1,"en":"שלום","zh":"مرحبًا","source_lang":"he-IL"}],
        })
        self.ws.patch_item({"source_lang":"en-GB"})
        files = self._assert_valid_epub_archive(build_epub(self.ws).read_bytes())
        package = files["OEBPS/content.opf"].decode()
        self.assertIn('<dc:language>ar</dc:language>', package)
        self.assertIn('page-progression-direction="rtl"',package)
        chapter = next(body for name,body in files.items() if name.startswith("OEBPS/ch-") and b"Paper 24." in body)
        node = ET.fromstring(chapter)
        self.assertEqual((node.get("lang"),node.get("dir")),("ar","rtl"))
        originals = {"".join(p.itertext()):(p.get("lang"),p.get("dir")) for p in node.iter() if p.get("class")=="en"}
        self.assertEqual(originals["Paper 24."],("en","ltr"))
        self.assertEqual(originals["שלום"],("he","rtl"))

    def test_untranslated_arabic_epub_does_not_use_a_future_target_for_direction(self):
        write_json_atomic(self.ws.paper_path, {
            "meta":{"title_en":"كتاب", "target":"en"},
            "blocks":[{"id":"p","type":"para","page":1,"en":"أين يبدأ النص؟"}],
        })
        files = self._assert_valid_epub_archive(build_epub(self.ws).read_bytes())
        self.assertIn(b'<dc:language>ar</dc:language>', files["OEBPS/content.opf"])
        self.assertIn(b'page-progression-direction="rtl"', files["OEBPS/content.opf"])

    def test_build_epub_full_content_and_strict_xml(self):
        out = build_epub(self.ws)
        self.assertTrue(out.is_file())
        self.assertEqual(out.suffix, ".epub")
        files = self._assert_valid_epub_archive(out.read_bytes())

        # 检查 OPF 元数据与资源清单
        opf_text = files["OEBPS/content.opf"].decode("utf-8")
        self.assertIn("Evan Miller", opf_text)
        self.assertIn("arXiv:2411.00640", opf_text)
        self.assertIn("zh-CN", opf_text)
        self.assertIn("image/png", opf_text)
        self.assertIn("image/webp", opf_text)
        self.assertIn("paper-note.xhtml", opf_text)

        # 检查目录包含标题、二级标题与论文笔记
        nav_text = files["OEBPS/nav.xhtml"].decode("utf-8")
        ncx_text = files["OEBPS/toc.ncx"].decode("utf-8")
        for expected_toc in ("1 引言", "1.1 方法细节", "论文笔记"):
            self.assertIn(expected_toc, nav_text)
            self.assertIn(expected_toc, ncx_text)

        # 合并所有章节文本检查正文内容
        chapter_texts = "\n".join(
            data.decode("utf-8")
            for name, data in files.items()
            if name.startswith("OEBPS/ch-") and name.endswith(".xhtml")
        )
        # 译文（采用修订译文）与原文双语并存
        self.assertIn("修订译文", chapter_texts)
        self.assertNotIn("第一段原始译文", chapter_texts)
        self.assertIn("First paragraph original English text", chapter_texts)
        # 仅有原文的段落只出现一次
        self.assertEqual(chapter_texts.count("An untranslated English-only paragraph"), 1)
        # 划线高亮 <mark> 跨粗体依然正常插入
        self.assertIn('<mark class="hl hl-yellow">', chapter_texts)
        self.assertIn('<mark class="hl hl-blue">', chapter_texts)
        # 段落笔记与 AI 批注存在，已删除笔记不出现
        self.assertIn("这里要核对公式", chapter_texts)
        self.assertIn("补充解释", chapter_texts)
        self.assertNotIn("这条已删除，不应出现", chapter_texts)
        # 表格、代码清单、公式、图片、参考文献均存在
        self.assertIn("<table class=\"data-table\">", chapter_texts)
        self.assertIn("Baseline", chapter_texts)
        self.assertIn("def score(a, b):", chapter_texts)
        self.assertIn("math-block", chapter_texts)
        self.assertIn("<img src=\"images/", chapter_texts)
        self.assertIn("Smith et al. (2024)", chapter_texts)

        # 图片字节实际打入压缩包
        image_files = [name for name in files if name.startswith("OEBPS/images/")]
        self.assertEqual(len(image_files), 2)
        self.assertIn(b"\x89PNG\r\n\x1a\nfake-png-bytes", files.values())

        # 独立论文笔记章节
        paper_note_xhtml = files["OEBPS/paper-note.xhtml"].decode("utf-8")
        self.assertIn("这篇论文非常实用", paper_note_xhtml)
        self.assertIn("assert 1 &lt; 2", paper_note_xhtml)

    def test_equations_are_offline_images_with_source_fallback(self):
        write_json_atomic(self.ws.paper_path, {"blocks": [
            {"type": "para", "id": "p", "zh": r"比较 $x_i$ 和 \(x_i\)，保留代码 `$x_i$`。"},
            {"type": "math", "id": "eq", "tex": r"\frac{a}{b}", "tag": "2"},
            {"type": "math", "id": "unknown", "tex": r"\unknowncommand{x}"},
        ]})
        write_json_atomic(self.ws.reader_path, {"paper_note": {"body": "$$\n\\sqrt{x}\n$$"}})
        files = self._assert_valid_epub_archive(build_epub(self.ws).read_bytes())
        body = files["OEBPS/ch-00.xhtml"].decode()
        self.assertIn('<code>$x_i$</code>', body)
        self.assertIn(r'<code class="math-tex">\unknowncommand{x}</code>', body)
        self.assertIn('<span class="math-tag">(2)</span>', body)
        self.assertEqual(body.count('src="math/eq-1.svg"'), 2)
        self.assertIn(b'class="equation"', files["OEBPS/paper-note.xhtml"])
        manifest = ET.fromstring(files["OEBPS/content.opf"])
        images = manifest.findall(".//{*}item[@media-type='image/svg+xml']")
        self.assertEqual(len(images), 3)
        for image in images:
            svg = ET.fromstring(files["OEBPS/" + image.attrib["href"]])
            self.assertIsNotNone(svg.find(".//{http://www.w3.org/2000/svg}path"))

    def test_no_paper_note_omits_paper_note_chapter(self):
        write_json_atomic(self.ws.reader_path, {"schema": 2, "rev": 1, "edits": {}, "notes": {}, "paper_note": {}})
        out = build_epub(self.ws)
        files = self._assert_valid_epub_archive(out.read_bytes())
        self.assertNotIn("OEBPS/paper-note.xhtml", files)

    def test_http_endpoint_returns_epub(self):
        old_env = os.environ.get("EASYREAD_LIBRARY")
        old_app = getattr(server.Handler, "app", None)
        os.environ["EASYREAD_LIBRARY"] = self.tmp.name
        try:
            server.Handler.app = server.App(config.load())
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                url = f"http://127.0.0.1:{httpd.server_address[1]}/api/p/paper001/export?format=epub"
                with urllib.request.urlopen(url, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.headers.get("Content-Type"), "application/epub+zip")
                    disp = resp.headers.get("Content-Disposition") or ""
                    self.assertIn(".epub", disp)
                    body = resp.read()
                self._assert_valid_epub_archive(body)
            finally:
                httpd.shutdown()
                httpd.server_close()
        finally:
            server.Handler.app = old_app
            if old_env is None:
                os.environ.pop("EASYREAD_LIBRARY", None)
            else:
                os.environ["EASYREAD_LIBRARY"] = old_env


if __name__ == "__main__":
    unittest.main()
