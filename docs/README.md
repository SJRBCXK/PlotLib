# 文档地图

> 仓库里每份文档写给谁、讲什么、什么时候更新。协作规矩的入口是根目录的 [`CLAUDE.md`](../CLAUDE.md)；库的用法见根目录 [`README.md`](../README.md)。

## 目录

```text
docs/
    README.md                   本文：文档地图
    glossary.md                 词汇表
    kernel/   kernel_plan.md  kernel_log/      库：计划与日志（索引、日期分卷、历史归档）
    gui/      gui_plan.md  gui_log/            桌面程序：计划与日志（同上）
              gui_components.md  gui_design_prompt.txt   组件与接口 / 设计输入
    collab/   threads.md  threads/YYYY-MM-DD.md                           前后端往来：索引 / 按天的帖子
    reviews/  third_party.md  third_party_ii.md  third_party_ii_claude_reply.md  third_party_ii_gpt_reply.md  GUI_refine_review.md
                                                                          第三方审查与复核、前后端的回复
    api/                                                                  Sphinx API 文档源文件
```

## 三类信息

| 类型 | 回答什么 | 写法 |
|---|---|---|
| **现状** | 架构、接口、现在做到哪、下一步 | 随时改成最新的，不留过时的说法；历史挪到记录里 |
| **记录** | 每一步做了什么、为什么、讨论和实验的过程 | 只追加，不改原文 |
| **参考** | 用法、词汇、规范、生成的 API 文档 | 跟着代码一起改 |

一件事只写在一个地方，别处放链接。每个领域保留一份计划 `*_plan.md` 和一组执行记录 `*_log/`，另有少量参考文档。

## 每份文档

| 文档 | 写给谁 | 讲什么 | 类型 | 什么时候更新 |
|---|---|---|---|---|
| [`../README.md`](../README.md) | 库的使用者 | 安装、快速开始、各种图怎么画、实验示例、项目结构 | 参考 | 公开用法变了 |
| [`../CLAUDE.md`](../CLAUDE.md) | 所有参与者 | 协作规矩和指向：项目地图、约定、前后端分工、往来格式、测试与验证、做完一步之后 | 现状 | 约定变了（先提议，用户定稿） |
| [`../AGENTS.md`](../AGENTS.md) | Codex 等读 `AGENTS.md` 的工具 | 只指向 `CLAUDE.md` | 现状 | 一般不用改 |
| [`glossary.md`](glossary.md) | 所有参与者 | 样品、通道、分组等用词 | 参考 | 新增或改用词 |
| [`kernel/kernel_plan.md`](kernel/kernel_plan.md) | 用户、后端 | 库的协作方式、原则、架构、已完成设计的摘要、路线、待办 | 现状 | 库的每一步做完 |
| [内核日志索引](kernel/kernel_log/README.md) | 用户、后端 | 库的按日执行记录、历史归档（含附录 A～C 和柱状图、散点图的设计原文） | 记录 | 每一步做完，追加到当日分卷 |
| [`gui/gui_plan.md`](gui/gui_plan.md) | 用户、后端、前端 | 桌面程序的现状、架构、决定、模块结构、路线、待办 | 现状 | 桌面程序的每一步做完 |
| [桌面程序日志索引](gui/gui_log/README.md) | 用户、后端、前端 | 桌面程序的按日执行记录、历史归档（含 G4 教学过程、组件绘制计划和文案迁移顺序） | 记录 | 每一步做完，追加到当日分卷 |
| [`gui/gui_components.md`](gui/gui_components.md) | 前端、后端 | 组件约定、选项写法、组件清单、定稿的接口总表、界面文案与多语言 | 现状 | 组件、接口或文案规则变了（结论从往来里同步过来） |
| [`gui/gui_design_prompt.txt`](gui/gui_design_prompt.txt) | 前端 | 界面风格和设计来源，作为一整段设计输入使用 | 参考 | 设计方向变了 |
| [`collab/threads.md`](collab/threads.md) | 前端、后端、用户 | 往来的索引：进行中和已结束的主题（首帖链接、状态）、按天的文件、发帖用法 | 现状 | 新建当天文件、开启或结束主题、主题状态变了 |
| [`collab/threads/`](collab/threads/) | 前端、后端、用户 | 前后端（和涉及两边的项目级事项）的讨论、通知、确认、交付，一天一个文件 `YYYY-MM-DD.md`（超过 3000 行续 `-2`） | 记录 | 每次往来追加一帖，格式见 `CLAUDE.md` 第 7 节 |
| [`reviews/third_party.md`](reviews/third_party.md) | 用户、后端、前端 | 第三方代码审查和复核（2026-11-20 起，按日期分节） | 记录 | 由复核方追加；处理结果记在对应的记录 |
| [`reviews/third_party_ii.md`](reviews/third_party_ii.md) | 用户、后端、前端 | 第三方完整代码审阅（II，2026-12-01）：宏观架构与库、桌面程序的代码级问题；第六节是审阅方综合两份回复后的最终提议 | 记录 | 同上 |
| [`reviews/third_party_ii_claude_reply.md`](reviews/third_party_ii_claude_reply.md) | 审阅方、用户、前端 | 后端对审阅 II 的逐条回复：核对结果、项目背景、采纳与否；第六节是交第三方复核的修复清单（2026-12-02 追加） | 记录 | 原文不改，复核清单追加在第六节；后续讨论进 `collab/threads.md` |
| [`reviews/third_party_ii_gpt_reply.md`](reviews/third_party_ii_gpt_reply.md) | 审阅方、用户、后端 | 前端对审阅 II 的回复：补充复现、对后端回复的意见、跨端迁移的验收条件 | 记录 | 同上 |
| [`reviews/GUI_refine_review.md`](reviews/GUI_refine_review.md) | 前端、用户 | 界面视觉审阅与精修任务单（2026-12-01，V1～V6 和给前端的设计提示） | 记录 | 由复核方追加；精修进度记在 [桌面程序执行记录](gui/gui_log/README.md) |
| [API 文档与维护说明](api/README.md) | 使用者、前端、后端 | 使用指南、桌面程序、内部结构与 Sphinx 生成的 API 参考 | 参考 | 公开接口、使用步骤或发布流程变化时 |
| [`../tests/README.md`](../tests/README.md) | 所有参与者 | 每个测试文件保证了什么，不用逐行读测试 | 现状 | 测试增删或改了保证的行为 |
| [`../learning/`](../learning/) | 用户 | PySide6、pytest 的学习路线和练习 | 参考 | 学习进度变了 |

