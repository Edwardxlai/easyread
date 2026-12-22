# 阅读功能的已定范围

维护者按相同的读者任务和实际效果引用先例。每次 Ed 改变取舍，在对应项补上日期、范围、依据和重开条件。是否已发布另查 tag、Release 和版本记录。

| 议题 | 当前决定与验收 |
| --- | --- |
| 既有行为失效 | 直接修。公式选区应和正文一样能划线并在重开后保留。旧论文术语缺字段时能直接续译。维护者在受影响入口复验。[#84](https://github.com/Edwardxlai/easyread/issues/84#issuecomment-6195380874) · [#147](https://github.com/Edwardxlai/easyread/pull/147#issuecomment-6705864364) |
| 混合需求 | 分开处理。SQL 换行、Ollama 温度被覆盖，均按缺陷修。手动免译、EPUB、独立 JSON 修复模型各是独立扩展。[#139](https://github.com/Edwardxlai/easyread/issues/139#issuecomment-6705861005) · [#132](https://github.com/Edwardxlai/easyread/issues/132#issuecomment-6705858706) |
| 全库 AI 搜索 | 2026-11-13 确认 1.5 方向。对两篇用词不同的论文提问，引文分别回到文献及原句，记录送入模型的段数和用量。现有元数据搜索只覆盖找标题。[#160](https://github.com/Edwardxlai/easyread/issues/160) |
| 网页与博客 | 2026-11-13 接受阅读来源。复用批注和导出，部分资源归档失败后，断网打开 HTML 仍可读、批注可定位。读取文献列表时给旧文章写封面需拆出。原 PR 是否纳入根据实际 diff 决定。[#162](https://github.com/Edwardxlai/easyread/pull/162#issuecomment-6790043865) |
| 目录和图文对照 | 2026-11-13 确认 1.5 沿用目录抽屉，已有 T 键。持续出现抽屉解决不了的任务时再讨论固定目录。图文对照保留需求，优先从正文图片或已有侧栏按需打开。[#135](https://github.com/Edwardxlai/easyread/issues/135#issuecomment-6595252805) · [#164](https://github.com/Edwardxlai/easyread/pull/164) · [#155](https://github.com/Edwardxlai/easyread/pull/155#issuecomment-6790041737) |
| 供应商与新 CLI | 可用兼容接口配置的给实际路径。Atlas Cloud、Requesty 和 omp 集中到模型选择设计再评估。同类请求归同一议题；已支持引擎的适配回归照常修。[#151](https://github.com/Edwardxlai/easyread/pull/151#issuecomment-6790040231) · [#149](https://github.com/Edwardxlai/easyread/pull/149#issuecomment-6790038770) · [#143](https://github.com/Edwardxlai/easyread/pull/143#issuecomment-6790037273) |
| 阅读与相邻工具 | 阅读中的引文导航、摘录回跳已有先例。PDF 原文件编辑、浏览器采集和 Word 引用插件目前暂缓；新增长期适配需明确现有路径解决不了什么。[#131](https://github.com/Edwardxlai/easyread/pull/131#issuecomment-6705858150) · [#142](https://github.com/Edwardxlai/easyread/pull/142#issuecomment-6705862188) · [#101](https://github.com/Edwardxlai/easyread/issues/101#issuecomment-6287494789) · [#90](https://github.com/Edwardxlai/easyread/issues/90#issuecomment-6250929004) |
| 原文阅读与双 PDF | 2026-11-15：#139 按不计划关闭，保留整篇原文阅读、逐段展开原文和已发布的 SQL 换行修复。#167 不做应用内左原版 PDF、右译版 PDF 的专用布局。1.5 多面板侧栏继续用于正文旁按需对照。若需要两份独立 PDF，沿用可选中文 PDF 导出。 [#139](https://github.com/Edwardxlai/easyread/issues/139) · [#167](https://github.com/Edwardxlai/easyread/issues/167) |
| 智能分类 | 2026-11-25 至 26 日试用后调整。以一篇主论文为起点，后台按标题和摘要查找同类论文，备注可限定筛选要求。读者查看最近查找、勾选结果，归入已有分类或输入新分类名。沿用现有多分类，独立标签树、自动建标签和标签合并暂缓。[#175](https://github.com/Edwardxlai/easyread/pull/175) · [#176](https://github.com/Edwardxlai/easyread/issues/176) |
| 阅读字体和文件夹导入 | 2026-11-20 确认采用验收过的整合方案。Aa 和阅读设置共用可搜索的本机字体列表，默认宋体，宋体和黑体置顶，代码沿用等宽字体。已有「导入整个文件夹」入口可订阅或取消目录，运行时自动导入新增 PDF，沿用子目录分类及去重。[PR #177](https://github.com/Edwardxlai/easyread/pull/177) · [PR #179](https://github.com/Edwardxlai/easyread/pull/179) · [PR #183](https://github.com/Edwardxlai/easyread/pull/183) |
| 双语对照和段落操作 | 2026-12-21 确认支持左右排列，默认上下，正文空间不足时暂时上下，恢复宽度后回到左右。右键按正文、图注和图表区分，笔记和复制分别合并。前进和后退沿用目录、引用的滚动效果，返回时对准读过的位置或点过的引用。系统开启减少动态效果时直接定位。若真机仍有卡顿或定位偏差，按跳转场景复查。[#222](https://github.com/Edwardxlai/easyread/issues/222) · [#233](https://github.com/Edwardxlai/easyread/issues/233) |
| 字体和译图 | 2026-12-21 试用后，暂缓单独设置西文和数字字体、手动替换译图。保留统一字体、自动生成译图和重新截图。若出现统一字体影响辨认、重新截图或自动译图无法满足的常见核对任务，再评估。[#231](https://github.com/Edwardxlai/easyread/issues/231) · [#229](https://github.com/Edwardxlai/easyread/issues/229) |
| 原生 PDF 阅读 | 2026-12-22 决定关闭 [#240](https://github.com/Edwardxlai/easyread/pull/240)，不增加独立的原生 PDF 阅读模式。先收藏、看原版、以后再翻译，沿用导入时的「先不处理」。原页框选提问和页边笔记有价值，但要长期维护另一套批注定位、译后回跳和导出逻辑。若现有阅读流程无法满足常见的原页学习需求，且可以沿用同一套笔记和定位，再评估。 |
| 插图放大和译图 | 2026-12-22 决定只保留一种译图方式。沿用可选的 AI 生图，默认仍只显示文字译文。采纳 [#237](https://github.com/Edwardxlai/easyread/pull/237) 的高清原图和原译图对照，单张操作收进「翻译图片」右键菜单。DPO 论文中的流程图无法直接提取文字，生图能处理两类样本，读者可按住空格核对原图。将来若能在同一入口下覆盖无文字层的图并减少重绘偏差，再评估替换实现。 |
