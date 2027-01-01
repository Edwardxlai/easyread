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
| GET | `/api/library` | 文献库列表 `items`（每篇的 `id`、标题、作者、DOI、进度、笔记数等）和写操作要用的 `token` |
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

写操作（POST）都要带 `X-Token` 请求头，值从 `/api/library` 取；token 每次启动都会变。

智能分类使用内部接口 `POST /api/library/similar`。传主论文 ID `focus` 和选填备注 `note`，立即返回后台任务 `id`。默认问答模型分批比较 AI 目录中其他论文的标题和摘要。有备注时按备注筛选。通过 `GET /api/library/similar` 取回任务状态与推荐的论文 ID。失败时可向启动接口追加 `retry`（原任务 ID）从进度断点继续。搜索结果可带 `suggested_folder`。旧结果可用 `POST /api/library/similar/recommend` 传任务 `id` 和已有分类 `folders` 请求推荐名称。确认时向 `POST /api/library/similar/file` 传任务 `id`、文件夹名称 `folder` 及勾选的推荐论文 ID 列表 `papers`，主论文自动计入，同一请求可以安全重试。向 `POST /api/library/similar/delete` 传 `id` 可删除该查找记录，并取消尚未完成的查找。

单篇核对原文的内部接口 `POST /api/p/{id}/match-category` 接受 `rule`。返回状态为 `match` 时附可核对的 `quote`、`page` 和可用的 `anchor`，其余状态为 `no_match`、`no_source` 或 `excluded`。

## Agent 协议（命令行 v1）

外部 Agent 通过 `easyread agent --help` 发现支持的操作、能力和退出码，不直接读写库文件、配置文件或调用内部 HTTP 接口。每条命令向 stdout 输出单个 UTF-8 JSON 对象：成功读取 `data` 和 `warnings`，失败读取 `error.code` 与 `error.retryable`，不解析文案。

- 基础读写与进度：`list`（分页列出 PDF）、`import SOURCE`（本地 `.pdf`、裸 DOI 或 arXiv 编号，仅准备原页）、`status ID [--progress]`（元数据、覆盖页、任务状态及可选的后台翻译阶段快照）、`read ID --part ...`（按范围分页/分片只读，支持 `--consistent --if-revision` 与 `--private`）、`translate ID`（单篇整篇翻译）和 `discuss ID --action summary|reply|suggest [--private]`（stdin 的 JSON 对象须含 `body` 和 `guards`，后者从 `read --consistent` 原样复制 1–8 个不同范围的 `guard`。在论文写锁内确认任务空闲且依据未变后才追加讨论）。

### 本地 PDF 导入

`easyread agent import paper.pdf` 默认在本机渲染原页、提取文字，不访问外网。若发现后台记录，仍会直连本机回环地址核实同库和迁移状态。仅在用户明确允许外查时加 `--lookup-metadata`，准备原页时可用首页的 arXiv 编号或 DOI 向 arXiv 或 Semantic Scholar 查询元数据。已准备的论文重复导入不会触发查询。裸 DOI 或 arXiv 编号仍会联网下载，附加该开关会返回 `INVALID_INPUT`。

### 选页与批量翻译

`easyread agent translate ID` 按单篇 `scope=all` 检查已准备 PDF。新增译页超限、上次正文任务失败或有待核对的跨页句时，分别返回 `PAGE_CAP`、`PREVIOUS_FAILURE`、`PENDING_BOUNDARIES`（退出 4），不提交。已全覆盖返回 `mode=already_covered`。有后台时通过下述选页接口提交固定页集（`queued`），只有缺少后台记录时才在前台执行同一页集（`foreground`）。后台不兼容或无法核实时返回 `SERVER_UNAVAILABLE`。

