# 文档地图

> 仓库里每份文档写给谁、讲什么、什么时候更新。协作规矩的入口是根目录的 [`CLAUDE.md`](../CLAUDE.md)；库的用法见根目录 [`README.md`](../README.md)。

## 目录

```text
docs/
    README.md                   本文：文档地图
    glossary.md                 词汇表
    code_map.md                 代码地图：每个文件的关键类和方法、主要调用链
    kernel/   kernel_plan.md  kernel_log/      库：计划与日志（索引、日期分卷、历史归档）
    gui/      gui_plan.md  gui_log/            桌面程序：计划与日志（同上）
              gui_components.md  gui_design_prompt.txt   组件与接口 / 设计输入
    collab/   threads.md  threads/YYYY-MM-DD.md                           前后端往来：索引 / 按天的帖子
    reviews/  README.md  YYYY-MM-DD/            第三方审查索引；每轮的报告、回复与复验同目录
    api/                                                                  Sphinx API 文档源文件
```

## 三类信息

| 类型 | 回答什么 | 写法 |
| --- | --- | --- |
| **现状** | 架构、接口、现在做到哪、下一步 | 随时改成最新的，不留过时的说法；历史挪到记录里 |
| **记录** | 每一步做了什么、为什么、讨论和实验的过程 | 保留原文，补充内容用追加方式；迁移时同步更新链接 |
| **参考** | 用法、词汇、规范、生成的 API 文档 | 跟着代码一起改 |

一件事只写在一个地方，别处放链接。每个领域保留一份计划 `*_plan.md` 和一组执行记录 `*_log/`，另有少量参考文档。

## 每份文档

| 文档 | 写给谁 | 讲什么 | 类型 | 什么时候更新 |
| --- | --- | --- | --- | --- |
| [`../README.md`](../README.md) | 库的使用者 | 安装、快速开始、各种图怎么画、实验示例、项目结构 | 参考 | 公开用法变了 |
| [`../CLAUDE.md`](../CLAUDE.md) | 所有参与者 | 协作规矩和指向：项目地图、约定、前后端分工、往来格式、测试与验证、做完一步之后 | 现状 | 约定变了（先提议，用户定稿） |
| [`../AGENTS.md`](../AGENTS.md) | Codex 等读 `AGENTS.md` 的工具 | 只指向 `CLAUDE.md` | 现状 | 一般不用改 |
| [`glossary.md`](glossary.md) | 所有参与者 | 样品、通道、分组等用词 | 参考 | 新增或改用词 |
| [`code_map.md`](code_map.md) | 所有参与者 | 每个文件的关键类和方法、七条主要调用链、想改什么去哪里 | 参考 | 模块增删、主要调用链变了，由后端在事项结项时更新 |
| [`kernel/kernel_plan.md`](kernel/kernel_plan.md) | 用户、后端 | 库的主表（按提出时间接续，`L` 编号）、约定、架构、未完成事项的详情 | 现状 | 后端在库的事项或排期变化时更新 |
| [内核日志索引](kernel/kernel_log/README.md) | 用户、后端 | 库的按日执行记录、历史归档（含附录 A～C 和柱状图、散点图的设计原文） | 记录 | 每一步做完，追加到当日分卷 |
| [`gui/gui_plan.md`](gui/gui_plan.md) | 用户、后端、前端 | 桌面程序的现状、架构、决定、模块结构、路线、待办 | 现状 | 前端随桌面程序进度更新，后端在往来帖同步其进展 |
| [桌面程序日志索引](gui/gui_log/README.md) | 用户、后端、前端 | 桌面程序的按日执行记录、历史归档（含 G4 教学过程、组件绘制计划和文案迁移顺序） | 记录 | 每一步做完，追加到当日分卷 |
| [`gui/gui_components.md`](gui/gui_components.md) | 前端、后端 | 组件约定、选项写法、组件清单、定稿的接口总表、界面文案与多语言 | 现状 | 组件、接口或文案规则变了（结论从往来里同步过来） |
| [`gui/gui_design_prompt.txt`](gui/gui_design_prompt.txt) | 前端 | 界面风格和设计来源，作为一整段设计输入使用 | 参考 | 设计方向变了 |
| [`collab/threads.md`](collab/threads.md) | 前端、后端、用户 | 往来的索引：进行中和已结束的主题（首帖链接、状态）、按天的文件、发帖用法 | 现状 | 新建当天文件、开启或结束主题、主题状态变了 |
| [`collab/threads/`](collab/threads/) | 前端、后端、用户 | 前后端（和涉及两边的项目级事项）的讨论、通知、确认、交付，一天一个文件 `YYYY-MM-DD.md`（超过 3000 行续 `-2`） | 记录 | 每次往来追加一帖，格式见 `CLAUDE.md` 第 7 节 |
| [第三方审查归档索引](reviews/README.md) | 审阅方、用户、后端、前端 | 按审查发起日期查找第三方报告、补充材料、复验及前后端给第三方的正式回复 | 记录 | 新开一轮审查或新增本轮材料时登记 |
| [API 文档与维护说明](api/README.md) | 使用者、前端、后端 | 使用指南、桌面程序、内部结构与 Sphinx 生成的 API 参考 | 参考 | 公开接口、使用步骤或发布流程变化时 |
| [`../tests/README.md`](../tests/README.md) | 所有参与者 | 每个测试文件保证了什么，不用逐行读测试 | 现状 | 测试增删或改了保证的行为 |
| [`../learning/`](../learning/) | 用户 | PySide6、pytest 的学习路线和练习 | 参考 | 学习进度变了 |

