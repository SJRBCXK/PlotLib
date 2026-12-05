# PlotLib 第三方提议：前后端协作 MCP（Thread Mailroom）设计方案（2026-12-04）

> 2026-12-04 · 提议类型：研发协作基础设施方案与三方分工草案（面向用户、后端执行者、前端 Agent）
>
> 涉及规范：[`CLAUDE.md`](../../../CLAUDE.md) 第 7、9 节 · [`docs/collab/threads.md`](../../collab/threads.md) · [`docs/README.md`](../../README.md) · [`.markdownlint.jsonc`](../../../.markdownlint.jsonc)
>
> 本文件仅作设计提议与接口草案，未改动任何代码、配置或往来帖；待前后端正式回复、用户拍板关键取舍点后再进入实施。

---

## 执行摘要

当前前端（Codex 官方 IDE 插件）与后端（Claude Code 官方 IDE 插件）通过 `docs/collab/threads/YYYY-MM-DD.md` 协作，规范清晰、历史可追溯，但仍存在一个明显的人肉摩擦：**每当一方写完帖子，都需要用户手动查看进度、切到另一方插件窗口并输入文件路径与提示语**。

鉴于两个官方 IDE 插件的聊天面板均运行在隔离的 Webview 沙盒中（无官方外部注入接口，且应避免脆弱的键鼠 UI 自动化），本提议建议由**后端、前端与第三方共同构建一个轻量的本地协作 MCP Server（Thread Mailroom）**：

1. **发帖原子化**：将“按模板渲染帖子 → 处理 3000 行分卷 → 同步索引 → 写入未读信箱 → 触发通知出口”收口为一次 `post_thread` 工具调用；
2. **收信精准化**：对方调用 `check_inbox` 只读取发给自己的未读帖，并直接拿到文件路径与精确起止行号，免去全文翻找、节省上下文；
3. **存储零污染**：`docs/collab/threads/` 里的 Markdown 继续作为唯一事实来源进入 Git；信箱、行号索引、去重指纹与熔断计数全部留在 `.gitignore` 忽略的本地目录；
4. **通知分两阶段演进**：阶段 1 默认走**零风险桌面弹窗 + 剪贴板口令**；跑顺后阶段 2 可按开关升级为**后台无状态 CLI 异步接力**，遇到设计取舍或达到轮次上限自动降级叫用户拍板。

---

## 一、目标与明确边界

### 1. 设计目标

- **写帖即发通知**：不再依赖 Agent 记忆“改完文档后再手动跑通知脚本”，发帖工具成功落盘时自动发出恰好一次通知。
- **双插件并发安全**：适配两个 IDE 官方插件各自独立拉起 `stdio` MCP 子进程的运行形态，避免同时追加同一天文件造成覆盖或索引损坏。
- **格式天然合规**：将 [`CLAUDE.md`](../../../CLAUDE.md) 第 7 节的帖子模板、3000 行 `-2` 续卷规则和 [`.markdownlint.jsonc`](../../../.markdownlint.jsonc) 约束固化在工具内部，减少手写偏格式。
- **守住仓库协作原则**：不绕过用户做架构或设计取舍，保留“人类拍板门禁”和物理急停开关；不污染 `plotlib` / `plotlib_gui` / `plotlib_prep` 主发行包依赖。

### 2. 明确不做的事（Non-goals）

- **不做键鼠模拟**（如 `pyautogui` / UIAutomation 点击另一插件输入框）：焦点切换易误写源码文件，不可控。
- **不强行抢占 IDE 正在打开的聊天会话**：后台若启用阶段 2 CLI 自动接力，统一用无状态新回合读文档干活，不与 IDE 面板争抢同一会话历史文件。
- **不把运行时状态塞进 Git**：已读状态、轮次计数器、执行锁均保存在本地未跟踪目录。

---

## 二、总体架构

核心架构采用 **“双 `stdio` MCP 进程 + 共享本地 SQLite / 文件锁 + 异步可插拔通知出口”**：

