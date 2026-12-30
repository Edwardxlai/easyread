"""Local HTTP transport fixtures for bidirectional paper translation (no model or keys)."""
import json
import shutil
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from easyread.translate import langs, translate
from easyread.library.store import write_json_atomic
from tests.translate.test_translate import make_ws


class _LocalAPI(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"data":[]}')

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.calls.append((self.path, json.loads(raw)))
        # Exercise the normal streaming client, including a split within the Arabic title.
        text = json.dumps(self.server.answer, ensure_ascii=False)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.end_headers()
        for fragment in [text[:25], text[25:]]:
            event = {"choices":[{"delta":{"content":fragment},"finish_reason":None}]}
            self.wfile.write(("data: " + json.dumps(event,ensure_ascii=False) + "\n\n").encode("utf-8"))
        self.wfile.write(b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n')


class GlobalRoundTrip(unittest.TestCase):
    def setUp(self):
        self.ws = make_ws(2)
        self.addCleanup(shutil.rmtree,self.ws.root,ignore_errors=True)
        self.srv = ThreadingHTTPServer(("127.0.0.1",0),_LocalAPI)
        self.srv.calls = []
        self.addCleanup(self.srv.server_close)
        thread = threading.Thread(target=self.srv.serve_forever,args=(.05,),daemon=True)
        thread.start()
        self.addCleanup(thread.join,2)
        self.addCleanup(self.srv.shutdown)
        self.cfg = {"engine":"openai", "batch_pages":1, "concurrency":1,
                    "openai":{"api":"chat","model":"offline-fixture","vision":False,"timeout":5,
                              "base_url":f"http://127.0.0.1:{self.srv.server_port}/v1"}}

    def run_page(self,number,target,reply):
        self.srv.answer = reply
        with patch.object(translate.pdfwork,"locate",return_value=None):
            failed = translate.translate_pages(self.ws,dict(self.cfg,target=target),[number],
                                               threading.Event(),lambda *args:None)
        self.assertEqual(failed,{})
        path,body = self.srv.calls[-1]
        self.assertEqual(path,"/v1/chat/completions")
        self.assertTrue(body["stream"])
        return json.dumps(body["messages"],ensure_ascii=False),self.ws.load("paper")

    def test_arabic_source_and_chinese_target(self):
        original = "أين تبدأ القِراءة؟ ‖ هنا تبدأ."
        translated = "阅读从哪里开始？ ‖ 从这里开始。"
        (self.ws.root / "extract/page-001.txt").write_text(original.replace(" ‖ "," "),encoding="utf-8")
        msg,paper = self.run_page(1,"zh",{
            "meta":{"title_en":"القِراءة","title_zh":"阅读","source_lang":"ar-EG","target":"fr"},
            "blocks":[{"id":"p1-1","type":"para","page":1,"en":original,"zh":translated}]})
        self.assertIn("القِراءة",msg)
        self.assertIn("译成中文",msg)
        self.assertEqual(paper["meta"]["source_lang"],"ar")
        self.assertEqual(paper["meta"]["target"],"zh")
        self.assertEqual(paper["blocks"][0]["en"],original.replace(" ‖ "," "))
        self.assertEqual(len(paper["blocks"][0]["sents"]),2)
        self.assertEqual(langs.reply_code(paper["meta"]),"zh")

    def test_arabic_target_persists_across_pages_and_global_default_changes(self):
        for page,default in [(1,"ar-EG"),(2,"de")]:
            msg,paper = self.run_page(page,default,{
                "meta":{"title_en":"Reading","title_zh":"القِراءة","source_lang":"en-GB" if page==1 else "fr","target":"es"},
                "blocks":[{"id":f"p{page}-1","type":"para","page":page,
                           "en":"Where to start? ‖ Start here.","zh":"من أين نبدأ؟ ‖ نبدأ هنا."}]})
            self.assertIn("العربية",msg)
            self.assertEqual(paper["meta"]["target"],"ar")
            self.assertEqual(paper["meta"]["source_lang"],"en")
            self.assertEqual(langs.reply_code(paper["meta"]),"ar")
            b = next(b for b in paper["blocks"] if b["page"]==page and b.get("zh"))
            self.assertEqual(b["zh"],"من أين نبدأ؟ نبدأ هنا.")
            self.assertEqual(len(b["sents"]),2)
        self.assertEqual(paper["translation"]["done_pages"],[1,2])

    def test_web_translation_preserves_run_ids_and_remembers_target(self):
        original = "משפט קצר."
        paper = {"meta":{"source_type":"web","title_en":original,"source_lang":"he"},
                 "blocks":[{"id":"b","type":"heading","en":original,"page":1,
                            "web_runs":[{"id":"b-r1","en":original}]}]}
        write_json_atomic(self.ws.root/"paper.json",paper)
        msg,paper = self.run_page(1,"ar",{"b-r1":"جملة قصيرة."})
        self.assertIn(original,msg)
        self.assertIn("العربية",msg)
        self.assertIn("Hebrew (he)", msg)
        self.assertEqual(paper["meta"]["target"],"ar")
        self.assertEqual(paper["meta"]["title_zh"],"جملة قصيرة.")
        self.assertEqual(paper["blocks"][0]["web_runs"][0],
                         {"en":original,"id":"b-r1","zh":"جملة قصيرة."})

    def test_selection_and_web_prompts_obey_manual_and_block_specific_language(self):
        from easyread.translate import selection
        first = "משפט"
        paper = {"meta":{"source_type":"web","title_en":first,"source_lang":"fr"},
                 "blocks":[{"id":"b","type":"para","en":first,"page":1,"source_lang":"he",
                            "web_runs":[{"id":"b-r1","en":first}]}]}
        write_json_atomic(self.ws.root / "paper.json",paper)
        self.ws.patch_item({"source_lang":"de-AT"})
        msg, _ = self.run_page(1,"ar",{"b-r1":"جملة"})
        self.assertIn("German (de)", msg)
        with patch.object(selection, "_translate_cached", return_value=first) as run:
            selection.translate(self.ws, {"text":"جملة", "anchor":"b"})
            self.assertIn("equivalent in Hebrew",run.call_args.args[0])
            self.assertIn("reader of Arabic",run.call_args.args[0])