- `page_map=true`：`easyread agent page-map ID [--offset N] [--limit K] [--if-revision REV]` 只读已准备 PDF。返回 `id,page_count,references_page,revision,items,next_offset`。每项含从 1 开始的物理页 `page`、`text_state`（ok/empty/missing/unreadable/oversize）、`char_count`（未知为 null）、`head,tail,headings`。抽取文本限 1 MiB，首尾各至多 160 字，最多 4 条 80 字的标题线索。偏移从 0 起，默认 20 项，最多 50 项且紧凑 JSON 限 16000 码点。按返回的游标和整篇页图版本继续，直到 null。版本用于检测变化，不能用作讨论写入依据。
- `translation_batch=true`：先 `easyread agent translate-batch --dry-run`。stdin 是单个不超过 256 KiB 的 UTF-8 JSON 对象，例：`{"v":1,"max_new_pages":4,"items":[{"id":"0123456789ab","map_revision":"<页图返回的64位小写十六进制版本>","pages":[1,2,5,6]}]}`。1–50 个不同 ID，累计目标页和整批新增上限均为 1–5000。必须用严格递增的实际页码数组，或用 `"scope":"all"` / `"scope":"body"` 替换 `pages`。`body` 包含从第 2 页开始找到的首个独立参考文献标题所在页，找不到或前缀抽取不可靠则阻断。按内容筛选应显式列页。
- 预检不联网、不写入。检查 `ready,revision,max_new_pages,new_pages_total,reason,items`；统计未知为 null。逐项含 `id,state,reason,figure_failure` 和闭区间数组 `target_pages,already_translated_pages,new_pages,excluded_pages,pending_boundaries,other_pending_boundaries`（例如 `[[1,2],[5,5]]`）。状态为 `ready`、`already_covered` 或 `blocked`。单项原因可为 `BUSY`、`PREVIOUS_FAILURE`、`UNMARKED_BLOCKS`、`ENGINE_UNAVAILABLE`、`BODY_UNRESOLVED`、`PENDING_BOUNDARIES` 或 `PAGE_CAP`；批级 `BUDGET_EXCEEDED` 表示总新增页超限。任何阻断均无计划版本，整批不提交。
- 用户确认后，以相同 stdin 执行一次 `easyread agent translate-batch --submit --if-revision PLAN_REV`。版本绑定有序选择器、预算、页图、覆盖、任务及相关设置，变化后须重新预检确认；版本不是授权或幂等键。按序提交且不等待翻译完成，全覆盖项不发请求。正常返回 `items,queued_new_pages`，每项含 `id,target_pages,new_pages,state`（`queued` 或 `already_covered`）。首个拒绝或结果不明即停，`error.items` 标出 `rejected` / `unknown` 及余下的 `not_submitted`；`error.queued_new_pages` 只计明确入队，`error.reserved_new_pages` 还包括未知项。无完整回执时可能已发项均按未知处理。不自动重发、补交或回滚；用 `agent status ID [--progress]` 分篇核实目标覆盖与整篇覆盖。
- 内部提交约定：CLI 核实回环服务 `GET /api/library/location` 的路径、迁移状态和整数 `agent_translation_plan: 1`。无可用同库服务返回 `SERVER_UNAVAILABLE`，不转为前台执行或单篇 `/api/p/<id>/translate`。通过 `GET /api/library?agent_translation_plan=1` 只取 token，带 `X-Token` 逐篇 `POST /api/p/<id>/agent-translate`，仅接受 `v:1,map_revision,item_revision,target_pages,new_pages`（两个页集合均为非空有序整数数组）。服务端在入队写锁内校验单篇版本、目标语言、覆盖差集、未标记块、活动任务、已有失败、相关页界及单篇阈值；回执仅有 `id`、`state` 和失败时的 `code`。
- 选页计划在执行前、后台重启恢复和确认缩页时复验翻译与译图设置。入队后沿用原目标语言，单篇上限收紧仍可能触发 `confirm`。设置不符或旧计划缺少设置摘要时，后台停止该篇，`agent status ID [--progress]` 返回 `job_state=error` 和 `agent_plan_invalidated=true`，不返回设置摘要。此次复验失败不会发起模型调用，重启前可能已有消耗。核实已译页、用量和剩余预算后，用户可重新预检并确认新计划。其他失败记录仍会阻断。

### 公共正文和总结

公共 `blocks` 在校验锚点、分页和计算版本前排除 `type=note` 边注，`status.block_count` 也只计公开块。整篇公共 guard 不覆盖隐藏锚点。经授权的 `--private --view effective` 仍可读取边注。`discuss --action summary` 只接受公共 guard，依赖任何私人材料（包括 effective）时只在对话中交付。新公开总结在讨论条目中写入 `agent_summary: "public"`。`read --part summary`、`status` 的 `summary_present` 和写入查重统一匹配这个标记、`kind=insight` 和标题 `AI 论文总结`，每篇最多追加一条公开总结。旧同名记录原样保留，仅经授权用 `read --private --part discussions` 读取，不阻止生成公开总结。

### 分类查询与整理

`easyread agent --help` 的 `capabilities.category_reads` 列出 `tree`、`paper`、`members`、`uncategorized`，`category_actions` 列出 `create`、`add`、`remove`、`rename`、`reparent`、`delete-empty`。外部 Agent 逐项核实授权和能力，每次调用带 `--private`，仅使用运行中的同库后台，不直接写文件。

```text
easyread agent categories --private --tree --path '对齐/DPO'
easyread agent categories --private --paper 0123456789ab
easyread agent categories --private --members '对齐' --include-children
easyread agent categories --private --uncategorized
```

