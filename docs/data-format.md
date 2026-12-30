# 数据格式

## paper.json

```json
{
  "schema": 2,
  "meta": {
    "title_zh": "给评测加上误差条：语言模型评测的统计学方法",
    "short_zh": "给评测加上误差条",
    "title_en": "Adding Error Bars to Evals: ...",
    "source_lang": "en", "target": "zh",
    "authors": "Evan Miller", "affiliation": "Anthropic",
    "date": "2024 年 11 月 4 日", "arxiv": "arXiv:2411.00640v1 [stat.AP]",
    "pdf": "source.pdf", "source_sha256": "…", "pages": [{"n": 1, "w": 612, "h": 792, "img": "pages/page-001.webp"}]
  },
  "translation": { "scope": "全文", "done_pages": [1, 2, 3], "note": "参考文献保留原文" },
  "glossary": [{ "en": "standard error", "zh": "标准误", "note": "可选" }],
  "references": [{ "id": "1", "text": "原文条目", "page": 12 }],
  "blocks": [ … ]
}
```

`translation.en_pages`：用“只读原文”整理过、还没翻译的页（这些页的块只有 `en`，没有 `zh`；页面直接排英文）。翻译它们时就地补 `zh`，块 id 不变，补齐的页从 `en_pages` 去掉。`done_pages` 包含这些页。

`meta.pages`、`page_count`、`source_sha256`、`pdf` 由导入时写，不要手改。文献库页里改的标题、作者等存在 `item.json` 的 `meta_override`，不改 paper.json。

网页文章使用 `meta.source_type = "web"`。`meta.url` 保存导入链接，可选的 `meta.live_url` 保存交互阅读加载的最终网页地址。`meta.interactive = true` 表示使用交互模式导入或在导入时检测到了网页控件。旧条目没有 `live_url` 时，桌面阅读器用 `meta.url` 打开公开 HTTPS 网页。交互阅读和快照共用正文块中的 `web_runs` 译文。可选的 `paper.web_visible[target]` 保存补译的画面文字，由原文映射到译文。桌面版的离线交互资源按文章保存在 Electron 用户目录的 `OfflineWeb`，文件清单记录原 URL、响应头和内容哈希。

`references` 的 `id` 通常是论文的引用键：编号式列表是编号（`"13"`），作者-年份式是用连字符连接的姓和年份（如 `Jimenez-2024`、`Chen-Jiang-2025`、`Chen-2026a`），字母标签式是标签（`JYW+24`）。缺少引用键时按条目内容生成 ID。同一键有不同条目时，每条保留独立 ID，原键写在 `cite_key` 中，正文不跳转到有歧义的目标。`page` 是翻译时这条所在那批的第一页，条目按它排序。参考文献表仅显示编号式、字母标签式的原标签。

### 语言与文字方向

`meta.source_lang` 是文献原文语言，可缺省。`meta.target` 是这篇文献的译文语言。两者都使用 [语言表](../easyread/web/languages.json) 中的代码。`item.json` 的 `meta_override.source_lang` 能修正默认原文语言。带 `source_lang` 的块优先使用块自己的值，适用于多语言网页。没有标记时，阅读器依文字系统判断方向，不能可靠地区分所有使用相同文字的语言。

为保持旧文献、批注和插件兼容，`en`、`title_en`、`caption_en`、`image_en` 保存原文，`zh`、`title_zh`、`caption_zh`、`image_zh` 保存译文。例如阿拉伯语原文与法语译文的 `source_lang` 为 `ar`，`target` 为 `fr`。不要按字段名判断自然语言。正文保持 Unicode 逻辑顺序。排版方向和搜索时对可选元音符号的处理不改动原文、块 ID、选区偏移或 PDF 坐标。

导入对话框的原文语言仅在本批新文献上写入 `meta_override.source_lang`。关闭并重新打开导入对话框时恢复自动识别。并发保存阅读设置和界面偏好时，按配置目录串行合并，保留各自修改的字段。

离线 HTML 将 [阅读指南](../easyread/web/reading-help.json) 随语言表一起内嵌。指南里的语言选择只在当前页面内有效。每种语言包含五条提示与五组常用界面用语，各组的同一位置对应同一个操作。这些短语不参与模型提示、正文翻译或语言识别。

第一次翻译会保存目标语言。未标注的早期中文译文继续按 `zh` 处理。网页的 `web_runs` 保留原有 ID，动态页面文本 `web_visible` 按目标语言分组。离线 HTML 内嵌导出时的界面字典与语言表。EPUB 的 `dc:language` 和翻页方向取自译文，只有原文时取自原文。段落按各自内容标记 `lang`、`xml:lang` 和 `dir`。

