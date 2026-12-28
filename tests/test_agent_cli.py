"""Contract tests for the versioned agent CLI. All workspaces and settings are disposable."""
import io
import json
import os
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfWriter

PID = 'abc123456789'
SECRET = 'PRIVATE-NOTE-AND-KEY'
TITLE = 'AI 论文总结'
URL = 'http://127.0.0.1:18765'


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(compact(data), encoding='utf-8')


def pdf(width=100):
    writer = PdfWriter()
    writer.add_blank_page(width, 100)
    stream = io.BytesIO()
    writer.write(stream)
    return stream.getvalue()


class Sandbox(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.start(patch('sys.stdout', io.TextIOWrapper(io.BytesIO(), encoding='utf-8')))
        self.lib = self.home / 'library'
        self.ws = self.lib / PID
        self.source = self.home / '双语 论文.pdf'
        self.source.write_bytes(pdf())
        self.start(patch.dict(os.environ, EASYREAD_HOME=str(self.home), EASYREAD_LIBRARY=str(self.lib)))
        from easyread.app import cli, config
        self.cli = cli
        self.info = self.home / '.server.json'
        self.settings = self.home / 'config.json'
        self.start(patch.multiple(config, HOME=self.home, CONFIG_PATH=self.settings, SERVER_INFO=self.info))
        save(self.settings, {'engine': 'none', 'openai': {'api_key': SECRET}})
        self.http = self.start(patch('urllib.request.urlopen', side_effect=AssertionError('unexpected HTTP')))
        self.fetch = self.start(patch('easyread.pdf.sources.fetch', side_effect=AssertionError('unexpected source')))
        self.start(patch('easyread.pdf.sources.enrich', return_value={}))
        self.render = self.start(patch('easyread.pdf.pdfwork.prepare', return_value=[{'n': 1}]))
        self.start(patch('easyread.engines.engines.run', side_effect=AssertionError('unexpected model')))
        self.translate = self.start(patch('easyread.translate.translate.translate_pages', return_value={}))
        self.after = self.start(patch('easyread.chat.category_suggestions.after_translation'))
        self.paper = {'meta': {'title_en': 'Original', 'pages': [{'n': 1}, {'n': 2}]},
                      'translation': {'done_pages': [1]}, 'blocks': [{'type': 'para', 'id': 'p', 'page': 1, 'en': 'Hi'}]}

    def start(self, mock):
        self.addCleanup(mock.stop)
        return mock.start()

    def seed(self):
        save(self.ws / 'paper.json', self.paper)
        save(self.ws / 'reader.json', {'notes': {'n': {'id': 'n', 'body': SECRET}}})
        save(self.ws / 'item.json', {'tags': [SECRET]})
        save(self.ws / 'discussion.json', {'entries': [{'id': 'old', 'kind': 'qa', 'title': TITLE, 'body': SECRET}]})

class Legacy(Sandbox):
    def test_default_and_worker(self):
        with patch.object(self.cli, 'cmd_serve') as serve, patch('easyread.pdf.prepare_worker.main', return_value=73) as worker:
            self.cli.main([])
            self.assertTrue(serve.call_args.args[0].open)
            with self.assertRaises(SystemExit) as exit_code:
                self.cli.main(['--pdf-prepare-worker', 'x'])
            self.assertEqual(exit_code.exception.code, 73)
            worker.assert_called_once_with(['x'])
            serve.assert_called_once()

    def test_import_messages_and_translation_policy(self):
        self.seed()
        with patch.object(self.cli, 'cmd_translate') as translate, patch.object(self.cli, 'out') as out:
            args = Namespace(source=str(self.source), no_translate=True)
            self.cli.cmd_import(args)
            pid = next(p.name for p in self.lib.iterdir() if p.name != PID)
            out.assert_called_once_with(f'已导入：{pid}（{self.lib / pid}）')
            self.render.assert_called_once_with(self.lib / pid)
            args.no_translate = False
            self.cli.cmd_import(args)
            out.assert_called_with(f'已在库里：{pid}')
            translate.assert_not_called()
            self.source.write_bytes(pdf(110))
            self.cli.cmd_import(args)
            added = [p.name for p in self.lib.iterdir() if p.name not in (PID, pid)]
            self.assertEqual(len(added), 1)
            translate.assert_called_once_with(Namespace(id=added[0], pages=None))

    def test_list_status_and_discuss(self):
        self.seed()
        self.paper['translation']['gaps_checked'] = True
        save(self.ws / 'paper.json', self.paper)
        with patch.object(self.cli, 'out') as out:
            self.cli.cmd_list(None)
            self.assertIn(f'{PID}  Original', out.call_args.args[0])
            self.cli.cmd_status(Namespace(id=PID[:5]))
            self.assertIn(f'目录：{self.ws}', [c.args[0] for c in out.call_args_list])
            save(self.home / 'message', {'body': 'old'})
            self.cli.cmd_discuss(Namespace(id=PID, delete=None, from_file=self.home / 'message'))
            out.assert_called_with('讨论：新增 1 条，更新 0 条。页面几秒内自动出现。')
            with self.assertRaisesRegex(SystemExit, '找不到唯一的论文'):
                self.cli.find('missing')

    def test_missing_legacy_arguments(self):
        for args in (['discuss', PID], ['list', '--bad'], ['import']):
            with self.subTest(args=args), patch('sys.stderr', io.StringIO()), self.assertRaises(SystemExit) as error:
                self.cli.main(args)
            self.assertEqual(error.exception.code, 2)

    def test_old_translate_fallback(self):
        self.seed()
        self.translate.return_value = {2: 'fail'}
        with patch.object(self.cli, 'running_server', return_value=URL), patch.object(self.cli, 'out') as out:
            self.http.side_effect = OSError()
            self.cli.cmd_translate(Namespace(id=PID[:4], pages='2'))
            self.assertIn('没译成功的页：[2]', out.call_args.args[0])
            self.assertEqual(self.translate.call_args.args[2], [2])
            self.after.assert_called_once()
