# 多语阅读测试 / Multilingual reading tests

用合成文献验证语言选择、双向排版、PDF 搜索和引文复制。这里的试读脚本只使用临时文献库。测试不会调用翻译模型。

Use synthetic papers to check language selection, bidirectional layout, PDF search and copied quotations. The browser checks use temporary libraries and do not call a translation model.

- [中文试读指南](guide.md#global-language) · [Reading guide in English](guide.en.md#set-your-languages)
- [接口 / API](api.md) · [数据格式 / Stored data](data-format.md)
- [语言清单 / Language catalog](../easyread/web/languages.json)

## 试读 / Reading

1. 在文献库顶栏搜索 `ar`，切换到 العربية。搜 `zh` 或 `en` 可以切回来。原文语言、译文语言和界面语言分别设置。已有译文随文献保存。
2. 直接读有文字层的 PDF 时，导入选「只导入」。查找 `القراءة`，核对带附标的原文 `القِراءة`。检查英文引文、括号和时间，尝试双向选字、复制并对照原图。扫描件可能需要 OCR。
3. 用示例库的双语论文测试划线、笔记和切换原译顺序。要为新 PDF 整理段落或翻译，请先配置合适的模型。原文很重要时，建议先选「读原文」，核对后再补译。使用云端模型前请确认资料可以交给该服务处理。

Search for `ar` in the language menu to try Arabic and `en` to switch back. Import a PDF with **Import only** to read without a model. Search for `القراءة` and compare the selection with the printed `القِراءة`. Check English terms, dates and punctuation. Use a prepared bilingual article for highlighting and notes. Preparing or translating new paragraphs requires a model. When accuracy matters, use **Read original**, review the text, then translate. Verify what you are allowed to share before using a cloud service.

## 本地运行 / Local setup

以下 PowerShell 命令在一份独立的源码副本中执行。建议使用近期的 Python、Node.js 和已安装的 Microsoft Edge。测试用 Playwright 单独安装，不会改写应用的依赖锁文件。

Run these PowerShell commands in a separate checkout. Use a recent Python and Node.js with Microsoft Edge installed. Playwright is installed outside the application dependency tree.

```powershell
python -m venv .venv
$env:PYTHON = (Resolve-Path '.venv\Scripts\python.exe').Path
& $env:PYTHON -m pip install -e .
npm.cmd ci --ignore-scripts --no-audit --no-fund
node node_modules/electron/install.js
```

## 回归测试 / Regression checks

下面的命令把文献库放在工作目录的 `outputs` 下。PDF 测试使用人工构造的内容。它们不会打开私人文献。Windows 端字体测试的结果取决于当前安装的字体。

The following commands use a scratch library under `outputs`. The PDFs contain synthetic passages. Font results depend on the fonts installed on the test machine.

```powershell
$env:EASYREAD_HOME = Join-Path $PWD "outputs\test-home"
$env:EASYREAD_LIBRARY = Join-Path $env:EASYREAD_HOME "library"
$env:EASYREAD_LANG = "zh"
& $env:PYTHON -X utf8 scripts/i18n_check.py
& $env:PYTHON -X utf8 -m unittest discover -s tests -t .
node --test 'tests/web/test_*.cjs' 'tests/desktop/test_*.cjs'
Remove-Item Env:EASYREAD_LANG

npm.cmd install --prefix outputs/browser-tools --no-audit --no-fund playwright@1.63.0
$env:NODE_PATH = (Resolve-Path 'outputs\browser-tools\node_modules').Path
$env:BROWSER_CHANNEL = 'msedge'
$env:GLOBAL_LOCALES = 'all'
$env:GLOBAL_GUIDES = '1'
node tests/browser/global-reading.cjs
node tests/browser/global-lines.cjs
node tests/browser/global-fonts.cjs
node tests/browser/global-interactive.cjs
node tests/browser/global-pdf.cjs --offline
node tests/browser/global-search.cjs outputs/global-preview outputs/global-preview/search.json
```

默认的 132 页样例加上 `--offline` 后会生成 `global-text.html`。`global-search.cjs` 断网打开这份文件，对照 258 组去重的短查询，核对全文搜索、命中选区和复制。完整匹配可重接被排版分开的词，普通拖选保留物理换行。

Adding `--offline` builds `global-text.html` from the default 132-page corpus. The offline search test runs 258 distinct queries against the full document, checks the highlight and copies the match. Copying a complete standard match may rejoin a word split across lines. Ordinary drag selections retain line breaks.

额外两种 PDF 排版工具只用于测试。FPDF 样例使用 Windows 字体，其他系统可以设置 `GLOBAL_FONT_DIR` 指向具备相应字体的目录。测试需要 `pdfminer.six` 和支持对象可见性判断的 PDFium。缺少相应接口时，阅读器继续使用基本提取路径。

The extra PDF producers are test-only dependencies. For the FPDF samples, use Windows fonts or set `GLOBAL_FONT_DIR` to the appropriate font directory. The placement checks use pdfminer.six and a PDFium build with object visibility support. Older PDFium builds fall back to ordinary extraction.

```powershell
& $env:PYTHON -m pip install --target outputs/pdf-tools typst==0.15.2 fpdf2==2.9.0 uharfbuzz==0.57.0 fonttools==4.69.1
$env:PYTHONPATH = (Resolve-Path 'outputs\pdf-tools').Path
node tests/browser/global-pdf.cjs --typst
node tests/browser/global-pdf.cjs --fpdf
node tests/browser/global-pdf.cjs --challenge
Remove-Item Env:PYTHONPATH
```

| 样例 / Fixture | 页数 / Pages | 关注点 / Coverage |
| --- | ---: | --- |
| Edge | 132 | 118 种语言及文字变体、混排、跨行检索 / All catalog entries, mixed text and wrapped words |
| Typst | 35 | 标记、附标、重复双栏 / Tagged runs, diacritics and repeated columns |
| FPDF A | 42 | 无标记、逐字定位 / Untagged text with individual glyph positions |
| FPDF B | 46 | 时间、百分数、引用及错排反例 / Times, percentages, citations and a malformed page |

结果保存在 `outputs/global-preview` 及其 `typst`、`fpdf`、`challenge` 子目录。每个目录包含 `global-text.pdf` 和 `global-text.json`。测试保留打印前文本、导入、选字、问答附件和模拟剪贴板中的实际内容。比较先做 Unicode NFC 规范化，再合并连续空白。只有去掉空白才匹配的页面另作标记。FPDF B 第 45 页的引号和括号在生成的 PDF 原图中已经错位。测试记录这个已知差异，并要求其余页通过。扫描件识别、模型翻译质量与第三方阅读器的表现需要分别评估。

See `global-text.pdf` and `global-text.json` in `outputs/global-preview` and its `typst`, `fpdf` and `challenge` subdirectories. Tests preserve input, extracted text, selection, attachment text and simulated clipboard data. Comparison uses Unicode NFC and collapses consecutive whitespace. Matches requiring removal of whitespace are flagged separately. FPDF B page 45 has misplaced punctuation in the original page image. The test records that specific discrepancy and requires the other pages to pass. These checks do not assess OCR, translation quality or other PDF viewers.

## 桌面语言切换 / Desktop language switching

完成 `global-reading.cjs` 后运行。桌面回归使用项目的 Electron 入口和临时的应用数据目录，跳过系统协议注册。它会导入前面生成的阿语 PDF。若已生成 Typst 和 FPDF 样例，也会核对它们的文字层。

Run this after `global-reading.cjs`. The test starts the Electron entry point in an isolated profile without registering a protocol handler. It imports the generated Arabic PDF and, if present, the Typst and FPDF samples.

```powershell
node tests/browser/global-desktop.cjs
```

若要用浏览器手动试读，在 `outputs/global-preview` 中打开 `en-ar.html`、`ar-en.html` 或 `atlas.html`。在阿语界面切换左右排列，排在前面的语言应显示在右侧。缩小窗口可切换回上下排列，放宽后会恢复分栏。

Open `en-ar.html`, `ar-en.html` or `atlas.html` in `outputs/global-preview` to read offline. In the Arabic interface, the first language appears in the right column. Narrowing the window stacks the pair. Widening it restores the chosen columns.

## 增加语言 / Adding a locale

阅读指南使用 [reading-help.json](../easyread/web/reading-help.json)。每个语种有五条操作提示、一条 HTML 分享提醒和五组对照词。完整界面的对照词可以从现有字典同步。只有阅读支持的语言需要单独核对这 66 个词及分享提醒。加入新语种后请更新相应的目录数量测试。

Each entry has five short instructions, an HTML sharing notice and 66 terms in five groups. Use the following commands after editing an interface dictionary. Review the entries for languages without a full UI separately. The guide tests measure the menus and dual captions at 360 pixels. The multiline test opens the exported atlas at widths of 404 and 320 pixels.

```powershell
& $env:PYTHON -X utf8 scripts/i18n_check.py --sync-guides
& $env:PYTHON -X utf8 scripts/i18n_check.py
```

检索近似匹配与复制分开检查。马拉雅拉姆语旧式连字参见 [Unicode 17 第 12 章 12.9 节](https://www.unicode.org/versions/Unicode17.0.0/core-spec/chapter-12/)。阿姆哈拉语的近似匹配只处理 `ሠ` 和 `ሰ` 对应的七种基本形式，参考 [LREC 2018 关于阿姆哈拉语拼写的研究](https://aclanthology.org/L18-1651.pdf#page=2)。请在检索结果上核对引文。显示与复制保留原文。

- 将规范化代码、自称、英文名和中文名加入 `easyread/web/languages.json`。从右向左的文字同时加入 `rtl`。界面语言还需加入 `ui`。翻译目标和界面是两个独立的集合。
- 界面词条在 `easyread/web/i18n`。中文键、占位符、快捷键、HTML 和专有名称保持不变。同步检查 `answer-templates.json` 和 `translation-styles.json`。
- 保留旧数据字段 `en` 和 `zh` 的含义，分别表示原文和译文。新增语言需补充分词、检索、页面提取、划线、粘贴、语音选择和导出测试。使用真实文献前先用合成数据复核。

Register the language in the shared catalog. Add its UI dictionary and review the answer templates and translation styles. Keep placeholders, shortcuts and markup intact. Preserve the original and translation fields in saved papers. Add synthetic passages and test both the layout and the text copied from it. Have a native speaker review new terminology, especially decisions about sending content, deletion and recovery.