未整理的 PDF 原页在离线 HTML 中可附带 `pdf_chars`，按页码保存可选文字与页面归一化坐标。只为导出中包含原图、原文件校验值与导入时一致且字形数不超过 100,000 的未处理页生成。原图、页码和可复制的逻辑顺序不变，搜索标记仅保留在浏览器里。这个字段不写入 `paper.json` 或 `reader.json`。

新导入时，原页文本、选区和问答 PDF 附件共用 `pdfwork.read_page_text`。PDFium 提供字形、可见范围和坐标。对包含标记的水平文本，会利用 `ActualText` 和 `ReversedChars` 还原连字及书写顺序。对带标记的 Typst 文件或设为 `R2L` 的文件，还可通过 pdfminer.six 复核字符位置，避免重复附标。未带标记且逐字形定位的横排 PDF 也会检查绘制顺序。只有可见性、相邻字形的间距和字符总数等检查都通过后，才会采用恢复后的顺序。遇到旋转、裁剪、无法确认的字符差异等情况会跳过这一步。服务端选区缓存 `select-v2-*.stamp` 包含 `bidi5` 版本号，旧版文献库的 `page-*.txt` 不会因打开论文或搜索而重新抽取。

### 块

每块必须有唯一 `id`（后续讨论、笔记都锚在它上面，定下后不要改）、`type`、`page`（这块在原 PDF 从哪页开始）。

| type | 字段 | 说明 |
|---|---|---|
| `heading` | `level`(1/2)、`num`、`zh`、`en`、`appendix` | 章节标题。`num` 如 "2.1"、"A"；附录的标题加 `"appendix": true` |
| `para` | `zh`、`en`、`role`、`num`、`cont` | 段落。`role: "abstract"` 用摘要样式；`role: "footnote"` 是脚注，`role: "listing"`/`"algorithm"` 是带编号的代码清单/算法，`num` 是它们的原编号；`cont: true` 表示接着公式的半句（如 “其中 …”） |
| `list` | `ordered`、`items: [{zh, en}]` | 列表 |
| `math` | `tex`、`tag` | 行间公式。`tag` 是原文编号（"1"），无编号不写。多行用 `aligned` / `gathered` |
| `table` | `num`、`head: [[…]]`、`rows: [[…]]`、`align`、`caption_zh`、`caption_en`、`caption_pos` | 表格。单元格支持行内标记，`\n` 换行（第二行括号内容自动变灰，适合“均值\n(标准误)”）。第一列行标签每层缩进用两个前导空格。`align` 如 "lrrr" |
| `figure` | `num`、`src`、`box`、`image_en`、`image_zh`、`caption_zh`、`caption_en` | 图。`src` 是论文目录下的图片（如 `figures/crop-4-….webp`），留空时页面显示“图见原文第 N 页”。`box`、`image_*` 见下文“图：裁图和图内文字” |
| `references` | `zh`、`en` | 放参考文献列表的位置（内容取 `references`） |
| `note` | `zh` | 正文流里的“阅读批注（非原文）”。尽量不用，解释放 discussion.json |

可选 `box: [x0, y0, x1, y1]`（按页宽高归一化）手工指定原页高亮区域，覆盖自动定位。

图块可额外带 `translated_image: {src, source, target, image_en, image_zh}`，由译图步骤写入。`src` 指向原图换字生成的 SVG 或 AI 生图生成的 WebP。SVG 记录额外包含 `labels`（原文到译文的映射）和 `regions`（原文与归一化矩形），用于高清渲染和悬停查看原文。`source` 是原图路径；其余字段记录生成时的目标语言及图内文字。原图仍保存在块的 `src`，文字译文仍在块的 `image_zh`。生成时优先采用 `reader.json` 中的文字修订作为参考，不改写修订或原稿。只有记录与当前原图、语言及有效文字一致时，阅读页才显示译图；否则显示原图和文字译文。可用译图与原图沿用正文的单语／双语选择和双语顺序，不再展示图内文字译文；图注仍按正文设置显示。图片加载失败时恢复原图和文字兜底。生成失败不改变页面的翻译完成状态，失败原因写入 `job.log`。取消后不采用迟到结果，不自动重发图片请求。重新裁图或修改文字后，已有译图文件保留，但不再显示；可单独重新生成译图。

