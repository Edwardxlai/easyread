# 本机接口约定（给外部工具）

Zotero 插件、脚本等外部工具接入 EasyRead 时，只依赖本页列出的接口。这些接口保持兼容；不兼容的改动会把 API 版本加 1，并提前写进 CHANGELOG。本页没列的 `/api/*` 都是界面内部用的，随时可能改。

阅读器内部的引用导入沿用原有 PDF 导入与关联操作。有链接时使用 `ref`；只有引文时可用 `citation_text` 查找标题相符的论文。两种方式都用 `ref_id` 和 `fingerprint` 绑定原条目。引用导入默认仅入库；JSON 请求传 `translate: true` 或 PDF 上传传查询参数 `translate=1` 时，按当前翻译设置调度任务。

阅读器内部按需请求 `GET /p/<id>/figure-view`，用已保存的原图或带标签的译图路径 `src` 和目标宽度 `w` 取高清图片。手动译图通过 `POST /api/p/<id>/figure-images` 提交，`method` 必须与设置中的生图服务一致。默认仅提供文字译文时，右键单张操作发 `once: true` 和一个明确的块 ID，设置保持不变。服务在排队期间发生变更时，任务停止。两个入口仅供阅读器使用，不纳入外部接口兼容承诺

当前 API 版本：**1**（EasyRead 1.3.1 起）。

## 找到服务

EasyRead 运行时把地址写在数据目录的 `.server.json`（默认 `~/EasyRead/.server.json`，设置了 `EASYREAD_HOME` 时在那个目录下）：

```json
{ "url": "http://127.0.0.1:52341", "pid": 12345, "started": "2026-10-03T12:00:00Z" }
```

端口每次启动可能不同，不要写死。服务只监听 `127.0.0.1`。读到地址后先请求 `/api/version` 确认服务还活着、版本是否支持。

## 论文怎么标识

- **论文 id** = 原 PDF 完整 SHA-256 的前 12 位（小写十六进制）。同一个 PDF 重复导入得到同一个 id，不会建第二篇。
- **段落 id** 是 `paper.json` 里块的 `id`（如 `p3-2`、`eq4`、`fig2`），定下后不变，见 [data-format.md](data-format.md)。

## 接口

文献库的内部重试入口是 `POST /api/p/{id}/translate`。`{"failed":true}` 重试上次失败的部分，其中 `job.boundary_failed` 对应的页只补跨页句。`{"boundaries":true}` 继续处理已保存正文的待核对页界，也可用于任务取消后的续跑。

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| GET | `/api/version` | `{"api": 1, "version": "1.3.1"}`；`api` 是本页约定的版本，`version` 是应用版本 |
| GET | `/api/library` | 文献库列表 `items`（每篇的 `id`、标题、作者、DOI、进度、笔记数等）、首次导入默认值 `auto_translate` 和写操作要用的 `token` |
| GET | `/api/p/<id>/answer-templates` | 返回三种内置回答方式的实际提示词，标准回答中的语言按当前论文解析 |
| POST | `/api/chat/templates` | 传 `action`（默认 `create`，也可 `update`、`delete`）与自建模板 `id`；新建、编辑另传 `name` 和 `prompt`。编辑、删除可附上操作前的模板 `previous` 来检查并发更改。返回更新后的 `answer_prompts` |
| POST | `/api/p/<id>/chat` | 阅读器流式问答。`answer_style` 可指定内置模式或自定义模板 ID。省略时继承当前对话，新对话取 `config.answer_prompts.default`。可选 `library_scope` 为 `{}`（全库）、`{"category":"…"}` 或 `{"papers":[…]}`。检索后返回 `sources` 和 `missing` 事件，并保存到该条回答。省略或传 null 使用当前论文 |
| POST | `/api/library/ask` | 传 `query`；自动检索可附 `category`，手动选文献则传 `papers` ID 数组。返回回答、来源、用量和未提供正文的所选论文 |
| POST | `/api/p/{id}/suggest-categories` | 用默认问答模型生成分类候选；若已有待审建议，返回该建议 |
| POST | `/api/p/{id}/review-categories` | 传建议 `id` 和确认的 `categories` 数组，空数组表示跳过 |
| POST | `/api/import?name=<文件名>&translate=0\|1` | 请求体是 PDF 原始字节，请求头带 `X-Token`。返回 `{"id", "new", "queued"}`；已有同一 PDF 时 `new` 为 false |
| GET | `/api/p/{id}/part/paper` | `{"data": paper.json, "version": …}`：标题、段落原文和译文 |
| GET | `/api/p/{id}/part/reader` | `{"data": reader.json, "version": …}`：划线、批注、整篇心得 |
| GET | `/api/p/{id}/part/discussion` | `{"data": discussion.json, "version": …}`：保存到页边的 AI 回答 |
| GET | `/api/p/{id}/export?format=epub` | 导出 EPUB 3.0（`application/epub+zip`），包含译文、原文、图表、划线与笔记。公式嵌入为 SVG，无法转换时保留 TeX 原文。不带 `format` 时导出离线 HTML（`mobile=1` 导出手机版） |
| GET | `/read/{id}` | 阅读页，可加 `#段落id` 定位 |
| GET | `/open?sha256=<完整 SHA-256>&block=<段落 id>` | 按指纹打开论文；也可用 `id=<论文 id>`。找到就跳到阅读页，找不到回文献库 |

