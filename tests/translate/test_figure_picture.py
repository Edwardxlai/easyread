import base64
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

from PIL import Image, ImageChops, ImageDraw, ImageFont

from easyread.library.store import Workspace, write_json_atomic
from easyread.translate import figure_images, figure_labels

INK, PAPER = (30, 30, 30), (200, 230, 250)


class FigurePictureTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.ws = Workspace(Path(temp.name))
        (self.ws.root / "figures").mkdir()
        self.image = Image.new("RGB", (800, 400), PAPER)
        self.draw = ImageDraw.Draw(self.image)
        self.font = ImageFont.load_default(48)
        self.cfg = {"engine": "claude", "claude": {}, "figure_images": {
            "enabled": True, "provider": "api", "base_url": "https://example.test/v1", "model": "editor"}}

    def write(self, x, y, text):
        self.draw.text((x, y), text, INK, self.font)
        return self.draw.textbbox((x, y), text, self.font)

    def label(self, box, text, translation, **extra):
        w, h = self.image.size
        return {"box": [box[0] / w * 1000, box[1] / h * 1000, box[2] / w * 1000, box[3] / h * 1000],
                "align": "center", "text": text, "translation": translation, **extra}

    def generate(self, reply, manual=True):
        self.image.save(self.ws.root / "figures/source.png")
        block = {"id": "fig1", "page": 1, "type": "figure", "src": "figures/source.png", "image_en": "x", "image_zh": "x"}
        write_json_atomic(self.ws.paper_path, {"meta": {"target": "zh"}, "blocks": [block]})
        reply = reply if isinstance(reply, str) else json.dumps(reply)
        with patch.object(figure_labels.engines, "run", return_value=reply) as self.run, \
                patch.object(figure_images.image_edit, "edit", return_value=b"redrawn") as self.redraw:
            result = figure_images.generate(self.ws, self.cfg, {1}, threading.Event(), lambda msg: None, allow_no_text=manual)
        return result, self.ws.load("paper")["blocks"][0].get("translated_image")

    def saved(self, asset):
        root = ElementTree.parse(self.ws.root / asset["src"]).getroot()
        data = next(v for k, v in root[0].attrib.items() if k.endswith("href")).split(",", 1)[1]
        with Image.open(io.BytesIO(base64.b64decode(data))) as image:
            return image.convert("RGB"), root[1:]

    def ink(self, image, box):
        area = image.crop(box)
        return ImageChops.difference(area, Image.new("RGB", area.size, PAPER)).convert("L").point(lambda v: v > 60).getbbox()

    def test_letters_that_touch_a_frame_are_erased_and_the_frame_stays(self):
        box = self.write(200, 100, "single process")
        self.draw.rectangle((40, box[3] - 3, 760, box[3] + 1), INK)
        result, asset = self.generate({"labels": [self.label(box, "single process", "单一进程")]})
        self.assertEqual(result["generated"], 1, result)
        self.redraw.assert_not_called()
        image, texts = self.saved(asset)
        self.assertEqual([t.text for t in texts], ["单一进程"])
        self.assertIsNone(self.ink(image, (0, 0, 800, box[3] - 3)))
        self.assertEqual(self.ink(image, (0, box[3] - 2, 800, box[3] + 1)), (40, 0, 761, 3))
        [(source, region)] = asset["regions"]
        self.assertEqual(source, "single process")
        for got, want in zip(region, (box[0] / 800, box[1] / 400, box[2] / 800, box[3] / 400)):
            self.assertAlmostEqual(got, want, delta=.02)

    def test_a_box_that_starts_late_still_removes_the_whole_word(self):
        box = self.write(300, 150, "stack")
        _, asset = self.generate({"labels": [self.label((box[0] + 34, *box[1:]), "stack", "堆栈")]})
        self.assertIsNone(self.ink(self.saved(asset)[0], (0, 0, 800, 400)))

    def test_a_box_that_ends_early_still_removes_the_last_letter(self):
        box = self.write(300, 150, "balancing")
        _, asset = self.generate({"labels": [self.label((box[0] - 40, box[1], box[2] - 70, box[3]), "balancing", "平衡")]})
        self.assertIsNone(self.ink(self.saved(asset)[0], (0, 0, 800, 400)))

    def test_a_box_around_one_of_two_lines_is_refused(self):
        box = self.write(200, 100, "input")
        self.write(200, 160, "features")
        _, asset = self.generate({"labels": [self.label(box, "input\nfeatures", "输入\n特征")]})
        self.redraw.assert_called_once()
        self.assertTrue(asset["src"].endswith(".webp"))

    def test_similar_labels_share_one_size_and_breaks_come_from_the_model(self):
        first, second = self.write(80, 40, "server"), self.write(480, 40, "client")
        wrapped = self.draw.multiline_textbbox((80, 200), "new thread\nto serve", self.font)
        self.draw.multiline_text((80, 200), "new thread\nto serve", INK, self.font)
        _, asset = self.generate({"labels": [
            self.label(first, "server", "服务器"), self.label(second, "client", "客户端"),
            self.label(wrapped, "new thread\nto serve", "新建线程\n提供服务")]})
        _, texts = self.saved(asset)
        self.assertEqual([t.text for t in texts], ["服务器", "客户端", "新建线程", "提供服务"])
        self.assertEqual(texts[0].get("font-size"), texts[1].get("font-size"))
        self.assertEqual(asset["regions"][2][0], "new thread to serve")

    def test_text_that_cannot_be_replaced_cleanly_goes_to_the_configured_service(self):
        box = self.write(200, 100, "process")
        noise = Image.effect_noise(self.image.size, 200).convert("RGB")
        cases = {
            "model declines": (None, '{"mode":"redraw"}'),
            "photo": (noise, {"labels": [self.label(box, "process", "进程")]}),
            "nothing there": (None, {"labels": [self.label((500, 300, 700, 350), "ghost", "幽灵")]}),
            "too long": (None, {"labels": [self.label(box, "process", "进程" * 40)]}),
            "listed twice": (None, {"labels": [self.label(box, "process", "进程")] * 2}),
        }
        clean = self.image
        for name, (image, reply) in cases.items():
            with self.subTest(name):
                self.image = image or clean
                result, asset = self.generate(reply)
                self.assertEqual(result["generated"], 1, result)
                self.redraw.assert_called_once()
                self.assertTrue(asset["src"].endswith(".webp"))
                self.assertNotIn("regions", asset)

    def test_a_letter_joined_to_a_drawing_is_never_left_behind(self):
        for name in ("diagonal", "curve"):
            with self.subTest(name):
                self.draw.rectangle((0, 0, 800, 400), PAPER)
                box = self.write(200, 100, "process")
                if name == "diagonal":
                    self.draw.line((box[0] - 60, box[1] - 80, box[0] + 76, box[3] + 100), INK, 5)
                else:
                    self.draw.arc((box[0] - 130, box[1] - 90, box[0] + 14, box[3] + 90), -90, 90, INK, 5)
                _, asset = self.generate({"labels": [self.label(box, "process", "进程")]})
                self.redraw.assert_called_once()
                self.assertTrue(asset["src"].endswith(".webp"))

    def test_the_edge_of_an_icon_above_the_label_stays(self):
        box = self.write(200, 100, "users")
        bar = (box[0] + 20, box[1] - 7, box[0] + 60, box[1] - 3)
        self.draw.rectangle(bar, INK)
        _, asset = self.generate({"labels": [self.label(box, "users", "用户")]})
        image, _ = self.saved(asset)
        self.assertEqual(self.ink(image, (box[0] - 20, box[1] - 20, box[2] + 20, box[3] + 20)), (40, 13, 81, 18))

    def test_the_broken_edge_of_a_box_is_not_text(self):
        box = self.write(200, 100, "users")
        self.draw.rectangle((40, box[3] + 8, 760, 300), INK)
        for x in range(40, 760, 24):
            self.draw.line((x, box[3] + 7, x + 15, box[3] + 7), INK)
        label = self.label((box[0], box[1], box[2], box[3] + 8), "users", "用户")
        _, asset = self.generate({"labels": [label]})
        image, _ = self.saved(asset)
        self.assertEqual(self.ink(image, (box[0], box[1], box[2], box[3] + 7)), None)
        self.assertNotEqual(self.ink(image, (box[0], box[3] + 7, box[2], box[3] + 8)), None)

    def test_joined_serifs_are_text_and_box_corners_are_not(self):
        box = self.write(200, 100, "users come soon")
        self.draw.line((box[0] + 10, box[3] - 2, box[0] + 200, box[3] - 2), INK, 2)
        frame = (box[0] - 12, box[1] - 12, box[2] + 12, box[3] + 12)
        self.draw.rounded_rectangle(frame, 10, outline=INK, width=2)
        _, asset = self.generate({"labels": [self.label(frame, "users come soon", "用户")]})
        image, _ = self.saved(asset)
        self.assertIsNone(self.ink(image, (box[0] - 6, box[1] - 6, box[2] + 6, box[3] + 6)))
        for x, y in ((frame[0], frame[1]), (frame[2] - 5, frame[1]), (frame[0], frame[3] - 5), (frame[2] - 5, frame[3] - 5)):
            corner = (x, y, x + 6, y + 6)
            self.assertEqual(self.ink(image, corner), self.ink(self.image, corner))

    def test_a_box_around_the_whole_button_never_erases_the_button(self):
        box = self.write(200, 100, "users")
        frame = (box[0] - 24, box[1] - 24, box[2] + 24, box[3] + 24)
        self.draw.rounded_rectangle(frame, 16, outline=INK, width=2)
        before = self.image.copy()
        ImageDraw.Draw(before).rectangle((box[0] - 6, box[1] - 6, box[2] + 6, box[3] + 6), PAPER)
        _, asset = self.generate({"labels": [self.label(frame, "users", "用户")]})
        self.assertLess(max(high for _, high in ImageChops.difference(self.saved(asset)[0], before).getextrema()), 40)

    def test_a_box_that_sits_too_low_still_removes_the_tall_letters(self):
        box = self.write(200, 100, "global")
        _, asset = self.generate({"labels": [self.label((box[0], box[1] + 14, box[2], box[3] + 10), "global", "全局")]})
        self.assertIsNone(self.ink(self.saved(asset)[0], (0, 0, 800, 400)))

    def test_dense_letters_on_a_gradient_are_not_the_background(self):
        for x in range(800):
            self.draw.line((x, 0, x, 400), (200 + x // 16, 60 + x // 5, 20 + x // 5))
        paper = self.image.copy()
        box = self.draw.textbbox((200, 100), "State", self.font, stroke_width=1)
        self.draw.text((200, 100), "State", "white", self.font, stroke_width=1)
        _, asset = self.generate({"labels": [self.label(box, "State", "状态")]})
        image, [text] = self.saved(asset)
        self.assertLess(max(high for _, high in ImageChops.difference(image, paper).getextrema()), 40)
        self.assertEqual(text.get("fill"), "#ffffff")

    def test_a_shape_beside_the_label_stays_and_the_text_clears_the_frame(self):
        box = self.write(200, 100, "client")
        self.draw.ellipse((box[0] - 44, box[1], box[0] - 12, box[1] + 32), INK)
        self.draw.rectangle((40, box[1] - 6, 760, box[1] - 2), INK)
        _, asset = self.generate({"labels": [self.label(box, "client", "客户", bold=True)]})
        image, [text] = self.saved(asset)
        self.assertEqual(self.ink(image, (box[0] - 50, box[1] + 2, 700, 300)), (6, 0, 39, 31))
        middle = float(text.get("transform").split()[1].split(")")[0])
        self.assertGreaterEqual(middle - .4 * float(text.get("font-size")), box[1] - 1)
        self.assertEqual(text.get("font-weight"), "700")

    def test_bad_replies_and_figures_without_words_never_trigger_a_redraw(self):
        box = self.write(200, 100, "process 1")
        good = self.label(box, "process 1", "进程 1")
        for reply in ("not json", "[]", {}, {"labels": []}, {"labels": [{**good, "box": [0, 0, 2000, 10]}]},
                      {"labels": [{**good, "translation": "进程 2"}]}, {"labels": [{**good, "text": ""}]},
                      {"labels": [{**good, "text": "same", "translation": "same"}]}):
            with self.subTest(reply=reply):
                result, asset = self.generate(reply)
                self.assertIn("fig1", result["failed"])
                self.assertIsNone(asset)
                self.redraw.assert_not_called()

    def test_only_claude_is_asked_to_locate_text(self):
        box = self.write(200, 100, "process")
        reply = {"labels": [self.label(box, "process", "进程")]}
        self.generate(reply)
        self.assertIn("figures/source.png", self.run.call_args.args[1])
        self.redraw.assert_not_called()
        for engine in ("codex", "openai", "grok"):
            with self.subTest(engine=engine):
                self.cfg.update(engine=engine, openai={"vision": True})
                self.generate(reply)
                self.run.assert_not_called()
                self.redraw.assert_called_once()


if __name__ == "__main__":
    unittest.main()
