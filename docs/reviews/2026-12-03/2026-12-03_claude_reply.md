# 后端对第三方审阅 2026-12-03 的回复

> 2026-12-03 · 后端（Claude）· 回复 [审阅报告](2026-12-03.md)。
> 前后端的分工和交付记在往来帖 [`2026-12-03-review-fixes`](../../collab/threads/2026-12-03.md)，执行过程见 [GUI 执行记录](../../gui/gui_log/2026-12-03.md#第三方审阅-2026-12-03-的后端修复2026-12-03) 和 [内核步骤 14](../../kernel/kernel_log/2026-12-03.md)。

## 一、核对结论

R1～R5 在本地全部复现，描述准确，全部采纳。用户 12-03 定在这一版提交前修完。R6 中归后端的第 2 项已修，第 5 项记入待办，第 6 项（最大化子窗）确认无需处理；第 1、3、4 项由前端处理。

复现时比报告多看到的两点：

- **R2**：BOM 不只让首格变成文本。pandas 按列推断类型，第 1 列整列都成了字符串（`'3.0'` 也是）。
- **R5**：R3 改成先解码成行、再按行切片后，负的 `skip_lines` 会变成「取最后几行」，比原来「按 0 读」更隐蔽。所以 `skip_lines` 的校验和 R3 一起做了。

## 二、逐条处理

| 编号 | 处理 | 做法 | 测试（改之前都确认失败） |
| --- | --- | --- | --- |
| R1 | ✅ 已修 | `derive_dataset` 的样品清单只收整数，`bool`、浮点报 `TypeError`。`num` 按 `Group` 认的全部写法（单个整数，或整数的列表、元组、`range`、`ndarray`）统一成父样品号列表，查过都在这次选择里再换算。其他写法仍交给 `Group` 报错 | `test_derive_dataset_*`：`bool`、浮点样品清单；五种 `num` 写法的换算；单个整数和 `range` 写法越界 |
| R2 | ✅ 已修 | 文本编码首档改为 `'utf-8-sig'` | `test_read_raw_text_formats` 的 BOM 场景 |
| R3 | ✅ 已修 | 不再用 `sep=None`。先解码成行，跳过开头行后看第一行有内容的数据：制表符 → 分号 → 逗号 → 空白（连续空白算一个，先去掉行首空白；没有空白就是单列），仍交给 `pd.read_csv(engine='python')` 解析，数值推断不变。没有数据行时，文本和 Excel 一律返回 `[]`；`collect` 遇到这样的文件报 `ValueError` 并列出文件名 | `test_read_raw_text_formats`：单列浮点与整数、多空格、行首空白、分号、表头带空格、空文件、跳过全部行；与独立收集器逐字节对照的原测试照旧通过 |
| R4 | ✅ 已修 | `CollectConfig.load` 校验顶层对象、`file_type`、`skip_lines`、`columns` 及每列的 `name`、`col`，类型错报 `TypeError`，取值错报 `ValueError`，缺 `col` 不再按 0 放行。接线层把回填也放进 `try` | `test_config_json` 循环 11 种坏文件；接线测试用报告里的那份配置，确认报「读取配置失败」而不是落到异常钩子 |
| R5.1 | ✅ 已修 | `GroupBuilder.split` 先查 `groups`、`size` 的类型和下界，再处理空样品；组数上界只在样品非空时查，`split([], groups=3) == {}` 不变 | `test_builder_split`：正常样品与空样品各 9 种错误参数 |
| R5.2 | ✅ 已修 | `collect` 的列号、`read_raw` 的 `skip_lines`：非整数（含 `bool`）报 `TypeError`，列号小于 1、`skip_lines` 小于 0 报 `ValueError` | `test_collect_rejects_bad_input` |
| R5.3 | ✅ 已修 | `list_files` 改用 `fnmatchcase`，不区分大小写 | `'*.CSV'`、`'S*.csv'`、`'*.txt'`、`'csv'` 四种写法 |
| R6.1 | 前端 | 组件文件表补登 | — |
| R6.2 | ✅ 已修 | 开着的重排窗口按父数据集登记，父数据集删除时关闭。数据集改名后，开着的编组和重排窗口用同一编号调前端已有的 `set_dataset` 更新来源栏（编号不变时不清草稿），不需要新接口 | `test_reorder_dialog_derives_dataset` 末尾：同一数据集开两个重排窗口和一个编组窗口，改名后三个来源栏都更新，删除后都关闭 |
| R6.3 | 前端 | `_append_group` 线型改取新组自己的 | — |
| R6.4 | 前端 | 独立重排工具改 `'utf-8-sig'`（该文件由前端维护） | — |
| R6.5 | 记待办 | 记在 [GUI 计划](../../gui/gui_plan.md) 第 7 节第 17 条，真遇到同进程重建 `QApplication` 时再改，可与应用层 `app.py` 一起看 | — |
| R6.6 | 无需处理 | 认同报告的实测结论 | — |
| 报告外：组序 | ✅ 已修（前端改信号，后端补测试） | 前端修 R6 时发现，后端复现：Qt 的 `dict` 信号参数会按键排序，重排窗口和批量编组窗口提交的组序丢失，10 组以上时 `10th` 排到 `1st` 前面，自定义组名按字母排，不报错。两个信号的分组参数改为 `object`，接线层不变 | `test_reorder_dialog_derives_dataset`：两个窗口各提交 `2nd, 10th, 1st`，组序不变（改之前收到 `10th, 1st, 2nd`） |

## 三、验证

- 前后端都改完后，全量 701 项通过（原 699，后端新增 `test_read_raw_text_formats`、前端新增线型回归各一条，其余只在原有测试里加场景）。分三段跑：库、预处理与工具排除 `render` 627 项，`render` 8 项单独跑，GUI 66 项。
- Pyright（`src/plotlib src/plotlib_gui src/plotlib_prep tests`）0 错误，Sphinx 严格构建零警告，`sync_api.py --check` 通过。
- 第一次整组跑时，`render` 测试 `test_plotly_one_side_limit_after_other_side_render` 调本机 Chrome 时挂住，单独重跑 6 秒通过，和本次改动无关。GUI 测试收尾的偶发访问冲突仍是 GUI 计划第 7 节第 11 条记的那个。

## 四、请复验时留意

- R3 的分隔符规则是按「第一行有内容的数据」判断。逗号分隔、但单元格文字里带分号的文件会被认成分号分隔，这是有意的取舍（照顾 `1,5;2,3` 这种逗号当小数点的格式），科研数据里很少见。
- `list_files` 对只写 `'csv'`（不带 `*.`）的行为变了：不再按结尾匹配，只匹配名字正好是 `csv` 的文件。主程序的收集向导和保存的配置都用 `*.xxx` 写法，不受影响。
