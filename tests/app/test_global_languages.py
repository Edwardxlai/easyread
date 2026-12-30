"""Global language identifiers, settings, persistence and safe fallback."""
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from easyread.app import config, i18n, languages
from easyread.library import passage_search
from easyread.library.store import Workspace, write_json_atomic
from easyread.translate import langs, prompt_style


class GlobalLanguages(unittest.TestCase):
    def test_new_profile_and_legacy_implicit_target(self):
        with (tempfile.TemporaryDirectory() as temp,
              patch.object(config, "CONFIG_PATH", Path(temp) / "config.json"),
              patch.dict(config.DEFAULTS, target="ar"),
              patch.dict("os.environ", EASYREAD_TARGET="")):
            self.assertEqual(config.load()["target"], "ar")
            write_json_atomic(config.CONFIG_PATH, {"engine": "none"})
            self.assertEqual(config.load()["target"], "zh")
            self.assertEqual(config.save({"auto_translate": False})["target"], "zh")
            write_json_atomic(config.CONFIG_PATH, {"engine": "none"})
            with patch.dict("os.environ", EASYREAD_TARGET="fr"):
                self.assertEqual(config.load()["target"], "fr")
                write_json_atomic(config.CONFIG_PATH, {"target": "pt_BR"})
                self.assertEqual(config.load()["target"], "pt-BR")
            self.assertEqual(json.loads(config.CONFIG_PATH.read_text("utf-8")), {"target": "pt_BR"})

    def test_guide_controls_preserve_current_dictionary_and_shortcut(self):
        help_text = languages.CATALOG["readingHelp"]
        self.assertEqual(help_text.keys(), languages.LANGUAGES.keys())
        reference = help_text["zh"]["labels"]
        counts = dict(source=13, search=10, annotate=16, target=14, share=13)
        self.assertEqual(len(set(word for group in reference.values() for word in group)), 66)
        self.assertEqual(reference["source"][4], "自动")
        self.assertEqual(reference["annotate"][-2:], ["慢速朗读", "停止朗读"])
        self.assertEqual(reference["share"][-3:], ["彻底删除", "清空回收站", "删了不能撤销。"])
        for code, texts in help_text.items():
            self.assertEqual(texts["search"].count("Ctrl+F"), 1, code)
            self.assertIn("HTML", texts["htmlExport"], code)
            self.assertNotRegex(texts["htmlExport"], r"[<>\x00-\x1f\u202a-\u202e\ufffd]", code)
            labels = texts["labels"]
            self.assertEqual(labels.keys(), counts.keys(), code)
            for key, words in labels.items():
                self.assertTrue(texts[key].strip(), (code, key))
                self.assertEqual(len(words), counts[key], (code, key))
                self.assertTrue(all(v.strip() for v in words))
                if code in languages.UI and code != "zh":
                    ui = i18n.ui_dict(code)
                    self.assertEqual(words, [ui[k] for k in reference[key]], (code, key))
        self.assertLessEqual(languages.CATALOG["searchAliases"].keys(), languages.LANGUAGES.keys())

    def test_untagged_shared_scripts_use_diagnostic_letters_or_words(self):
        data = json.loads(Path(__file__).with_name("script_hint_samples.json").read_text("utf-8"))
        for code, samples in data.items():
            for sample in samples:
                self.assertEqual(languages.script_hint(sample), code, sample)
        self.assertEqual(languages.script_hint("PDF 2026"), "")
        for rules in languages.CATALOG["hints"].values():
            for rule in rules:
                self.assertIn(rule["code"], languages.LANGUAGES)
                self.assertTrue(rule.keys() & {"chars", "snippets", "words"})

    def test_every_ui_and_translation_target_has_a_working_default(self):
        self.assertEqual(len(languages.UI), len(set(languages.UI)))
        self.assertLessEqual(set(languages.UI), languages.LANGUAGES.keys())
        self.assertLessEqual(languages.RTL, languages.LANGUAGES.keys())
        localized = json.loads((i18n.EN_PATH.parent.parent / "translation-styles.json").read_text("utf-8"))
        self.assertEqual(set(localized), set(languages.UI) - {"zh", "zh-Hant", "en"})
        for target, names in languages.LANGUAGES.items():
            self.assertEqual(len(names), 3)
            self.assertTrue(all(names))
            self.assertEqual(languages.resolve(target), target)
            self.assertEqual(langs.valid(target), target)
            for ui in languages.UI:
                result = prompt_style.default(target, ui)
                self.assertNotIn("{language}", result, (target, ui))
                self.assertTrue(result.strip())
                if ui in localized:
                    self.assertIn(names[0], result, (target, ui))
                self.assertEqual(prompt_style.effective({"target":target, "translation_prompt":"研究用 * مثال"}, ui),
                                 "研究用 * مثال")

    def test_locale_resolution_and_ui_fallback(self):
        for value, expected in [
            ("zh_HK.UTF-8","zh-Hant"), ("zh-Hans-TW","zh"), ("zh-Hant","zh-Hant"),
            ("ar_SA","ar"), ("he_IL","he"), ("iw","he"), ("ji","yi"), ("pt_BR","pt-BR"),
            ("pa-PK","pa-Arab"), ("pa-Guru-PK","pa"), ("sr-Latn-ME","sr-Latn"),
            ("en-CA:fr","en"), ("in","id"), ("tl_PH","fil"), ("no","nb"),
            ("",""), ("../ar",""), ("EN<script>",""), (None,""), (3,""), (["ko"],""),
        ]:
            self.assertEqual(languages.resolve(value),expected,value)
        self.assertEqual(i18n._tag_lang("pt_BR"),"pt")
        self.assertEqual(i18n._tag_lang("fa_IR"),"fa")
        self.assertEqual(i18n._tag_lang("xx-YY"),"en")
        self.assertEqual(i18n.ui_dict("../../x"),{})

    def test_page_directions_and_active_dictionary(self):
        page = '<html lang="zh-CN"><head><title>EasyRead</title></head></html>'
        with patch("easyread.app.config.load",return_value={"target":"ar"}):
            for ui in languages.UI:
                out = i18n.inject(page, ui)
                self.assertIn(f'lang="{languages.html_tag(ui)}" dir="{languages.direction(ui)}"',out)
                self.assertIn('data-target="ar"',out)
                self.assertEqual(out.count('id="pr-i18n"'),int(ui!="zh"))
                self.assertEqual(out.count('id="pr-languages"'),1)
                self.assertEqual(out.count('</script>'),1+int(ui!="zh"))

    def test_ui_fallback_keeps_the_system_guide_local(self):
        page = '<html lang="zh-CN"><head><title>Test</title></head></html>'
        with (patch("easyread.app.config.load",return_value={"target":"ar"}),
              patch.object(i18n, "system_locale", return_value="pa-PK"),
              patch.object(i18n, "choice", return_value="auto"),
              patch.object(i18n, "lang", return_value="en")):
            out = i18n.inject(page, live=True)
            self.assertIn('lang="en" dir="ltr"',out)
            self.assertIn('data-guide-lang="pa-Arab"',out)
            self.assertIn('data-target="ar"',out)
            self.assertNotIn("data-guide-lang=",i18n.inject(page))
            self.assertNotIn("data-guide-lang=",i18n.inject(page,"ar",live=True))

    def test_missing_locale_falls_back_to_english_and_invalid_ids_do_not_load_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            en = Path(tmp) / "en.json"
            en.write_text('{"设置":"Settings","笔记":"Notes"}',encoding="utf-8")
            with patch.object(i18n,"EN_PATH",en):
                self.assertEqual(i18n.ui_dict("ar"),i18n.en_dict())
                ar = en.with_name("ar.json")
                ar.write_text('{"设置":"الإعدادات","笔记":null}',encoding="utf-8")
                self.assertEqual(i18n.ui_dict("ar"),{"设置":"الإعدادات","笔记":"Notes"})
                self.assertEqual(i18n.ui_dict("../ar"),{})

    def test_paper_override_is_atomic_and_can_return_to_the_original_hint(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Workspace(Path(tmp))
            paper = {"meta":{"source_lang":"fr","target":"ar"},"blocks":[]}
            write_json_atomic(ws.root / "paper.json",paper)
            ws.patch_item({"meta_override":{"title_en":"A custom title"}})
            self.assertEqual(ws.patch_item({"source_lang":"ar-SA"})["meta_override"],
                             {"title_en":"A custom title","source_lang":"ar"})
            with self.assertRaises(ValueError):
                ws.patch_item({"source_lang":"not-a-language"})
            self.assertEqual(ws.load("item")["meta_override"]["source_lang"],"ar")
            self.assertEqual(langs.source_code(ws, paper["meta"]), "ar")
            self.assertIn("Arabic (ar)", langs.source_hint(ws, paper["meta"]))
            self.assertEqual(langs.source_code(ws, paper["meta"], {"source_lang":"he-IL"}), "he")
            self.assertEqual(ws.patch_item({"source_lang":""})["meta_override"],{"title_en":"A custom title"})
            self.assertEqual(langs.source_code(ws, paper["meta"]), "fr")
            self.assertEqual(ws.load("paper"),paper)

    def test_old_translation_markers_prevent_relabelling(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Workspace(Path(tmp))
            for block in [{"caption_zh":"图"}, {"items":[{"zh":"列表"}]}, {"web_runs":[{"zh":"原文"}]}]:
                paper = {"meta":{}, "blocks":[block]}
                write_json_atomic(ws.root / "paper.json",paper)
                langs.remember(ws,"ar")
                self.assertNotIn("target",ws.load("paper")["meta"])
                self.assertEqual(langs.translation_target(ws, {"target":"ar"}), "zh")

    def test_concurrent_web_and_full_page_translation_pin_exactly_one_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Workspace(Path(tmp))
            write_json_atomic(ws.root / "paper.json", {"meta":{"target":""}, "blocks":[]})
            with ThreadPoolExecutor(max_workers=6) as pool:
                choices = list(pool.map(lambda code: langs.translation_target(ws, {"target":code}),
                                        ["ar", "pt_BR", "ur", "en", "pl", "he-IL"]))
            self.assertEqual(set(choices), {ws.load("paper")["meta"]["target"]})
            self.assertIn(choices[0], {"ar","pt-BR","ur","en","pl","he"})

    def test_library_search_respects_combining_signs(self):
        for a,b in [("الـقِراءة","القراءة"),("שָׁלוֹם","שלום"),("İstanbul","istanbul"),
                    ("Straße","STRASSE"),("re\u0301sume\u0301","résumé"),("한글","한글")]:
            self.assertEqual(list(passage_search.terms(a)), list(passage_search.terms(b)))
        for s in ["हिन्दी","বাংলা","தமிழ்","പഠനം","má"]:
            self.assertEqual(list(passage_search.terms(s)),[s])
        self.assertNotEqual(list(passage_search.terms("का")),list(passage_search.terms("क")))
        self.assertNotEqual(list(passage_search.terms("أتى")),list(passage_search.terms("اتى")))
        for variant in ["اندازهٔ قلم", "اندازۀ قلم"]:
            self.assertEqual(list(passage_search.terms(variant)), ["اندازه", "قلم"])
        for base, chillu in zip("ണനരലള", "ൺൻർൽൾ"):
            self.assertEqual(list(passage_search.terms("അ" + base + "\u0d4d\u200d")), ["അ" + chillu])
        self.assertEqual(list(passage_search.terms("പേജില്\u200d")), ["പേജിൽ"])
        self.assertNotEqual(list(passage_search.terms("പേജില്\u200c")), ["പേജിൽ"])
        self.assertEqual(list(passage_search.terms("۲۰۲۶ ۲۰٠١ ९")), ["2026", "2001", "9"])