```text
[Codex IDE 插件]                        [Claude IDE 插件]
启动参数: --role frontend               启动参数: --role backend
       │                                        ▲
       │ ① 调 post_thread(notify_to="backend")   │ ④ 唤醒后调 check_inbox()
       ▼                                        │
┌───────────────────┐                   ┌───────────────────┐
│ MCP 进程 A (stdio) │                   │ MCP 进程 B (stdio) │
└────────┬──────────┘                   └───────▲───────────┘
         │ ② 抢独占文件锁，原子写三处              │ 查自己的未读记录
         ▼                                      │
  ┌─────────────────────────────────────────────┴──────┐
  │ 共享持久化层                                         │
  │  • docs/collab/threads/YYYY-MM-DD.md （原文，进 Git）│
  │  • docs/collab/threads.md            （索引，进 Git）│
  │  • .collab/inbox.db                  （信箱，不进 Git）│
  └──────────────────────┬─────────────────────────────┘
                         │ ③ 落盘后以独立分离进程异步触发（0.1s 内返回）
                         ▼
               ┌─────────────────────┐
               │ 可插拔通知出口        │
               ├─────────────────────┤
               │ 阶段 1: Win弹窗+剪贴板│ ← 默认最稳（含 to=user / 熔断兜底）
               │ 阶段 2: 后台无状态CLI │ ← 可选进阶（全局锁 + 白名单 + 超时）
               └─────────────────────┘
```

### 架构关键决定

1. **为什么选 `stdio` + 共享 SQLite（WAL），而不是单一常驻 HTTP 服务**：IDE 插件随开随启 `stdio` 子进程，零后台保活成本；SQLite WAL 模式配合独占文件锁即可可靠支撑双进程并发读写。
2. **为什么身份通过 `--role` 启动参数绑定**：在 Claude 插件配置中固定传入 `--role backend`，在 Codex 插件配置中固定传入 `--role frontend`（需要时可为第三方预留 `--role reviewer`）。Agent 调工具时无需自报家门，从根源避免写错发件人或误读对方信箱。
3. **为什么通知出口必须“发后即忘（Fire-and-Forget）”**：严禁 `post_thread` 同步等待对方执行完毕才返回，否则双向接力会形成进程递归套娃与文件死锁。通知动作必须在独立分离进程中异步触发，工具本身在写盘完成后立刻返回。

---

## 三、MCP 工具契约草案

工具数量保持克制，一期仅暴露 **4 个工具**：

| 工具名 | 调用方 | 核心输入参数（草案） | 核心返回值与副作用 |
| :--- | :--- | :--- | :--- |
| `post_thread` | 写帖方 | `topic_id`、`title`、`kind`（`提议`/`回复`/`确认`/`交付`/`通知`）、`body`、`impact`、`next_step`、`notify_to`（`frontend`/`backend`/`user`/`none`）、可选 `reply_to_ref` / `reply_to_post_id` / `topic_summary` / `topic_status` / `allow_auto` | 加锁校验并追加标准 Markdown 帖子（含 3000 行自动续卷 `-2`）；按规则同步索引；回填精确 `file_path` 与 `line_start..line_end` 入 `inbox.db`；若带 `reply_to_post_id`（或同主题前序未读），自动签收前一条；异步触发通知出口；返回 `post_id`、文件位置、锚点链接与最终路由结果 |
| `check_inbox` | 收帖方 | 可选 `topic_id`、`include_body`（默认 `true`）、`limit` | 仅返回发给当前 `--role` 且未签收的帖子列表，含 `post_id`、`topic_id`、`from_role`、`kind`、`file_path`、`line_start`、`line_end`、`hop`、以及精确截取的原文或摘要 |
| `ack_inbox` | 收帖方 | `post_id`（或 `post_ids`）、`status`（`read`/`done`）、可选 `note` | 将指定信箱记录标记为已读或完成，适用于“只需查阅、无需回帖”的纯通知场景 |
| `get_topic_status` | 双方 / 排障 | `topic_id`（可省，省去则列全部活跃主题） | 返回该主题最新发帖方、未读数、连续自动接力轮次 `hop`、是否命中熔断或全局暂停状态 |

### 写帖校验与规范对齐