`/api/p/{id}/state` 是阅读页自己用的：会把论文标记成"打开过"、触发补图，外部工具读数据请用上面的 `part/*`。

阅读器内部使用 `GET /api/p/{id}/page-text?pages=1,2` 搜索尚未整理的 PDF 原页。每次传 1 至 32 个正整数页码，返回页码到原页文字的映射，每页最多读取 100,000 个字符。尚未提取的页可能不在返回值中。查询词在浏览器本地匹配，不会传给模型。

写操作（POST）都要带 `X-Token` 请求头，值从 `/api/library` 取；token 每次启动都会变。

智能分类使用内部接口 `POST /api/library/similar`。传主论文 ID `focus` 和选填备注 `note`，立即返回后台任务 `id`。默认问答模型分批比较 AI 目录中其他论文的标题和摘要。有备注时按备注筛选。通过 `GET /api/library/similar` 取回任务状态与推荐的论文 ID。失败时可向启动接口追加 `retry`（原任务 ID）从进度断点继续。搜索结果可带 `suggested_folder`。旧结果可用 `POST /api/library/similar/recommend` 传任务 `id` 和已有分类 `folders` 请求推荐名称。确认时向 `POST /api/library/similar/file` 传任务 `id`、文件夹名称 `folder` 及勾选的推荐论文 ID 列表 `papers`，主论文自动计入，同一请求可以安全重试。向 `POST /api/library/similar/delete` 传 `id` 可删除该查找记录，并取消尚未完成的查找。

单篇核对原文的内部接口 `POST /api/p/{id}/match-category` 接受 `rule`。返回状态为 `match` 时附可核对的 `quote`、`page` 和可用的 `anchor`，其余状态为 `no_match`、`no_source` 或 `excluded`。

### 界面、原文与译文语言

语言代码使用 [languages.json](../easyread/web/languages.json) 中的标识。`ui` 是界面支持的子集，`languages` 包含每个选项的自称、英文名和中文名，`rtl` 列出从右向左的文字。服务将常见系统标记规范化，例如 `ar_EG` 归为 `ar`，`zh-HK` 归为 `zh-Hant`，`pt-BR` 在译文中保留地区，界面使用 `pt`。