`config.json` 的 `figure_images.enabled` 控制整篇自动译图。单张和整篇都优先使用 PDF 图中文字与已校订的译文。缺失的标签由正文模型翻译，同一次调用判断标签是否完整。没有文字层、模型明确判定文字不完整或译文放不下时才使用生图服务。整篇自动翻译跳过没有可读文字的图片。失败、无效回复和取消不会触发生图。生图服务 `provider` 默认为 `codex`，通过独立的 `codex exec` 调用内置生图，强制 ChatGPT 登录、忽略用户 API 配置，并移除子进程中的 API Key 环境变量。该步骤与仅返回文字的翻译调用分开；在临时目录接收并验证图片后，再由翻译流程写回文献库。`provider: "api"` 仅在用户主动选择图片 API 时使用，不作为 Codex 失败后的自动退路。

`POST /api/p/<id>/figure-images` 创建只处理图片的任务，整篇补图和重试要求 `figure_images.enabled` 已开启。默认仅提供文字译文时，可用 `once: true`、明确的 `method` 和单个块 ID 发起一次译图。任务记录 `figure_once`，排队和执行时都检查图中文字开关与服务，临时请求不会写入偏好。阅读页从 `state/versions` 读取 `figure_images_enabled` 和 `figure_text_enabled` 控制操作入口，设置保存后立即更新，其他标签页通过轮询同步；已有译图的展示不受此开关影响。省略 `ids` 时选取当前论文所有已有原图的图块；`ids: [块id, …]` 指定单张或多张图片，`force: true` 强制重做已有有效译图。任务沿用论文队列、互斥和取消功能，`job.type` 为 `figure-images`，`figure_ids` 保存选定范围，`image_failed` 按块 ID 记录失败原因，`done/total` 单位为张。本文入口默认补齐，单图入口默认强制重做。已在执行的译图任务遇到服务重启时标记中断，保留已保存的结果，等待用户手动补齐，避免未知远端结果被自动重复调用；尚未开始的排队任务可继续。

浮动体（表、图）放在正文第一次提到它的段落之后，`page` 仍写它实际所在页。

新增一批块（`easyread blocks ID --from 批次.json --done 4-6`）时可带 `"_after": "某块id"` 指定插入位置，否则追加到末尾；同 id 的块整块替换。

### 行内标记（zh、en、单元格、讨论正文通用）

- `$...$` 行内公式（KaTeX）；字面美元符写 `\$`
- `**粗体**`、`*斜体*`、`` `代码` ``
- `[7]`、`[2, 5]`、`[VSP+17]` 自动链到对应的参考文献；可唯一对应首位作者与年份时，`Smith et al., 2020` 也能跳转。条目缺失或对应不明确时保留原文。
- `[文字](#cite:键)`：作者-年份式、字母标签式的文献引用，由翻译的模型按原文写，键和参考文献条目的 `id` 同一个写法，例如 `[Jimenez 等人（2024）](#cite:Jimenez-2024)`。比对时不看大小写、标点和重音；对不上时按“第一作者-年份”找，只有一条才链。找不到只显示文字
- `[文字](#类型:编号)`：指向本文图、表、公式、章节、附录、算法、代码清单的链接，由翻译的模型按原文写在 en 和译文里，例如 `[图 3](#fig:3)`、`第 [2.1](#sec:2.1) 节`、`式 [(4)](#eq:4)`、`[附录 C.1](#sec:C.1)`、`[代码清单 3](#lst:3)`。类型 `fig`/`tab`/`eq`/`sec`/`alg`/`lst` 分别对到 `num` 相同的图、表、标题（含附录），`tag` 相同的公式，`role` 为 `algorithm`/`listing` 且 `num` 相同的 para 块；找不到目标（比如还没翻译到）只显示文字。带链接的 PDF 在给模型的材料里把链接标成 `[文字](#)`，提示这里是引用。问 AI 的回答也这样写
- `[^13]`、`[^*]`、`[^†]`：脚注标记（数字或符号，`∗` 当 `*`），链到同页 `role: "footnote"`、`num` 相同的块
- 讨论正文里空行分段；单独一段 `$$...$$` 是行间公式

JSON 里 TeX 的反斜杠要写两个（`\\frac`）。`\f` `\b` `\t` `\n` `\r` 开头的命令（`\frac`、`\bar`、`\text`、`\nu`、`\right`）写错会被 JSON 悄悄吃掉，`paper.py check` 会报“含控制字符”。

## discussion.json

```json
{ "schema": 2, "entries": [
  { "id": "d001-ab12c", "anchor": "s2-1-p4", "quote": "对它（即“真实”的平均评测分数）进行推断",
    "kind": "check", "title": "原句漏了一个符号", "body": "…", "at": "…" }
]}
```