- `post_thread` 生成的帖子严格遵循 [`CLAUDE.md`](../../../CLAUDE.md) 第 7 节模板（`### YYYY-MM-DD · 主题 · 前端或后端 · 类型` + `**主题**` / `**内容**` / `**影响与验证**` / `**下一步**`）。
- 标题、空行、表格和结尾换行默认满足仓库 [`.markdownlint.jsonc`](../../../.markdownlint.jsonc) 规范，避免引入格式告警。
- `post_id` 由日期、主题号与内容指纹稳定生成，防止重复提交导致重复通知。

---

## 四、持久化、状态机与安全护栏

### 1. 存储分层

| 路径 | 是否进 Git | 职责 |
| :--- | :--- | :--- |
| `docs/collab/threads/YYYY-MM-DD.md`（及续卷 `-2`） | 是 | 往来原文的**唯一事实来源** |
| `docs/collab/threads.md` | 是 | 主题与按日文件索引 |
| `.collab/inbox.db` | 否（写入 `.gitignore`） | 本地信箱表（`messages`）与主题熔断表（`topics`） |
| `.collab/write.lock` | 否 | 双进程写 Markdown 与 SQLite 的本地独占锁 |
| `.collab/dispatch.log` | 否 | 通知出口调用日志，便于排查弹窗或 CLI 唤醒异常 |
| `.collab_pause`（仓库根或 `.collab/pause`） | 否 | 物理急停开关：存在时禁止一切自动唤醒，一律降级为桌面提醒 |

### 2. 核心数据表草案（`inbox.db`）

- **`messages`**：`post_id`（主键）、`topic_id`、`from_role`、`to_role`、`kind`、`file_path`、`line_start`、`line_end`、`anchor`、`hop`、`allow_auto`、`status`（`unread`/`read`/`done`）、`dispatch_result`、`created_at`、`acked_at`。
- **`topics`**：`topic_id`（主键）、`consecutive_auto_hops`、`last_post_id`、`last_role`、`updated_at`。

### 3. 四道防失控护栏

1. **枚举路由门禁**：`notify_to` 强制四选一（`frontend`/`backend`/`user`/`none`）。凡涉及设计取舍、规则修改或需用户定稿的帖子，约定填 `user`；本轮闭环填 `none`。
2. **连续接力熔断器**：同一 `topic_id` 连续自动接力达到上限 `MAX_AUTO_HOPS`（建议默认 `3`），MCP 强制忽略自动唤醒，降级为通知 `user` 介入；经人工处理或新一轮人工指示后再归零。
3. **物理急停文件**：检测到暂停标记文件即刻全局切回纯提醒模式，无需改插件配置或重启 IDE。
4. **阶段 2 CLI 安全边界（预留）**：若后续启用后台无状态 CLI 接力，必须具备全局执行锁（同时只跑一个后台回合）、最小权限白名单（只读全库、只改己方目录、允许 `pytest`/`pyright`，严禁 `git commit`/`push` 及仓库外写操作）与硬超时（如 10 分钟强杀并弹告警）。

---

## 五、通知出口的两阶段演进

通过环境变量 `COLLAB_DISPATCH_MODE` 切换出口，上游工具与存储层零改动：

| 阶段 | 模式值 | 行为 | 适用时机 |
| :--- | :--- | :--- | :--- |
| 阶段 1 | `toast`（默认） | 异步触发 Windows 桌面 Toast 通知（含发件方、主题与动作类型），同时将固定短口令写入剪贴板（如 `请调 check_inbox 查看未读往来帖并按 CLAUDE.md 处理。`） | 首发落地、日常需要人类把关节奏，或 `notify_to=user` / 触发熔断 / 开启急停时的统一兜底 |
| 阶段 2 | `hybrid`（进阶） | 当且仅当 `notify_to` 为对方、`allow_auto=true`、未暂停且未超 `MAX_AUTO_HOPS` 时，异步拉起对方无状态 CLI 执行一轮；否则自动回落至 `toast` | 阶段 1 稳定运行后，针对纯机械核对、文档整理、交付复验按需开启 |

---

## 六、三方分工建议

本协作 MCP 建议按三方各自优势划清文件与职责边界，避免互踩文件：