四选一。结果读 `items` 和按原因计数的 `skipped`。首请求可用 `--limit 30`（1–100），续页带 `--offset NEXT --if-revision REV`，取上一页的 `next_offset` 和整份选择的 `revision`，直到游标为 null；版本变化时丢弃分页。

- `tree` 省略 `path` 时读取全树，需另行授权；指定路径只返回它和必要祖先。每行含 `path`、`exists`、`registered`、`direct_count`、`subtree_count`（去重）、`pdf_count` 和 `other_count`（子树口径）、`linked`、`auto_translate`、`writable`。后两种规则都检查父类，自动翻译单独限制实际新增。超过两级的路径和超长名称仅支持只读。
- `paper` 返回直接路径字符串数组和 `membership_revision`。`members` 默认只查直属，加 `--include-children` 才含后代。`uncategorized` 只选无任何直接归属的可识别 PDF。后二者每行含 `id`、`title`、命中的 `paths` 及 `membership_revision`。存在跳过记录时结果可能不完整。
- `easyread agent category-batch --private --dry-run` 的 stdin 是不超过 256 KiB 的单个 UTF-8 JSON 对象（将下例占位符替换为真实单篇版本）。按序先登记最多 20 个分类，再修改最多 50 个不同 ID，可只建空类。禁止重复键、未知字段、重复或抵消动作及通配符。名称一至两段，每段至多 30 个 UTF-16 单元，父类不存在时须显式列在前面。

```json
{"v":1,"create":["对齐","对齐/DPO"],"items":[{"id":"0123456789ab","membership_revision":"MEMBERSHIP_REV","add":["对齐/DPO"],"remove":["待整理"]}]}
```

预检返回 `ready,revision,create,items,disappearing,skipped`。`create` 中 `register` 表示登记已存在的隐含分类，避免最后一篇移出后消失。`items` 标明实际 `add`/`remove`、保留数 `retained_count`、`uncategorized` 及各祖先与目标的 `views`（修改前后直属与可见性）。移动时精确源关系必须存在。任一 `blocked` 使整批 `ready=false`，查看 `reason` 和相关 `path`；全部 `unchanged` 或有阻断时 `revision=null`，免提交。

独立结构计划使用相同命令，stdin 换成 `{"v":1,"action":"rename","path":"对齐","target":"模型对齐"}`。`rename` 保持父类，`reparent` 保持末段并传完整新路径，`delete-empty` 省略 `target`。检查 `structure.mapping` 和涉及的 `items`。拒绝循环、同名、过深路径、规则冲突、不完整盘点和不可写成员；仅可删除无任何成员、子类和规则的空分类。

用户确认后，以相同 stdin 执行一次 `easyread agent category-batch --private --submit --if-revision PLAN_REV`。计划版本绑定同库、有序动作、相关归属、树和规则；查询、单篇和计划版本不可互换。首写前冲突返回 `VERSION_CONFLICT` 且零写入。逐项检查成功 `data` 或失败 `error` 中的 `create`、`items`、`structure`：`applied` 为确认落盘的变化，`unchanged` 无变化，首个 `rejected` 或 `unknown` 后均为 `not_submitted`。响应丢失时所有可能写入项均为未知，须只读核实，不重发或回滚。撤回时仅对 `applied` 回执的实际 `add`/`remove` 做反向预检并重新确认。

内部 `GET /api/agent/categories` 仅返回能力标记、库标识摘要、迁移状态及 token；对应 POST 要求 `X-Token`、同库摘要、`v=1`、`private=true` 并受迁移闸门保护。普通归类逐篇落盘；独立结构操作在偏好文件旁暂存该库的变更记录，重启后仅在原计划前后版本吻合时补完并核实清除，冲突时保留记录、保持查询可用，并将后续 Agent 分类写入拦为 `BUSY`。

文献库窗口通过 `GET /api/library` 获取 `library`、`library_revision` 和 `category_revision`。向 `/api/prefs` 保存侧栏须携带 `if_library_revision`。向 `/api/p/{id}/item` 替换 `tags` 须携带 `if_tags` 和 `if_category_revision`，另一窗口展开、收起或置顶分类时仍可继续。旧客户端也可继续使用覆盖整个侧栏的 `if_library_revision`。遇 HTTP 409 `VERSION_CONFLICT`，刷新后核对当前分类。结构变更同步 `cats`、`pinned`/`hidden` 的 `c:` 键、`collapsed`/`expanded`，窗口按只读的 `category_moves` 顺序跟随改名、换父类和删除。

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
