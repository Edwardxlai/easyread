"""界面文字对账：检查静态键和各语言包的变量、标签、快捷键。

    python scripts/i18n_check.py            # 列出问题，有问题时退出码 1
    python scripts/i18n_check.py --missing  # 只输出缺英文的词条（JSON，补翻译时用）
    python scripts/i18n_check.py --missing ko  # 只输出还没有韩文的词条；也可以写 zh-Hant
    python scripts/i18n_check.py --audit   # 另列出数字变化，供人工复查本地化的数字写法
    python scripts/i18n_check.py --sync-guides  # 从完整界面词典更新阅读指南中的对照表

规则：前端界面文字写 PR.t("中文")，后端会显示到界面上的写 tr("中文")。
确实不该翻译的中文（匹配后端输出的正则、给模型的提示词……）在那一行末尾写注释 i18n-ok。
"""
from __future__ import annotations

import ast
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "easyread" / "web"
EN = WEB / "i18n" / "en.json"
CJK = re.compile("[、-〿一-鿿！-～]")  # 汉字和全角标点

# 后端里只检查会显示到界面上的模块；cli（命令行）、prompts*（给模型的提示词）不翻
PY_SKIP = {"cli.py", "prompts.py", "prompts_en.py", "front_context.py", "i18n.py", "log.py", "__main__.py"}

_JS_STR = r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|`(?:[^`\\]|\\.)*`'
_PY_STR = r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\''


def _unquote(lit: str) -> str:
    body = lit[1:-1]
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m[1], m[1]), body)


def _strip_js_comments(src: str) -> str:
    out, i, n = [], 0, len(src)
    while i < n:
        c = src[i]
        if c in "\"'`":
            m = re.compile(_JS_STR, re.S).match(src, i)
            if m:
                out.append(m[0]); i = m.end(); continue
        if src.startswith("//", i):
            j = src.find("\n", i)
            j = n if j < 0 else j
            out.append(" " * (j - i)); i = j; continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append(re.sub(r"[^\n]", " ", src[i:j])); i = j; continue
        out.append(c); i += 1
    return "".join(out)


def scan_js(path: Path, keys: set, raw: list):
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    code = _strip_js_comments(text)
    for m in re.finditer(_JS_STR, code, re.S):
        lit = m[0]
        if not CJK.search(lit):
            continue
        line_no = code.count("\n", 0, m.start()) + 1
        if "i18n-ok" in lines[line_no - 1]:
            continue
        before = code[max(0, m.start() - 6):m.start()]
        if re.search(r"\bt\(\s*$", before) and not lit.startswith("`"):
            keys.add(_unquote(lit))
        else:
            raw.append(f"{path.relative_to(ROOT)}:{line_no}: {lit[:70]}")


def scan_py(path: Path, keys: set, raw: list):
    lines = path.read_text(encoding="utf-8").splitlines()
    in_doc = False
    for no, line in enumerate(lines, 1):
        s = line.strip()
        if s.count('"""') % 2 == 1:
            in_doc = not in_doc
            continue
        if in_doc or s.startswith("#") or s.startswith('"""') or "i18n-ok" in line:
            continue
        code = line.split("  #")[0]
        for m in re.finditer(r"(f?)(" + _PY_STR + ")", code):
            lit = m[2]
            if not CJK.search(lit):
                continue
            if re.search(r"\btr\(\s*$", code[:m.start()]) and not m[1]:
                keys.add(_unquote(lit))
            elif not re.search(r"\blog\.\w+\(\s*$", code[:m.start()]):  # 日志给人排查用，不翻
                raw.append(f"{path.relative_to(ROOT)}:{no}: {m[0][:70]}")


class _Html(HTMLParser):
    ATTRS = {"placeholder", "title", "aria-label", "alt"}

    def __init__(self):
        super().__init__()
        self.found, self._skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        for k, v in attrs:
            if k in self.ATTRS and v and CJK.search(v):
                self.found.append(v.strip())

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip and CJK.search(data):
            self.found.append(data.strip())


def collect():
    keys, raw = set(), []
    for path in sorted((WEB / "js").rglob("*.js")):
        if path.name != "i18n.js":
            scan_js(path, keys, raw)
    for path in sorted(WEB.glob("*.html")):
        parser = _Html()
        parser.feed(path.read_text(encoding="utf-8"))
        keys.update(parser.found)
    for path in sorted((ROOT / "easyread").rglob("*.py")):
        if path.parent == ROOT / "easyread" and path.name not in PY_SKIP:
            scan_py(path, keys, raw)
        # Literal tr() calls can be nested in an f-string or spread across lines.
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            name = getattr(node.func, "attr", getattr(node.func, "id", None))
            arg = node.args[0]
            if name == "tr" and isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                keys.add(arg.value)
    return keys, raw