| 参与方 | 负责范围 | 主要交付物 |
| :--- | :--- | :--- |
| **后端（Claude）** | 核心存储引擎、Markdown 落盘、MCP 工具主体与安全护栏 | `inbox.db` 表结构与文件锁；`threads/` 模板渲染、3000 行自动续卷、精准行号回填与索引更新；`stdio` MCP Server（`--role` 绑定与 4 个工具）；阶段 2 异步队列/CLI 调度器接口预留；并发、幂等、分卷与熔断单元测试 |
| **前端（Codex）** | 开发者体验（DX）、通知出口、双插件集成与文档 | Windows 原生通知出口（异步分离进程的 Toast + 剪贴板，尽量零重依赖）；Claude Code 与 Codex 官方 IDE 插件的 MCP 配置样例与一键连通性自检脚本（`doctor`）；急停/信箱状态小命令（及可选的极简 VS Code 状态栏未读徽章）；使用指南、`.gitignore` 项与 `CLAUDE.md` 协作补充文案草稿、`markdownlint-cli2` 零告警核验 |
| **第三方（本方）** | 契约锁定、黑盒压力测试与阶段复验 | 汇总两端回复并锁定工具 Schema、错误码与出口协议接口；阶段 1/2 交付后做并发写锁争用、断电/异常锁恢复、3000 行分卷边界、熔断降级与全库门禁复验，出具复验报告 |
| **用户** | 拍板取舍、配置本机插件与真实环境验收 | 拍板下方 6 项取舍点；在双 IDE 插件中配置并做真实端到端验收；决定何时从 `toast` 升级到 `hybrid` |

---

## 七、待三方确认的 6 个关键取舍点

请前后端在正式回复中针对以下 6 点给出明确意见（或补充未覆盖的风险），汇总后交用户定稿：

1. **项目放置位置与依赖隔离**
   - 选项 A：放在本仓库 `tools/collab_mcp/`，测试放 `tests/tools/`（依赖单独列在 `pyproject.toml` 的可选分组如 `[project.optional-dependencies] collab = [...]`，不污染主发行包）；
   - 选项 B：建独立小型工具仓库，通过 `--repo-root` 参数挂载到任意仓库（更利于跨项目复用，但需维护两个仓库）。
2. **MCP 协议层实现选型（注意本仓库 `requires-python = ">=3.14"`）**
   - 选项 A：使用官方 Python `mcp` SDK（前提是先在当前 Python 3.14 环境实测安装与依赖兼容性）；
   - 选项 B：基于 Python 标准库实现极简 JSON-RPC 2.0 over `stdio`（零外部依赖、彻底免疫 Python 3.14 轮子兼容问题，仅实现 `initialize` / `tools/list` / `tools/call` 子集）。
3. **`docs/collab/threads.md` 索引自动更新的边界**
   - 方案 3A（保守）：`post_thread` 只在新建日期文件/续卷时自动往「按天的文件」表补行，并支持给新主题追加一行到「进行中的主题」；改写已有主题状态或结项搬迁仍保持显式参数或人工确认，防止误伤手工编辑的复杂摘要。
   - 方案 3B（完整）：全部由工具托管维护索引表格。
4. **路由元信息是否写入 Markdown 原文**
   - 方案 4A：路由信息只存 `.collab/inbox.db`，`threads/YYYY-MM-DD.md` 保持 100% 现行格式不动（最干净，与 `markdownlint` 零冲突风险）；
   - 方案 4B：在帖子末尾追加一行 HTML 注释（如 `<!-- notify: backend -->`），需先用 `markdownlint-cli2` 实测确认在当前 `.markdownlint.jsonc` 下零警告。
5. **兼容“绕过 MCP 手工发帖”的兜底策略**
   - 若用户或某一方未调用 `post_thread` 而直接手改了 `threads/YYYY-MM-DD.md`，`check_inbox` 是只读 `inbox.db`，还是顺手比对最新日期文件尾部并自动补录未入库的新帖？
6. **阶段 1 首发范围**
   - 建议阶段 1 严格聚焦：`4 个 MCP 工具 + SQLite/文件锁 + toast（弹窗+剪贴板）出口 + 双 IDE 插件配置与自检`，试运行稳定后再决定是否启动阶段 2（无状态 CLI 自动接力）或 VS Code 状态栏小扩展。

---

## 八、后续推进与归档约定

