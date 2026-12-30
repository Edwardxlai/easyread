"""Localized suggestions must never broaden a color-filtered note request."""
import unittest
from unittest.mock import patch

from easyread.app import i18n, languages
from easyread.chat import chat, mark_requests


class MarksLanguageTest(unittest.TestCase):
    def test_every_shipped_suggestion_with_every_pen(self):
        for code in languages.UI:
            with self.subTest(code=code), patch.object(i18n, "lang", return_value=code):
                colors = set()
                for pen in chat.COLOR_NAMES.values():
                    label = i18n.tr(pen)
                    colors.add(label)
                    question = i18n.tr(mark_requests.SINGLE, color=label)
                    self.assertEqual(chat.wants_marks(question), (True, {pen}), question)
                self.assertEqual(len(colors), 4)
                self.assertEqual(chat.wants_marks(i18n.tr(mark_requests.ALL)), (True, None))
                for general in ("这篇论文主要解决什么问题？", "论文的结论有哪些适用条件？"):
                    self.assertEqual(chat.wants_marks(i18n.tr(general)), (False, None))

    def test_mixed_script_and_inflection(self):
        examples = (
            ("ar", "ما العلاقة بين المقاطع التي ظلّلتها بالأحمر؟", {"红"}),
            ("ar", "اربط ملاحظاتي باللّون الأَزرق والأَخضر", {"蓝", "绿"}),
            ("ar", "تَظْلِيلاتِي بِالأَصْفَر", {"黄"}),
            ("en", "Explain my red and blue highlights.", {"红", "蓝"}),
            ("en", "Explain what I highlighted in green.", {"绿"}),
            ("en", "How do my notes relate?", None),
            ("es", "Relaciona mis notas en verde.", {"绿"}),
            ("fr", "Explique mes annotations en rouge.", {"红"}),
            ("de", "Was ist an meinen Stellen, die ich markiert habe, rot?", {"红"}),
            ("ja", "赤でハイライトした箇所を説明して", {"红"}),
            ("te", "నా నీలం హైలైట్‌లు వివరించండి", {"蓝"}),
            ("mr", "माझ्या हिरव्या नोंदी समजावून सांगा", {"绿"}),
            ("gu", "મારી લીલી નોંધો સમજાવો", {"绿"}),
            ("pa", "ਮੇਰੇ ਨੀਲੇ ਨੋਟ ਸਮਝਾਓ", {"蓝"}),
            ("ml", "എന്റെ ചുവന്ന കുറിപ്പുകൾ വിശദീകരിക്കുക", {"红"}),
            ("ne", "मेरा पहेँला टिपोट बुझाउनुहोस्", {"黄"}),
            ("zh-Hant", "我標藍的那些段落有什麼關係？", {"蓝"}),
            ("zh", "我标红的那些有什么联系？", {"红"}),
        )
        with patch.object(i18n, "lang", return_value="en"):
            for lang, q, expected in examples:
                with self.subTest(q=q):
                    self.assertEqual(chat.wants_marks(q, lang), (True, expected))

    def test_inflected_pen_names_still_require_the_readers_request(self):
        for lang, phrase in [("mr", "हिरव्या रेषेचा अर्थ काय आहे?"), ("te", "నీలం గీత అర్థం ఏమిటి?"),
                             ("gu", "લીલી રેખાનો અર્થ શું છે?"), ("pa", "ਹਰੇ ਰੰਗ ਦਾ ਕੀ ਅਰਥ ਹੈ?"),
                             ("ml", "ചുവന്ന വര എന്താണ്?"), ("ne", "नीला रेखाले के जनाउँछन्?")]:
            with self.subTest(q=phrase):
                self.assertEqual(chat.wants_marks(phrase, lang), (False, None))

    def test_unrelated_words_do_not_attach_annotations(self):
        with patch.object(i18n, "lang", return_value="ar"):
            for q in ["", "Why are these blue?", "The abstract highlights a red cell.",
                      "Please highlight the main results.", "Discuss the green curve in Fig. 5.",
                      "What are the highlights of the dataset?", "Compare infrared light and pressure.",
                      "ما المقصود بالضوء الأحمر؟", "هل لاحظ الكاتب اختلافا؟", "这条蓝色曲线是什么？"]:
                with self.subTest(q=q):
                    self.assertEqual(chat.wants_marks(q), (False, None))