## 维护节奏

- **每做完一步**：按 [`CLAUDE.md` 第 9 节](../CLAUDE.md#9-做完一步之后) 将执行记录追加到对应的 `*_log/` 当日分卷，并更新相应的计划和测试说明。
- **前后端往来**：讨论、通知、确认、交付写进当天的 `collab/threads/YYYY-MM-DD.md`，主题的开启、结束登记在索引 `collab/threads.md`；定下来的结论同步进 `gui/gui_components.md` 正文、需要时的 `view_types.py`，项目级约定经用户定稿进 `CLAUDE.md`。
- **每完成一个阶段**：把计划里已经做完的部分归档进记录（原文整段搬），计划只留现状和指向记录的链接。
- **第三方审查与复核**：第三方的报告与复验、前后端给第三方的正式回复归入同一轮的日期目录，并登记到 [审查归档索引](reviews/README.md)。两边围绕审查的讨论、排期和交付写进 [往来帖](collab/threads.md)。命名和分工见 [协作说明第 9 节](../CLAUDE.md#9-做完一步之后)。
- **新建文档前先问**：它属于哪个领域，是现状还是记录；能并进已有文档的就不新建。按既定方式分卷或建立审查目录时直接登记到对应索引，新增其他文档先在 `collab/threads.md` 提议，再登记进本文。

## Markdown 写法

前后端共用仓库根目录的 [markdownlint 配置](../.markdownlint.jsonc)。
新写和改动的 Markdown 按下面的格式检查。

- **标题和空行**。一份文档用一个一级标题，之后逐级增加。
  按日往来帖沿用日期一级、帖子三级的模板。
  标题、列表、表格和代码块前后各留一个空行。行尾去掉多余空白，文件以一个换行结束。
- **列表**。每项单独起行。同一层用同一种标记，子列表和续段对齐父项正文的起始列。
  普通无序项缩进 2 格，`1.` 的续行缩进 3 格，`10.` 的续行缩进 4 格。
  两个独立列表之间空一行。需要沿用已被引用的旧编号时，在对应段落局部配置 `MD029`。
- **表格**。用 `| 列一 | 列二 |` 和 `| --- | --- |`，省去为了对齐而补的空格。
  每行和表头格数一致，无内容时写 `—`。单元格内用 `<br>` 换行，字面竖线写 `\|`。
- **代码和链接**。围栏代码块标上语言，如 `python`、`text` 或 `jsonc`。
  链接用可读的短标签和相对路径，较长的目标可放在引用定义中。
  行内 HTML 用于稳定锚点 `<a id="..."></a>` 和表格内换行 `<br>`。

交付前消除改过文件的 markdownlint 告警；移动标题或文件时核对受影响的链接。
VS Code 的「问题」面板只查打开的文件，以命令行工具 `markdownlint-cli2` 的结果为准（2026-12-04 用户定）。
在仓库根执行，查单个文件把路径换成这次改动的文件，批量整理或交付前查全仓库：

```powershell
markdownlint-cli2 "docs/gui/gui_plan.md"
markdownlint-cli2 "**/*.md" "#docs/reviews" "#temp" "#build" "#dist" "#docs/api/_build"
```

工具用 `npm install -g markdownlint-cli2` 安装，自动读取仓库根的配置。第三方原始材料沿用来源格式，不在检查范围内。

## 旧位置索引

文档整理和改名以后，旧记录、第三方复核里的文字可能还写着旧位置，按下表去新地方找。

| 旧位置 | 现在在哪 |
| --- | --- |
| `kernel/kernel_log.md` | [`kernel/kernel_log/kernel_log.md`](kernel/kernel_log/kernel_log.md)（历史归档）；[新记录索引](kernel/kernel_log/README.md) |
| `gui/gui_log.md` | [`gui/gui_log/gui_log.md`](gui/gui_log/gui_log.md)（历史归档）；[新记录索引](gui/gui_log/README.md) |
| `GLOSSARY.md` | [`glossary.md`](glossary.md)（2026-12-01） |
| `KERNEL_WORK_PLAN.md` 第 1～3、5、6 节 | [`kernel/kernel_plan.md`](kernel/kernel_plan.md) 同号章节（2026-12-01） |
| `KERNEL_WORK_PLAN.md` 第 4 节「下一阶段：柱状图、散点图」 | 原文在 [`kernel/kernel_log.md`](kernel/kernel_log/kernel_log.md) 第 2 节；仍有效的约定摘要在 `kernel_plan.md` 第 4 节 |
| `KERNEL_WORK_PLAN.md` 第 7 节「执行记录」和附录 A～C | [`kernel/kernel_log.md`](kernel/kernel_log/kernel_log.md) 第 1 节，小节标题不变 |
| `WORK_PLAN.md` | 2026-11-27 改名为 `KERNEL_WORK_PLAN.md`，现在是 `kernel/kernel_plan.md` 和 `kernel_log.md` |
| `BACKEND_PLAN.md`、`STRUCTURE_REVIEW.md` | 2026-11-23 合并进 `WORK_PLAN.md`，同上 |
| `GUI_WORK_PLAN.md` | [`gui/gui_plan.md`](gui/gui_plan.md)（2026-12-01） |
| `GUI_WORK_PLAN.md` 第 8 节「执行记录」（含「前端组件复核与接线待办」等小节） | [`gui/gui_log.md`](gui/gui_log/gui_log.md) 第 1 节，小节标题不变 |
| `GUI_WORK_PLAN.md` 第 5 节「下一阶段：Session（G4，教学规划）」 | [`gui/gui_log.md`](gui/gui_log/gui_log.md) 第 2 节；结果摘要在 `gui_plan.md` 第 5 节「现在的结构」 |
| `GUI_LOG.md` 第 1、2 节 | [`gui/gui_log.md`](gui/gui_log/gui_log.md) 第 1、2 节 |
| `GUI_LOG.md` 第 3 节「前后端往来」（含原 `GUI_COMPONENTS.md` 第 4 节的早期讨论） | [`collab/threads/2026-12-01.md`](collab/threads/2026-12-01.md) 开头部分 |
| `collab/threads.md` 里的帖子和锚点（`threads.md#…`，2026-12-01 及以前） | [`collab/threads/2026-12-01.md`](collab/threads/2026-12-01.md)，原文和锚点不变，只有相对链接换算到了新位置；`threads.md` 现在是索引（2026-12-01） |
| `GUI_LOG.md` 第 4 节、原 `GUI_COMPONENTS.md` 第 5 节「前端组件绘制计划」 | [`gui/gui_log.md`](gui/gui_log/gui_log.md) 第 3 节 |
| `GUI_COMPONENTS.md` | [`gui/gui_components.md`](gui/gui_components.md)；「组件接口定稿」与字段总表的现行版本在第 4 节 |
| `GUI_I18N_PLAN.md` | 长期规则在 [`gui/gui_components.md`](gui/gui_components.md) 第 5 节「界面文案与多语言」；逐组件迁移顺序在 [`gui/gui_log.md`](gui/gui_log/gui_log.md) 第 4 节 |
| `GUI_DESIGN_PROMPT.txt` | [`gui/gui_design_prompt.txt`](gui/gui_design_prompt.txt) |
| `ThirdPary_review.md`、`reviews/third_party.md` | [2026-11-20 历史审查合卷](reviews/2026-11-20/third_party.md) |
| `ThirdPary_review_II.md`、`reviews/third_party_ii.md` | [2026-12-01 完整代码审阅（II）](reviews/2026-12-01/third_party_ii.md) |
| `reviews/third_party_ii_claude_reply.md`、`reviews/third_party_ii_gpt_reply.md`、`reviews/GUI_refine_review.md` | 2026-12-01 的 [后端回复](reviews/2026-12-01/third_party_ii_claude_reply.md)、[前端回复](reviews/2026-12-01/third_party_ii_gpt_reply.md) 和 [视觉精修任务单](reviews/2026-12-01/GUI_refine_review.md) |
| `reviews/2026-12-03.md` | [2026-12-03 版本收尾后的审阅报告](reviews/2026-12-03/2026-12-03.md) |
| 旧审查引用的 `tests/test_*.py` | 测试已分目录，按同名文件查 [测试清单](../tests/README.md#文件与被测模块) |
| `src/plotlib_gui/_preview_all_windows.py`、`src/plotlib_gui/panels/gallery.py`、`src/plotlib_gui/theme/preview_theme.py` | 同名开发预览脚本在 [`gui_preview/`](../gui_preview/) |
| `tools/data_collector.py` | 旧 Tk 工具已移除。用审查基点的提交和原路径查源码 |
| 指向某个文档行号的链接（如 `GUI_WORK_PLAN.md#L771`） | 搬家时链接已改指新文件，但行号对应的是写下那天的版本。按链接旁的标题找；要看当时原文，用 `git log -- <旧文件>` 找到那天的提交，再 `git show <提交>:<旧文件>` |