def check_locales(en: dict[str, str], *, audit: bool = False) -> list[str]:
    """Compare with the source catalog. Translations can change variable order."""
    issues = []
    catalog = json.loads((WEB / "languages.json").read_text(encoding="utf-8"))
    tokens = re.compile(r"\{\w+\}|<kbd>[^<]*</kbd>|<[^>]*>|&#10;|\*\*|\$")
    # These are filenames, protocol endpoints and IDs printed in instructions.
    # Readers must be able to copy the literal value, including punctuation.
    literals = re.compile(
        r"(?:reader|paper|discussion)\.json|127\.0\.0\.1:11434|doi\.org|2411\.00640|"
        r"10\.18653/v1/N19-1423|GLM-4\.7-Flash|GLM-4\.6V-Flash|Chat Completions|/v1|/images/edits|Ctrl\+Enter|"
        r"ollama pull qwen3\.5:9b|easyread merge|GB/T 7714|"
        r"UTF-8|UTF-16|BOM|Responses|JavaScript|start\.cmd|\./start\.sh|git pull|pip install -U easyread|"
        r"Zotero RDF|\.rdf|DOI|arXiv|LaTeX|BibTeX|Overleaf|Notion|Obsidian|Markdown|"
        r"Claude Code|Claude|Codex|OpenAI|ChatGPT|GPT|DeepSeek|Ollama|Chrome|"
        r"table\.head|table\.\{field\}|zotero\.sqlite|(?:qoder|zcode)\.extra_args|EASYREAD_BABELDOC_PYTHON|"
        r"deepseek-flash|:free|provider/model|opencode models|OpenCode|Qoder CN|ZCode|Hugging Face Space|"
        r"restore / purge / empty|review / revise / draft|ste100|xray|"
        r"HTTP(?:S)?|Ctrl\+[VF]|Shift\+Enter|Ctrl/⌘|F2|PNG|JPEG|WebP"
    )
    # These words name API properties in validation errors. In ordinary
    # sentences, e.g. "the body text", the same words must be translatable.
    property_name = re.compile(r"^(action|body|kind|mode|ops|ids) ")
    digits = re.compile(r"\d+")
    invalid = re.compile(r"\ufffd|\bX4\dX\b|\b730\d{2}\b|[\u202a-\u202e]|&\s*#(?!10;)|\b(\w{2,})\s+\1\s+\1\b")
    # These controls appear beside each other. A syntactically valid dictionary
    # can still leave readers with two identical buttons for opposite actions.
    distinct = (
        ("缩小 PDF", "放大 PDF"),
        ("上一段", "下一段"),
        ("上一页（[）", "下一页（]）"),
        ("原页上一页", "原页下一页"),
        ("上一条笔记", "下一条笔记"),
        ("上一个结果", "下一个结果"),
        ("上一条", "下一条"),
        ("图 {n}", "表 {n}"),
        ("缩小思维导图", "放大思维导图"),
        ("隐藏思维导图", "显示思维导图"),
        ("在侧栏显示", "在侧栏隐藏"),
        ("展开全文", "收起全文"),
        ("{n} 篇已加星标", "{n} 篇已取消星标"),
        ("绿色高亮", "蓝色高亮", "红色高亮", "紫色高亮", "黄色高亮"),
        ("红", "绿", "蓝", "黄"),
        ("已恢复 {n} 篇", "已停止 {n} 篇"),
        ("简明回答", "精读", "标准回答"),
        ("从", "到"),
        ("标题 1", "标题 2", "标题 3", "标题 4", "标题 5", "标题 6"),
        ("缩小图片", "放大图片"),
        ("显示原文", "显示译文"),
        ("查看原图", "查看译图"),
        ("上下排列", "左右排列"),
        ("直接编辑", "Markdown 源码"),
        ("复制原文", "复制译文"),
        ("左侧", "右侧"),
        ("浅色", "深色"),
        ("保存", "取消"),
        ("原文", "翻译", "双语"),
        ("笔记", "划线"),
        ("翻译成", "读原文"),
        ("加星标", "取消星标"),
        ("取消置顶", "置顶"),
        ("撤销", "重做"),
        ("界面语言", "译文语言", "原文语言", "发音语言"),
        ("正在打开 EasyRead", "正在准备文献库，请稍候…"),
        ("回到文献库", "重新打开标签页"),
        ("删除", "取消"),
        ("移到回收站", "彻底删除", "清空回收站", "取消"),
        ("翻译成", "读原文", "只导入"),
    )
    # A reader choosing the model-free path must find exactly the button
    # named in the hint. Do not let changes to the labels drift from the UI.
    named_actions = (
        ("读原文会使用模型整理段落、公式和表格。如果只看 PDF，可选“只导入”。", "只导入"),
        ("原文已是所需语言时，选择“读原文”可节省用量。", "读原文"),
    )
    for lang in catalog["ui"]:
        if lang == "zh":
            continue
        file = EN.parent / f"{lang}.json"
        if not file.is_file():
            issues.append(f"{lang}: missing file")
            continue
        pairs = json.loads(file.read_text(encoding="utf-8"), object_pairs_hook=list)
        d = dict(pairs)
        if len(d) != len(pairs):
            issues.append(f"{lang}: duplicate keys")
        for hint, action in named_actions:
            if d.get(action) and d[action] not in d.get(hint, ""):
                issues.append(f"{lang}: label {d[action]!r} not found in the hint for {action}")
        for group in distinct:
            labels = [d.get(k) for k in group if k in en]
            if all(isinstance(s, str) for s in labels) and len(set(s.strip().casefold() for s in labels)) < len(labels):
                issues.append(f"{lang}: indistinguishable controls {group!r}")
        for k in sorted(d.keys() - en.keys()):
            issues.append(f"{lang}: extra key {k!r}")
        for k, source in en.items():
            v = d.get(k)
            if not isinstance(v, str) or not v.strip():
                issues.append(f"{lang}: missing {k!r}")
                continue
            if (sorted(tokens.findall(source)) != sorted(tokens.findall(v))
                    or source.count("<") != v.count("<") or source.count(">") != v.count(">")
                    or invalid.search(v)):
                issues.append(f"{lang}: check placeholders/formatting {k!r} -> {v!r}")
            required = set(literals.findall(source))
            if prop := property_name.match(k):
                required.add(prop[1])
            if "ste100" in required:
                required.add("standard")
            for literal in sorted(required):
                if literal not in v:
                    issues.append(f"{lang}: missing literal {literal!r} in {k!r}")
            if audit and sorted(digits.findall(source)) != sorted(digits.findall(v)):
                print(f"{lang}: review numbers {source!r} -> {v!r}")
    return issues