| 字段 | 说明 |
|---|---|
| `anchor` | 块 id；不写表示整篇（显示在题头旁） |
| `quote` | 可选，锚点块**译文**里的一段原话（纯文字，不能含 `$` 公式），页面会给它加下划线 |
| `kind` | `explain` 解释 / `qa` 问答 / `insight` 感悟 / `reply` 回复用户问题 / `check` 原文核对提示 |
| `title`、`q`、`body` | 标题、问题（问答用）、正文（必填，支持行内标记） |
| `reply_to` | 回复用户笔记时填笔记 id（`easyread status` 里能看到），锚点自动跟随那条笔记 |

用 `easyread discuss ID --from 文件.json` 追加（数组或单个对象）；带已有 `id` 是修改；`--delete ID` 删除。`id`、`at` 不写会自动生成。

## reader.json（只读）

```json
{ "rev": 12,
  "edits": { "s1-p3": { "zh": "用户版本", "base": "改时译者稿的哈希", "at": "…" },
             "tab1#caption": { … }, "s1-recs#2": { … } },
  "notes": { "n…": { "id": "n…", "anchor": "s1-p2", "key": "s1-p2", "quote": "…", "prefix": "…", "suffix": "…",
                    "kind": "note | question | highlight", "color": "yellow | green | blue | pink",
                    "body": "…", "created": "…", "updated": "…", "deleted": false } },
  "paper_note": { "body": "整篇的论文笔记", "at": "…" },
  "progress": { "block": "s3-1-p2", "off": 0.4, "ratio": 0.35, "at": "…" } }
```

读到哪儿：`block` 是视口上部 30% 那条线穿过的块，`off` 是那条线在这个块里占的比例（块有几屏高时靠它落回原处），`ratio` 是全文比例，文献库列表上的百分比用它。1.4.2 及以前只有 `block` 和 `ratio`。

编辑的键：普通块是块 id，表/图题注是 `id#caption`，列表项是 `id#序号`。页面只通过 `/api/p/ID/ops` 发操作（`edit`、`note`、`note_del`、`paper_note`、`progress`），每个操作幂等、带时间戳，同一对象以较新的为准；服务端加锁、原子写、记日志。离线版导出的修改用 `easyread merge ID --from 导出.json` 并回。

## item.json（只读）

`ai_indexed` 默认 true，控制该篇是否参与文献库自动检索。`category_review` 保存建议的请求标识、处理状态及待确认的分类名称与理由。确认后选定的分类追加到原有 `tags`，跳过只结束该建议。

文献库根目录的 `.similar-papers/<任务ID>.json` 保存相似论文查找的主论文、备注、批次进度和候选 ID。确认归类时先保存目标文件夹和所选论文，再逐篇追加到 `tags`，以便中断后继续。

```json
{ "added": "…", "tags": ["统计"], "status": "unread | reading | done", "starred": false,
  "last_opened": "…", "meta_override": { "title_zh": "…" } }
```

## job.json（后台任务状态）

`{"type": "translate", "state": "queued | running | done | partial | error | cancelled", "message": "…", "done": 4, "total": 14, "error": "", "failed": {"7": "原因"}, "scope": "all | body | first:N"}`。服务重启后 queued / running 的任务会自动继续。`partial` 表示还有未完成的内容。`failed` 记录页码和原因，其中 `boundary_failed` 列出的页已保存正文，点重试只处理页首句。旧任务没有此字段时沿用原有的失败页重试。每篇的翻译过程记在 `job.log`。

PDF 的 `paper.json` 在同一次写入中保存正文、`translation.done_pages` 和 `translation.boundary_pending`。后者用后一页的页码标记两页交界，其中 `translation.boundary_starts` 标记分属两批的交界。服务重启后可以继续核对。确认缺句时每次只补一句；无法确定原文顺序的位置可在 `discussion.json` 留下原文核对提示。

## layout.json（自动生成的原页定位）

```json
{ "s1-p3": {
  "page": 1, "src": "text", "box": [0.08, 0.10, 0.92, 0.90],
  "boxes": [[0.08, 0.60, 0.48, 0.90], [0.52, 0.10, 0.92, 0.30]]
} }
```

每个坐标框都是按原页宽高归一化的 `[x0, y0, x1, y1]`。跨栏段落的可选 `boxes` 保存各栏的独立区域，按从左到右排列；原页高亮和点击定位逐个使用这些区域，保留栏间空白。`box` 保留整体外接框以兼容旧数据；没有 `boxes` 时只使用 `box`。图表仍使用包含图像的完整区域。

