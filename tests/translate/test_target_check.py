"""Guard against a model following 'zh' instead of the actual target language."""
import json
import shutil
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from easyread.app import languages
from easyread.engines import engines
from easyread.translate import model_fields, prompts, prompts_en, target_check, translate
from tests.translate.test_translate import make_ws


ORIGINAL = "The reader returned to the same paragraph and selected another line of the article. " * 2
WRONG = "此处的正文使用了模型提示词中的语言，而非用户此次选择的语言。" * 3
RIGHT = "عاد القارئ إلى الفقرة نفسها وحدّد سطرًا آخر من المقالة. " * 2


class TargetScriptTest(unittest.TestCase):
    def test_all_catalog_scripts_with_independent_samples(self):
        scripts = Path(__file__).resolve().parents[2] / "scripts"
        texts = {"zh": [WRONG]}
        for part in ("global_script_samples", "global_passages"):
            texts.update(json.loads((scripts / f"{part}.json").read_text("utf-8")))
        self.assertEqual(set(texts), set(languages.LANGUAGES))
        for code, (text, *_) in texts.items():
            with self.subTest(code=code):
                self.assertTrue(target_check._expected(code))
                target_check.check(code, [text] * 5)
                with self.assertRaises(engines.EngineError):
                    target_check.check(code, [WRONG if "CJK" not in target_check._expected(code) else RIGHT])

    def test_allow_formulas_names_short_text_and_mixed_quotations(self):
        for value in ("AI PDF 24:00", RIGHT + ORIGINAL, "EasyRead", "$" + ORIGINAL + "$",
                      "\x60\x60\x60sql\n" + ORIGINAL + "\n\x60\x60\x60", "\x60" + ORIGINAL + "\x60",
                      "https://example.org/" + "a" * 120, "1234" * 100):
            target_check.check("ar", [value])
        target_check.check("ja", ["ひらがな" * 30])
        target_check.check("ko", ["한국어" * 30])
        target_check.blocks("ar", [{"type": "para", "role": "listing", "zh": ORIGINAL}])
        target_check.check("fr", [ORIGINAL])  # No inference between languages sharing a script.

    def setUp(self):
        self.ws = make_ws(1)
        self.addCleanup(shutil.rmtree, self.ws.root, ignore_errors=True)
        self.cfg = {"engine": "openai", "target": "ar", "batch_pages": 1, "concurrency": 1,
                    "openai": {"vision": False}}

    @staticmethod
    def answer(text):
        return json.dumps({"meta": {"title_zh": text[:10]},
                           "blocks": [{"type": "para", "id": "p1", "page": 1, "en": ORIGINAL, "zh": text}]})

    def run_pages(self):
        with patch.object(translate.pdfwork, "locate"):
            return translate.translate_pages(self.ws, self.cfg, [1], threading.Event(), lambda *_: None)

    def test_bad_direct_response_retries_without_publishing_or_duplicate_blocks(self):
        with patch.object(engines, "run", side_effect=[self.answer(WRONG), self.answer(RIGHT)]) as run:
            self.assertEqual({}, self.run_pages())
        self.assertEqual(2, run.call_count)
        self.assertIn("OUTPUT LANGUAGE: Arabic (العربية, ar)", run.call_args.args[1][-320:])
        paper = self.ws.load("paper")
        self.assertEqual(paper["translation"]["done_pages"], [1])
        self.assertEqual([b["zh"] for b in paper["blocks"]], [RIGHT])
        self.assertEqual(paper["meta"]["title_zh"], RIGHT[:10])

    def test_language_keys_round_trip_without_clobbering_ids_or_literal_source(self):
        for code in languages.LANGUAGES:
            with self.subTest(code=code):
                field = model_fields.key(code)
                self.assertNotIn(field, ("en", "id", "type", "page", "items", "meta"))
                self.assertIn(f'"{field}"', prompts.schema(code))
                self.assertIn(f'"title_{field}"', prompts.schema(code))
                block = {"id": "zh", "en": "title_zh", field: "ok", "caption_" + field: "caption",
                         "image_" + field: "data", "items": [{"en": "zh", field: "term"}]}
                data = model_fields.decode({"meta": {"source_lang": "zh", "title_" + field: "title",
                                                      "short_" + field: "short"},
                                            "blocks": [block], "glossary": [{"en": "zh", field: "term"}]}, code)
                self.assertEqual(data["meta"], {"source_lang": "zh", "title_zh": "title", "short_zh": "short"})
                self.assertEqual(data["blocks"][0], {"id": "zh", "en": "title_zh", "zh": "ok",
                                 "caption_zh": "caption", "image_zh": "data", "items": [{"en": "zh", "zh": "term"}]})
                self.assertEqual(data["glossary"][0]["zh"], "term")
                self.assertEqual(model_fields.decode({field: {"ar": "zh"}}, code), {"zh": {"ar": "zh"}})

    def test_arabic_field_on_the_wire_leaves_document_text_and_item_keys_untouched(self):
        text = "The variable zh is labelled caption_zh. Keep it as zh."
        (self.ws.root / "extract/page-001.txt").write_text(text, encoding="utf-8")
        result = {"blocks": [{"type": "para", "id": "ar", "page": 1, "en": text, "ar": RIGHT}]}
        with patch.object(engines, "run", return_value=json.dumps(result)) as run:
            self.assertEqual({}, self.run_pages())
            prompt = run.call_args.args[1]
        self.assertIn(text, prompt)
        self.assertIn('"title_ar"', prompt)
        self.assertNotIn('"title_zh"', prompt)
        self.assertEqual(self.ws.load("paper")["blocks"][0]["zh"], RIGHT)
        fill = prompts_en.fill(self.ws, [1], {"ar": text})
        self.assertIn('"ar": {"键"', fill)
        self.assertIn(text, fill)
        with patch.object(engines, "run", return_value=json.dumps({"ar": RIGHT.strip()})):
            translate.retranslate(self.ws, self.cfg, "ar", "", threading.Event())
            self.assertEqual(self.ws.load("paper")["blocks"][0]["zh"], RIGHT.strip())

    def test_mismatch_never_marks_page_done_or_overwrites_existing_original(self):
        with patch.object(engines, "run", return_value=self.answer(WRONG)):
            self.assertIn("العربية", self.run_pages()[1])
        paper = self.ws.load("paper")
        self.assertEqual(paper["translation"]["done_pages"], [])
        self.assertEqual(paper["blocks"], [])
        self.assertFalse(paper["meta"].get("title_zh"))
        original = {"type": "para", "id": "p1", "page": 1, "en": ORIGINAL}
        self.ws.update("paper", lambda p: p.update(blocks=[original], translation={"done_pages": [1], "en_pages": [1]}))
        with patch.object(engines, "run", return_value=json.dumps({"zh": {"p1": WRONG}})):
            self.assertIn("العربية", self.run_pages()[1])
        paper = self.ws.load("paper")
        self.assertEqual(paper["blocks"], [original])
        self.assertEqual(paper["translation"]["en_pages"], [1])

    def test_bad_web_translation_is_not_cached(self):
        original = {"id": "b", "type": "para", "en": ORIGINAL, "page": 1, "web_runs": [{"id": "r", "en": ORIGINAL}]}
        self.ws.update("paper", lambda p: p.update(blocks=[original], meta={"source_type": "web", "title_en": ORIGINAL}))
        with patch.object(engines, "run", return_value=json.dumps({"r": WRONG})):
            self.assertIn("العربية", self.run_pages()[1])
        paper = self.ws.load("paper")
        self.assertFalse(paper["translation"]["done_pages"])
        self.assertEqual(paper["blocks"], [original])