def check_reading_help(*, sync=False):
    """Ensure the guide quotes exactly what the active interface displays."""
    catalog = json.loads((WEB / "languages.json").read_text(encoding="utf-8"))
    file = WEB / "reading-help.json"
    guides = json.loads(file.read_text(encoding="utf-8"))
    issues = []
    reference = guides.get("zh", {}).get("labels", {})
    if set(guides) != set(catalog["languages"]):
        issues.append("Reading guides do not cover the language catalog")
    sizes = {"source": 13, "search": 10, "annotate": 16, "target": 14, "share": 13}
    sections = set(sizes)
    if set(reference) != sections or len({v for group in reference.values() for v in group}) != sum(sizes.values()):
        issues.append("Expected five sections and 66 unique UI terms in reading-help.json")
    invalid = re.compile(r"[\x00-\x1f<>\u202a-\u202e\ufffd]")

    def valid(value):
        return isinstance(value, str) and bool(value.strip()) and not invalid.search(value)

    for code, guide in guides.items():
        if not valid(guide.get("htmlExport")) or "HTML" not in guide["htmlExport"]:
            issues.append(f"{code}: check offline HTML sharing notice")
        if not all(valid(guide.get(k)) for k in sections) or guide.get("search", "").count("Ctrl+F") != 1:
            issues.append(f"{code}: invalid guide or shortcut")
        labels = guide.get("labels", {})
        if code in catalog["ui"] and code != "zh":
            dic = json.loads((EN.parent / f"{code}.json").read_text(encoding="utf-8"))
            expected = {k: [dic.get(v) for v in values] for k, values in reference.items()}
            if sync:
                guide["labels"] = labels = expected
            elif labels != expected:
                issues.append(f"{code}: run scripts/i18n_check.py --sync-guides to refresh the menu labels")
        for key in sections:
            terms = labels.get(key)
            if not isinstance(terms, list) or len(terms) != sizes[key] or not all(map(valid, terms)):
                issues.append(f"{code}: check guide terms for {key}")
    if sync and not issues:
        file.write_text(json.dumps(guides, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",newline="\n")
    return issues


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    keys, raw = collect()
    en = json.loads(EN.read_text(encoding="utf-8"))
    missing = sorted(k for k in keys if not en.get(k))
    if "--missing" in sys.argv:
        locale = sys.argv[sys.argv.index("--missing") + 1:][:1]
        if locale:  # 其他语言的词典按英文词典对账
            have = json.loads((EN.parent / f"{locale[0]}.json").read_text(encoding="utf-8"))
            missing = [k for k in en if not have.get(k)]
        print(json.dumps(missing, ensure_ascii=False, indent=1))
        return
    issues = check_locales(en, audit="--audit" in sys.argv)
    if not (raw or missing or issues):
        issues.extend(check_reading_help(sync="--sync-guides" in sys.argv))
    for line in raw:
        print("没套 PR.t / tr：", line)
    for k in missing:
        print("缺英文：", k)
    for issue in issues:
        print(issue)
    # Other dictionary keys can be selected dynamically at runtime.
    print(f"词条 {len(en)}，静态引用 {len(keys)}，缺英文 {len(missing)}，没套的中文 {len(raw)}，语言包问题 {len(issues)}")
    sys.exit(1 if raw or missing or issues else 0)


if __name__ == "__main__":
    main()