服务首次打开已有文献时会用本地字符坐标重算定位，无需重新翻译；离线导出会包含同样的定位数据和高亮逻辑。

## chat.json（“问 AI”的对话记录，只有服务写）

```json
{ "threads": [
  { "id": "t…", "title": "我标红的那些公式有什么联系", "model": "opus", "created": "…", "updated": "…",
    "messages": [
      { "role": "user", "content": "…", "anchor": "s1-recs", "quote": "", "note": null, "at": "…" },
      { "id": "m…", "role": "assistant", "content": "……", "model": "Claude Opus 5", "anchor": "s1-recs", "note": null, "at": "…" } ] } ] }
```

一篇论文可以有多个对话。`note` 不为空时，这次是在回答页边那条笔记里的问题，回答同时写进 discussion.json（`reply_to` 那条笔记，`live: true`）。“放到页边”把一条回答写成 discussion.json 里的 `qa` 条目。提问时会把读者的全部标记（按颜色分组）一起交给模型。

## 数据目录里的其他文件

全库问答的段落索引仅保存在服务进程内。下一次查询按当前有效文献列表和 `paper.json`、`reader.json` 的版本重用或重建段落，移入回收站的文献会移出索引。每次问答的段数和模型报告的输入、输出 token 记在服务日志里。

| 文件 | 内容 |
|---|---|
| `config.json` | 设置：翻译引擎、各家 API Key（`openai.keys`，按服务商分开存）、问 AI 的模型名单和默认模型（`chat.models`、`chat.default`） |
| `prefs.json` | 界面偏好：阅读页字号、版心、主题、划线笔（`reader`），功能开关和快捷键总开关（`ui`），改过的键位（`keys`） |
| `easyread.log` | 服务日志，设置底部“查看运行日志”能看到 |

## 图：裁图和图内文字

- `box` 是模型给的图本身的归一化裁剪框 `[x0, y0, x1, y1]`，不含题注。翻译和只读原文整理都在合并锁里、块 id 最终去重之后才按 `box` 裁图，所以并发批次撞了 id 也不会指到别人的图
- 截图文件名是 `figures/crop-<页>-<哈希>.webp`，哈希包含页码、裁剪框、PDF 大小和修改时间。同步后若文件名因修改时间变化而不再匹配，阅读器会核对实际 PDF 与导入时的 `meta.source_sha256`，内容一致、截图仍在且页码和 `abox` 未变时沿用原路径和译图。重译改了框会换新文件。裁图失败就清掉 `src` 和 `box`，保留原页入口
- 没有 `box` 的图块（模型没给，或旧论文）：打开阅读页时后台按原页定位（layout.json）里的图区域补截，这个区域包含题注
- `image_en` 是图内可读文字原文，`image_zh` 是目标语言的译文（字段名沿用历史叫法），在图下单独显示，不改图片像素。只读原文先显示 `image_en`，补译时按 `id#image` 写入，编辑和重译用同一个键
- 旧论文不会自动调模型补提取图内文字；要重新整理对应页，或由 agent 核对原页后补上

## 为什么用 JSON 文件而不是数据库

EasyRead 是个人工具：一个人、一台电脑、几十到几百篇论文。每篇一个文件夹、几个 JSON，好处是能直接看、能直接备份和同步（网盘、git 都行），agent 在对话里也能直接读写；按“谁写哪个文件”分开之后，也不需要数据库的并发控制。文献库列表每次扫描各文件夹生成，几百篇以内是毫秒级。浏览器 localStorage 只用来暂存还没写进文件的修改和缓存偏好，不是数据的正本。

自定义回答方式保存在 `config.json` 的 `answer_prompts` 字段。`templates` 中每项包含稳定的 `id`、显示名称 `name`、要求文本 `prompt`，`default` 指定新对话的回答方式。对话与消息保存 `answer_style`，使用模板的消息另存当时的 `answer_style_name`。

跨论文提问时，`chat.json` 的用户消息记录 `library_scope`。对应回答保存当时使用的 `sources`（论文、段落、标题和节选）和所选论文中没有提供正文的 `missing`。旧对话可继续使用。

项目文件夹记录按文献库存放在本机数据目录的 `folder-watch/` 下。每个项目用完整目录路径标识，保存相对文件路径和对应的论文 ID。同一 ID 可被多个项目引用。原有分类继续存放在论文的 `item.json` 的 `tags` 字段中。