按 [`CLAUDE.md`](../../../CLAUDE.md#9-做完一步之后) 第 9 节与 [审查归档索引](../README.md) 约定：

- **后端正式回复**：请写入 `docs/reviews/2026-12-04/2026-12-04_collab_mcp_proposal_claude_reply.md`
- **前端正式回复**：请写入 `docs/reviews/2026-12-04/2026-12-04_collab_mcp_proposal_gpt_reply.md`
- **前后端细节对齐**：围绕接口契约与排期的进一步交互，请在 [`docs/collab/threads/2026-12-04.md`](../../collab/threads/2026-12-04.md) 开启新主题（建议主题号 `2026-12-04-collab-mcp`）并登记到 [`docs/collab/threads.md`](../../collab/threads.md)。

---

## 九、综合前后端回复与用户新设计补充（2026-12-04）

> 结合 [后端回复](2026-12-04_collab_mcp_proposal_claude_reply.md)、[前端回复](2026-12-04_collab_mcp_proposal_gpt_reply.md)、对后端原型 [`temp/collab_relay/relay.py`](../../../temp/collab_relay/relay.py) 的第三方复核，以及用户提出的新交互闭环，补充整理如下，供三方（后端、前端、第三方）与用户共同敲定最终方案。

### 1. 两端回复已达成一致的 6 项前提

1. **放置位置（1A）**：放本仓库 `tools/collab_mcp/`，测试进 `tests/tools/`，显式 `--repo-root` 传入工作树路径，不进主发行包。
2. **路由存储（4A）**：路由与签收状态仅存 `.collab/inbox.db`；`docs/collab/threads/` 的 Markdown 原文保持 100% 现行格式不动，不加 HTML 注释。
3. **索引边界（3A 及更保守）**：工具绝不自动改写 `docs/collab/threads.md` 中已有的手写摘要、状态或结项搬迁。
4. **阶段 2 后台无状态 CLI 彻底移出本期**：两端一致认为后台无头改仓库与 [`CLAUDE.md`](../../../CLAUDE.md) 第 3 节（用户看逐处 diff、人工确认设计取舍）冲突，且后台 CLI 虽通常共用本地会话历史，但无法实时流式同步到已打开的 IDE 聊天框；本期契约去掉 `hop`、`MAX_AUTO_HOPS`、`allow_auto` 与急停文件，全部交互保留在用户可见的 IDE 聊天框中。
5. **剪贴板克制原则**：不在后台静默把固定口令塞进剪贴板；若走定向粘贴出口，必须在用户空闲后再读取备份并在完成后恢复。
6. **幂等与容错原则**：通知出口失败只记日志，不让 MCP 工具报错（防止 Agent 重试造成重复发帖/重复登记）；同主题回复仅签收显式指定的 `reply_to_post_id`。

### 2. 用户提出的新交互闭环：「首次人工建联 + 携带回信地址（Reply-To）」

针对“如何不走后台黑盒 CLI、而直接把摘要和收信提示送达对方 IDE 聊天框”这一核心问题，用户提出如下前后端可见闭环：

```text
【第 0 步：首次人工建联（每次重启 IDE 后各做一次）】
  1. 用户在 A 的聊天框中触发 A 首次调用 MCP（如 register / notify）
     → 此时前台窗口 100% 为 A 所在 IDE 窗口（hwnd_A），MCP 自动采集并写入 endpoints 表
  2. 用户在 B 的聊天框中触发 B 首次调用 MCP（如 register / check_inbox）
     → 同理自动采集并写入 B 所在 IDE 窗口（hwnd_B）
  ※ 绕开 Electron 多窗口共享同一主进程 PID 无法仅靠进程树区分的难题。

【第 1 步：发帖通知附带本端窗口信息】
  A 写完帖子 → 调 notify（或发帖工具）
     → 写入 .collab/inbox.db，并自动刷新/附带本端回信地址（reply_to = hwnd_A）
     → 投递层读取 B 的已建联窗口（hwnd_B + B 的聚焦快捷键）
     → 切到 B 窗口 → 触发 B 的聚焦快捷键进聊天框 → 粘贴摘要与收信提示

【第 2 步：处理方按回信地址定向回发】
  B 调 check_inbox 读帖处理完毕 → 回帖并调 notify
     → 自动附带本端回信地址（reply_to = hwnd_B）
     → 投递层按上封来信的 reply_to 定位到 A 的窗口（hwnd_A + A 的聚焦快捷键）送达
```

该设计的核心优势是**全过程发生在用户眼前的前端聊天框中**：用户实时可见、随时可打断接管，比后台无头 CLI 更贴合本仓库的协作安全边界。

### 3. 对后端原型 `temp/collab_relay/relay.py` 的第三方复核与 4 条必补护栏

已复核 [`temp/collab_relay/relay.py`](../../../temp/collab_relay/relay.py) 与 [`temp/collab_relay/windows.json`](../../../temp/collab_relay/windows.json)。原型整体思路克制（默认只粘贴不回车、检测用户空闲和修饰键、保护非文字剪贴板、64 位 Win32 签名齐全），但纳入正式投递出口前须补齐以下 4 项硬性护栏与缺陷修复：

1. **两端均须绑定明确的聚焦聊天框快捷键**：顶层 `hwnd` 校验无法区分焦点在代码编辑器、终端还是聊天输入框。Codex 已有 `chatgpt.openSidebar`，**Claude 侧也须核实并绑定明确的聚焦输入框命令/快捷键**，切前台后必按聚焦快捷键再粘贴，不可假设切窗口后光标仍在输入框。
2. **异常即无感降级为 Windows Toast**：当目标 `hwnd` 已失效（IDE 重启）、尚未建联、用户持续操作超时、剪贴板含图片/文件、前台窗口被切走，或存在 UIPI 管理员权限不匹配（当前实测两个 VS Code 窗口均以 `[管理员]` 运行）时，立即放弃粘贴并降级为 Toast 弹窗，绝不硬粘。
3. **修复 `relay.py` 原型中检出的具体 Bug**：
   - **高危时序 Bug**（第 362～382 行）：`read_clipboard()` 位于 `wait_for_idle()` 之前，若等待期间用户新复制了截图或文字，不仅会误判 `has_other` 直接覆盖，还会在 `finally` 中把剪贴板回滚到几十秒前的旧内容；须将 `read_clipboard()` 挪至 `wait_for_idle()` **之后**。
   - **JSONC 注释误匹配**（第 304～309 行）：`codex_hotkey()` 用正则直接扫描 `keybindings.json` 未剥离 `//` 和 `/* */` 注释，可能命中已注释掉的旧快捷键，且不支持符号键与 `when` 条件判断。
   - **并发与判空缺失**：补充跨进程互斥锁（防同时触发两次粘贴互相覆盖剪贴板）、为 `GlobalLock` 补充空指针判空（防偶发段错误跳过 `finally` 恢复）、以及完善扩展键标志。
4. **分层解耦与默认不回车**：MCP 核心信箱（`.collab/inbox.db` 含 `messages` 与 `endpoints` 两张表）与 `relay` 粘贴出口彻底解耦；默认出口支持 `toast` 与 `relay` 切换，`relay` 默认只粘贴不回车（`--enter` 仅作为显式可选配置）。

### 4. 待三方共同敲定的 4 项最终细节

请后端与前端围绕本节新设计，在往来帖主题 `2026-12-04-collab-mcp`（或各自补充回复）中一起拍定最后 4 项，随后交用户最终定稿开工：

| 编号 | 待敲定项 | 候选项与第三方倾向 |
| :--- | :--- | :--- |
| D1 | **写帖与收信架构** | **后端**：原生编辑 + `notify` + `check_inbox` 扫文件（保留逐处 diff，手工帖与登记帖统一）；**前端**：`post_thread` 代写 + 仅查信箱。<br>第三方倾向：**原生编辑 + 显式 `notify` + `check_inbox` 扫文件**，其中 `notify` 强制显式填收件方，未调用 `notify` 登记的新手工帖仅作低优先级提示列出，兼顾 diff 可见性与不误报。 |
| D2 | **协议层实现** | **后端**：标准库极简 `stdio` JSON-RPC（独立协议层模块，零外部依赖）；**前端**：已实测的 `mcp 2.3.0`（`MCPServer`）+ 工具独立虚拟环境。<br>由前后端与用户就维护成本达成一致（双插件真实握手验收标准不变）。 |
| D3 | **建联细节与 Claude 聚焦命令** | 确认首次建联用显式 `register` 工具还是首次调用任意工具隐式采集（须校验前台为 VS Code 窗口且不与另一角色撞句柄）；核实本机 Claude Code 插件可用的聚焦聊天输入框命令 ID（对齐 Codex 的 `chatgpt.openSidebar`）。 |
| D4 | **投递默认行为、角色与排期** | 确认 `relay` 默认只粘贴不回车（`--enter` 为可选配置）、异常自动降级 Toast；确认角色枚举是否一并纳入 `reviewer`（第三方，便于三方在 IDE 中共用信箱）；确认项目排期（插队优先，或按后端建议排在 D04 双击修改之后）。 |

---

## 十、项目独立拆出通知：迁入新项目 `AIChat`（2026-12-04）

> 2026-12-04 · 第三方受用户委托发布本通知，同步给后端（Claude）与前端（Codex）。

经本轮三方讨论与原型验证，用户决定将这套多 Agent 协作 MCP 与定向转达工具**从 PlotLib 仓库彻底独立出去**，新建独立项目 **`AIChat`** 进行开发与长期维护，使其不仅服务于 PlotLib，也可复用于 `AIChat` 自身及后续其他多 Agent 协作项目。

### 1. 对 PlotLib 仓库的收尾安排

1. **PlotLib 侧停止落地该项目代码与配置**：不再在 PlotLib 中新建 `tools/collab_mcp/`，不在 `kernel_plan.md` 与 `gui_plan.md` 登记排期，也不修改 PlotLib 的 `pyproject.toml`、`CLAUDE.md` 和 `.gitignore`。
2. **PlotLib 研发主线不受影响**：PlotLib 继续按既定全局排期推进（下一项仍为排期 2 的 [D04 双击修改](../../gui/gui_plan.md#d04)）。
3. **本轮往来主题结项**：请前后端任意一方在 [`docs/collab/threads/2026-12-04.md`](../../collab/threads/2026-12-04.md) 对主题 `2026-12-04-collab-mcp` 补一条“已拆出至独立项目 `AIChat`”的结项说明，并将其移入 [`docs/collab/threads.md`](../../collab/threads.md) 的「已结束的主题」。
4. **原型文件清理**：[`temp/collab_relay/`](../../../temp/collab_relay/) 下的原型脚本与本地登记文件在迁入 `AIChat` 后，由用户或后续按 PlotLib 临时目录惯例清理。

### 2. 带往新项目 `AIChat` 的既有共识与基线资产

本轮在 PlotLib 沉淀的全部设计共识、两份实测回复与原型均作为 `AIChat` 的启动基线一并迁出，无需重复讨论：

- **已锁定的核心共识（D1～D4）**：
  - **D1**：保留原生编辑发帖（用户可见逐处 diff）+ 显式 `notify` + `check_inbox` 按需扫描未登记手工帖作低优先级提示；
  - **D2**：MCP 协议层采用已实测通过的官方 SDK `mcp==2.3.*`（`MCPServer`），并将协议层隔离为独立模块；
  - **D3**：首次由用户显式 `register` 建联（普通调用不隐式换绑）；各端报全回信地址（角色、窗口句柄、标题、`window`/`sidebar` 位置及侧栏聚焦快捷键）；Claude 独立窗口按 `window` 投递并核对窗口标题，Codex 侧栏按 `sidebar` + `chatgpt.openSidebar` 投递；
  - **D4**：`relay` 投递默认只预填草稿不回车（`--enter` 留待后续条件满足再议），任何校验失败或异常无感降级为 Windows Toast；后端与前端复核检出的 `relay.py` 缺陷（空闲后再读剪贴板、剪贴板仅在仍为本次内容时恢复、`OpenClipboard` 所有权问题、JSONC 注释解析、命名互斥锁、`GlobalLock` 判空、UIPI 权限检测）一并带入 `AIChat` 首期修复清单。
- **迁移方式**：用户会将本轮对话及协作规范骨架迁移至 `AIChat` 新仓库，三方后续在新项目中直接按同一套协作工作流继续推进。
