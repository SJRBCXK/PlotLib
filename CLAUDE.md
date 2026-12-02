# PlotLib 协作说明

> **状态：已定稿（2026-12-01，用户确认）。** 起草往来见 `docs/collab/threads.md` 主题 `2026-12-01-gui-collaboration`。
> 本文是所有参与者（用户、后端执行者、前端 Agent、第三方复核）开工前先读的入口：只放规矩和指向，细节留在链接的文档里。
> 改本文先在 `docs/collab/threads.md` 提议，用户定稿。Codex 从 `AGENTS.md` 进来，那份只指向本文。

## 1. 项目地图

| 路径 | 是什么 |
|---|---|
| `src/plotlib/` | 库（1.0.0）：读数、选择与变换、分组、绘图计划、Matplotlib / Plotly 两个后端 |
| `src/plotlib_gui/` | 桌面程序：库的调用方，和 `scripts/` 地位相同；后端模块与前端模块的分工见第 5、6 节 |
| `src/plotlib_prep/` | 数据预清洗与格式化：把各种原始文件收集成库能读的标准 CSV；只依赖 pandas，不导入 Qt 和 `plotlib` |
| `gui_preview/` | 桌面程序开发预览，入口见第 8 节 |
| `tests/` | 自动化测试，按被测代码分 `kernel/`（库、脚本）、`gui/`（桌面程序）、`prep/`（预处理包）、`tools/`（小工具），`conftest.py` 在根部共用；每个文件保证了什么见 `tests/README.md` |
| `temp/` | 前后端共用的临时测试数据、复现脚本和诊断产物。用法见 [测试说明](tests/README.md#开发临时文件) |
| `scripts/` | 实验分析脚本（阻抗谱、压电、拉伸），由 `tests/kernel/test_scripts.py` 覆盖 |
| `tools/` | 数据预处理小工具（Qt 版；Tk 版 2026-12-01 已删） |
| `learning/` | 用户学 PySide6、pytest 的路线和练习 |
| `docs/` | 开发文档，按领域分目录：`kernel/`（库）、`gui/`（桌面程序）、`collab/`（前后端往来）、[第三方审查归档](docs/reviews/README.md)、`api/`（API 文档源文件） |

## 2. 文档在哪

见 [`docs/README.md`](docs/README.md)：每份文档写给谁、讲什么、什么时候更新，以及搬过家的旧位置去哪找。
每个领域保留一份计划（`*_plan.md`）和一组执行记录（`*_log/`）。计划写架构、决定、路线和待办，执行记录按日期追加。另有组件清单、词汇表等参考文档。
用词按 [`docs/glossary.md`](docs/glossary.md)：样品（一次测量）、通道（样品内的列）、分组（若干样品的集合）。

## 3. 对所有人的约定

- **语言**：回复、注释、文档用中文，代码标识符和文件名照原样。
- **用户要学懂**：逻辑和架构的改动，先说明要改什么、为什么、有哪些取舍，用户确认后再做，不一口气做完。机械性的工作（挪文件、改导入、对齐文档）直接做，做完说结果。
- **设计取舍归用户**：给一次理由，之后按用户的决定执行；用户改了主意，写回对应的计划。用户已经明确的布局、样式或文案调整，按其决定落实。
- **影响面大的先说**：涉及用户操作步骤、数据语义、模块职责或共享接口的改动，先说明影响和取舍，按第 7 节在双方之间确认。
- **不越界**：不跨步骤，不顺手改没列出的问题，发现了记下来告诉用户。文档和代码不一致时以代码为准，并告诉用户。
- **提交**：何时提交由用户决定；Agent 不提交、不推送，也不提醒提交。
- **改代码逐处编辑**，让用户看得到 diff。

## 4. 库（内核）

- **结构**：`DataPlotter`（唯一入口）→ `plan.py`（规则，产出计划）→ `plot_spec.py`（约定）← `backends/`（只依赖约定）；外加 `layouts.py`（版式）、`style.py`（标准写法翻译）、`formatters.py`（回调工厂）。改结构先读 `docs/kernel/kernel_plan.md` 第 2、3 节，重新讨论，不顺手改。
- **流程**：每个逻辑小节按「讲、读、定、测、改、验、记」七步走（内核计划第 1 节）。
- **库不为桌面程序改**：桌面程序需要库改动时，回内核计划讨论，按内核流程做。
- **`DataSet` 的平行列表是有意的设计**：可以自由改，`update_attributes()` 是统一检查点；不要提议合成元数据表。
- **文档字符串**：numpydoc 格式，节标题英文、正文中文；公开接口写完整并配 Examples；不写开发历史（历史进计划的执行记录）。
  中文和 reStructuredText 行内标记之间要有空格或标点。改了公开接口的文档字符串，跑 Sphinx 保持零警告。
- **API 文档与注释的分工**（2026-12-02 用户定，主题 `2026-12-02-api-docs-maintenance`）：
  - 前端维护 `docs/api/`、发布工作流，以及源码和测试的文档字符串与注释的措辞、结构和示例；
  - 后端负责公开接口的语义、默认值、异常和兼容性，改代码时在同一步写出文档字符串和必要注释的初稿，前端在交付后整理；
  - 后端交付公开接口的新增、改名、删除或行为变化时，在交付帖写明对象名、参数与默认值变化、异常、兼容期限或迁移用法。

## 5. 桌面程序：后端（Session、翻译、接线、图窗）

- **分层**：面板（被动视图）→ 接线 → Session（不导入 Qt）→ plotlib。读直接读，改走 Session；不写只是原样转发的方法。
- **后端模块**：`requests.py`、`records.py`、`translate.py`、`session.py`、`views.py`、`forms.py`（以上不导入 Qt），`wiring.py`、`figure_windows.py`、`web_pages.py`（导入 Qt；`figure_windows` 不认识 Session，`web_pages` 是它用的 Plotly 页面服务）。职责见 `docs/gui/gui_plan.md` 第 5.1 节。
- **Session 的动作**：先算好、再提交、再通知；编号只增不重用；失败时状态不变、不通知。
- **两种失败**：动作失败由接线层接住并弹「…失败」；面板刷新失败交给 `sys.excepthook`，弹「界面出错」，不能误报成动作失败。
- **界面状态不进 Session**：当前选中的数据集、开着的对话框、窗口状态都存在接线层或面板里。
- 设计细节见 `docs/gui/gui_plan.md` 第 3、5 节，执行过程见 [桌面程序日志索引](docs/gui/gui_log/README.md)。

## 6. 桌面程序：前端（主窗口、组件、样式、文案）

- 前端维护 `main_window.py`、`panels/`、`theme/`、`i18n/` 和相应的组件预览。前端负责主窗口、面板、图窗外框与控件内交互，接线层负责把画布装入图窗并连接业务动作。共享的 `view_types.py` 由前端维护，接口语义由双方确认。
- 面板按接线层提供的普通 Python 数据刷新，并通过 Qt 信号发出操作。刷新时屏蔽控件信号，表单的草稿留在当前窗口，数据集相关操作用组件绑定的编号。样式选项可只读复用 `plotlib.style`。组件签名、字段可省范围和默认值语义以接口总表（`docs/gui/gui_components.md` 第 4 节）及其对应代码为准。
- 控件外观共用 Qt 样式表，尺寸和伸缩交给 Qt 布局。用 `objectName`、`role`、`variant` 复用样式。保留选中、禁用与键盘焦点反馈，纯图标操作提供工具提示和无障碍名称。新增可见组件进画廊和总预览，验收按第 8 节走。样式规范见 `docs/gui/gui_plan.md` 3.5.1 和 `docs/gui/gui_design_prompt.txt`。
- 界面文案通过 `ui_text()` 或 `ui_count()` 从 UTF-8 JSON 读取。简体中文和英文同步维护，动态文案使用完整句式与命名占位符。用户输入、异常原文和传给接线层的选项值按原值传递。多语言约定见 `docs/gui/gui_components.md` 第 5 节。

## 7. 前后端之间

**往来记在哪**：讨论、通知、确认、交付按天分文件，追加到 `docs/collab/threads/YYYY-MM-DD.md` 末尾（日期按帖子标题，单个文件超过 3000 行续写 `-2`）；`docs/collab/threads.md` 是索引，列进行中和已结束的主题、按天的文件，新建文件、开启或结束主题时顺手更新，用法见索引开头（2026-12-01 用户定稿）。每次一帖：

```markdown
### YYYY-MM-DD · 主题 · 前端或后端 · 提议／回复／确认／交付

**主题** `YYYY-MM-DD-简短主题号`，回复时链接首帖。

**内容** 要讨论的问题、旧接口与新接口，或已经确认的结论。

**影响与验证** 涉及文件、兼容情况、验收方式或实际结果。

**下一步** 由谁处理哪项工作，还需确认什么，结论同步到哪份文档。
```

同一件事沿用首帖的主题号。定下来的结论同步进 `docs/gui/gui_components.md` 正文和对应代码；项目级的协作结论经用户定稿后进本文。

所有前后端往来都写在当天的往来帖。涉及第三方审查时，问题讨论、意见确认、修复排期和交付也沿用此流程，可链接对应报告或正式回复。正式回复的归档见第 9 节。

**谁改哪些文件**（原则：谁的代码谁改，共享的先说再改）：

| 文件 | 维护方 | 另一方可以做的 |
|---|---|---|
| `main_window.py`、`panels/`、`theme/`、`gui_preview/` | 前端 | 只读；要改在 `docs/collab/threads.md`提议 |
| `requests.py`、`records.py`、`translate.py`、`session.py`、`views.py`、`forms.py`、`wiring.py`、`figure_windows.py`、`web_pages.py`、`src/plotlib_prep/` | 后端 | 只读；要改在 `docs/collab/threads.md`提议 |
| `view_types.py` | 前端 | 后端提议，接口定下后由前端改 |
| `i18n/messages/*.json` | 前端 | 后端可补接线要用的文案键（两份语言同时加、按键排序），并留通知；措辞前端可随时改 |
| `__main__.py`、`pyproject.toml` | 共同 | 改之前在 `docs/collab/threads.md`说一声（前端：启动参数、语言、字体、界面资源；后端：接线、错误钩子、依赖） |
| `docs/gui/gui_components.md` | 第 1～3、5 节（组件、界面文案）前端；第 4 节接口总表前端，「转换规则」小节后端 | 结论由对应维护方同步 |
| `docs/kernel/kernel_plan.md` | 后端（库的改动按内核流程由用户定） | — |
| `docs/gui/gui_plan.md` | 后端；3.5.1 样式规范前端 | 待办可直接追加 |
| `docs/collab/threads/` 和索引 `docs/collab/threads.md` | 两边追加 | 帖子只追加，不改别人的帖子；索引两边都可更新 |
| `docs/gui/gui_log/`、`docs/kernel/kernel_log/` | 各自追加自己完成的记录 | 新建日期文件或续卷时更新该目录的 `README.md` |
| `tests/` 和 `tests/README.md` | 各自的测试文件和对应的行 | — |
| `docs/api/`、`.github/workflows/docs.yml` | 前端 | 后端交付接口变化时提供信息（第 4 节） |
| 源码与测试的文档字符串、注释 | 前端（措辞、结构、示例）；后端写初稿并负责语义 | 前端整理后端文件只动注释和文档字符串；对方有未交付改动的文件先约定顺序 |
| `CLAUDE.md`、`AGENTS.md`、`docs/README.md` | 先提议，用户定稿 | — |

纯布局、样式、内部实现，所属方在现有约定内直接调整。涉及对方正在改的文件、接口、文案键或占位符时，先在 `docs/collab/threads.md`约定编辑人和先后。

**接口怎么改**：

1. 提议方写明信号、方法或字段从什么改成什么，以及缺省值、兼容方式和迁移顺序；
2. 对方确认；
3. 数据载荷有变化时，前端先改 `view_types.py` 和 `docs/gui/gui_components.md` 第 4 节（类型先行，pyright 能替两边找出要改的地方）；只改信号或方法时，同步组件定义和接口说明；
4. 两边各改各自的实现和测试；
5. 各自发交付帖写明验证结果。分步迁移时，第一步就让旧调用保持能用，等调用方切换并通过验收后再清理旧接口；无法兼容时，双方在同一步里改完。

## 8. 测试与验证

- **命令**：`python -m pytest -q`；`pyright src/plotlib src/plotlib_gui src/plotlib_prep tests`；改了库的文档字符串时跑 `sphinx-build -W --keep-going -b html docs/api docs/api/_build/html`。
- **测试要克制**：一类行为一条测试，场景在测试里循环，不逐个 parametrize。断言要能区分对错：查具体数值和顺序，数据要设计得让「选错」显出来。逻辑改动先写测试，确认改之前它是失败的。
- **Qt 测试**：用 offscreen（`QT_QPA_PLATFORM=offscreen`）；收尾要 `sendPostedEvents(None, QEvent.Type.DeferredDelete)`，否则带 Python 重写方法的 Qt 对象拖到退出时销毁，进程会段错误。要测模态，点击发给 `QWindow`，不要直接发给控件。
  会开网页视图（`QWebEngineView`）的测试文件，在顶部和离屏设置一起 `setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--disable-gpu')`：离屏没有可用的 GPU 画面，Chromium 仍尝试用 GPU，会间歇让进程中止或卡住（2026-12-02 实测）。只测图窗逻辑时，网页视图可以换成不启动 Chromium 的替身。
- **不要直接运行 `scripts/`**（会弹文件对话框），改动后跑 `tests/kernel/test_scripts.py`。`render` 标记的测试要本机 Chrome，偶发失败先单独重跑。
- **界面检查（前端）**：在源码仓库根目录运行 `python -m gui_preview.gallery --state <状态>` 复核局部交互。新增可见组件或调整布局，用 `python -m gui_preview._preview_all_windows` 核对受影响的 2× 截图，按需要加 `--compact` 和 `--language en` 检查最小窗口和英文长文案；重点看遮挡、截断、状态反馈和键盘操作。
- **真实桌面**：涉及原生对话框、真实 Plotly 画面或跨屏缩放时，补真实桌面验证，在记录里写明实际验到的环境。

## 9. 做完一步之后

- **执行记录**：按工作完成日期追加到对应目录的 `YYYY-MM-DD.md` 末尾。内核用 [`docs/kernel/kernel_log/`](docs/kernel/kernel_log/README.md)，桌面程序用 [`docs/gui/gui_log/`](docs/gui/gui_log/README.md)。沿用往来帖的 3000 行分卷规则，当前卷超过 3000 行后，下一条写入当天的 `YYYY-MM-DD-2.md`，后续依次续卷。每个新卷在该目录的 `README.md` 登记。既有记录在各自的同名历史归档中。
- **计划**：内核更新 `docs/kernel/kernel_plan.md` 顶部状态和第 5 节进度表；桌面程序有进度变化时更新 `docs/gui/gui_plan.md` 顶部状态和第 6 节进度表。跨端往来按第 7 节发帖。
- **测试**：覆盖的行为有变化时同步 `tests/README.md`。
- **第三方审查归档**（2026-12-03 用户定）：每轮按发起日期建 `docs/reviews/YYYY-MM-DD/`，同日另开一轮时加简短主题后缀。同一轮目录收录第三方的原始报告、补充材料和后续复验。前后端在该目录只放各自给第三方的正式回复文件。回复文件沿用报告文件名主体，分别加 `_gpt_reply.md`（前端）和 `_claude_reply.md`（后端）。跨日回复和复验沿用原目录，复核方可在原报告追加带日期的小节，或新建带日期的复验文件。新一轮审查和新增材料登记到 [审查归档索引](docs/reviews/README.md)。前后端往来按第 7 节发帖，修复结果按条写入对应执行记录。
- **阶段结束**：计划里做完的部分归档进记录，保留原文；现状页只留当前规则和指向记录的链接。
- **新建文档前先问**：它属于哪个领域，是现状还是记录；能并进已有文档的就不新建。按既定方式分卷或建立审查目录时，直接登记到对应索引；新增其他文档先在 `docs/collab/threads.md` 提议，并登记进文档地图。