## 维护节奏

- **每做完一步**：按 [`CLAUDE.md` 第 9 节](../CLAUDE.md#9-做完一步之后) 将执行记录追加到对应的 `*_log/` 当日分卷，并更新相应的计划和测试说明。
- **前后端往来**：讨论、通知、确认、交付写进当天的 `collab/threads/YYYY-MM-DD.md`，主题的开启、结束登记在索引 `collab/threads.md`；定下来的结论同步进 `gui/gui_components.md` 正文、需要时的 `view_types.py`，项目级约定经用户定稿进 `CLAUDE.md`。
- **每完成一个阶段**：把计划里已经做完的部分归档进记录（原文整段搬），计划只留现状和指向记录的链接。
- **第三方复核之后**：复核方在 `reviews/` 追加或新建一份；处理结果按条记进对应的记录，计划里只更新状态和待办。
- **新建文档前先问**：它属于哪个领域，是现状还是记录；能并进已有文档的就不新建。确实要新建，先在 `collab/threads.md` 提议，并登记进本文。

## 旧位置索引

文档整理和改名以后，旧记录、第三方复核里的文字可能还写着旧位置，按下表去新地方找。

| 旧位置 | 现在在哪 |
|---|---|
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
| `ThirdPary_review.md`、`ThirdPary_review_II.md` | [`reviews/third_party.md`](reviews/third_party.md)、[`reviews/third_party_ii.md`](reviews/third_party_ii.md) |
| 指向某个文档行号的链接（如 `GUI_WORK_PLAN.md#L771`） | 搬家时链接已改指新文件，但行号对应的是写下那天的版本。按链接旁的标题找；要看当时原文，用 `git log -- <旧文件>` 找到那天的提交，再 `git show <提交>:<旧文件>` |