| 接口 | 请求和结果 |
| --- | --- |
| `GET /api/prefs` 和 `POST /api/prefs` | 提交 `{"ui":{"lang":"ar"}}` 切换界面。`auto` 跟随系统。打开的页面重新加载后使用新字典 |
| `GET /api/config` 和 `POST /api/config` | 用 `{"target":"ar"}` 指定新翻译的默认目标语言。读取时查看 `config.target`。自定义翻译提示仍由用户设置控制 |
| `POST /api/import?target=ar` | 请求体是 PDF。按链接导入时向 `POST /api/import-url` 提交 `target` 字段。译文语言在开始翻译时随文献保存 |
| `POST /api/import?source_lang=ar&target=en` | `source_lang` 是这次导入的原文语言。链接导入使用 `POST /api/import-url` 的同名 JSON 字段。留空自动识别，非空值在入库前校验，不支持的代码返回 400。仅对新条目写入语言修正，重复导入保留旧设置 |
| `GET /api/library` | 条目中的 `source_lang` 包含手动修正，`detected_source_lang` 是文献元数据里的原始提示。缺失时为空字符串 |
| `POST /api/p/<id>/item` | `{"source_lang":"he-IL"}` 将文献默认原文语言设为 `he`，保留标题等其他修正。传 `{"source_lang":""}` 清除修正。不支持的代码返回 400 |
| `POST /api/p/<id>/translate-selection` | 提交 `text` 和可选 `anchor`。已翻译文献以其译文语言解释词义。所选词已是该语言时，使用原文上下文给出对应表达 |
| `POST /api/p/<id>/babeldoc` | 可传 `target`、`model`、`output_dir`、`regenerate`。省略 `target` 时沿用本篇语言或当前默认值。结果按原文和译文语言区分缓存，文件名含目标代码。`GET` 同路径查看进度 |

首次使用时，`EASYREAD_TARGET` 可设置初始译文语言，已保存的 `config.target` 优先。`EASYREAD_LANG` 是界面强制覆盖值，测试或部署时需要可切换的初始地区请用 `EASYREAD_SYSTEM_LANG`。界面和译文都找不到相应系统语言时回退到英语。旧配置没有保存 `target` 时继续使用原有的简体中文默认值，部署时指定的 `EASYREAD_TARGET` 仍然有效。旧文献已有译文且缺少语言标记时按原来的简体中文处理。

## 桌面版打开链接

桌面版（1.3.1 起）注册了 `easyread://` 协议：

```
easyread://open?sha256=<完整 SHA-256>&block=<段落 id>
easyread://open?id=<论文 id>
```

点击后打开（或唤起）EasyRead 窗口并定位到该段落，参数含义同 `/open`。参数只接受字母、数字、`-`、`_`，其余内容会被忽略。没装桌面版时，用浏览器打开 `<url>/open?...` 效果相同。

## 数据格式

`part/*` 返回的 JSON 结构见 [data-format.md](data-format.md)。其中字段只会增加，不会改名或改含义；改了算不兼容，按上面的规则升 API 版本。

### 阅读字体与自动导入

`GET /api/fonts` 返回本机字体族名数组 `fonts`。文件夹的 `POST /api/migrate/scan` 返回 `watch`（未启用为 null）。`POST /api/migrate/watch` 接收绝对路径 `path`、布尔值 `enabled`，以及可选的 `link` 和 `keep_filename`。启用后会收取该目录已有和新增的完整 PDF，沿用普通分类；取消只停止监听。

`GET /api/library` 的每个项目文件夹在 `papers` 中列出已收录的论文 ID。`scan.state` 为 `scanning`（等待读取或确认文件已写完）、`ready`（本轮扫描完成）或 `error`（读取失败，`scan.message` 给出原因）。后续扫描成功会清除错误。

文献库通过 `POST /api/library/project-folder` 提交绝对路径 `path`、布尔值 `enabled`、可选的项目标识 `workspace` 和布尔值 `auto_translate`。同一项目可以更换或解除目录关联。开启自动翻译时，已存在的 PDF 只收录，之后新增且写入完整的 PDF 进入常规翻译队列。`GET /api/library` 的 `projects` 返回项目标识和开关状态。

传入可选的 `category`（文件夹名称）即可为该文件夹保存本地关联路径或独立开启 `auto_translate`（无本地路径时 `enabled: false, path: ""` 仅保存自动翻译规则）。当论文通过条目更新、智能归类或当前文件夹内导入新加入开启了 `auto_translate` 的文件夹时，未翻译的论文也会自动进入常规翻译队列。文件夹改名或删除时，`POST /api/library/project-category` 接收 `source` 和 `target` 更新规则，删除时传 `target: null`。
