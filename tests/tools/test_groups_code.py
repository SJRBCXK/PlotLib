"""验证 Qt 重排工具生成的脚本分组配置。

执行生成的代码并用其创建实际分组，检查样品成员和标准样式。

  - 生成的代码能直接执行，得到的配置能被 Group 接受（单样品组和多样品组）；
  - 线型是标准写法（见 src/plotlib/style.py）：前 4 组依次为
    'solid' / 'dash' / 'dashdot' / 'dot'，之后是自定义虚线 (on, off)。

运行方式（在项目根目录 PlotLib/ 下）：
    python -m pytest tests/tools/test_groups_code.py -v
"""
import numpy as np
import pytest

from plotlib.dataset import DataSet
from plotlib.group import Group

# 9 个分组时期望的线型：前 4 组用标准词，之后是循环生成的自定义虚线
EXPECTED_LINESTYLES = ['solid', 'dash', 'dashdot', 'dot',
                       (3, 5), (5, 7), (7, 9), (3, 11), (5, 5)]


def make_data(sample_count):
    ds = DataSet()
    for sample in range(sample_count):
        ds.expandata(DataSet().form_array(np.ones(2), [f'S{sample}'], ['x'], sample))
    return ds


def run_groups_code(code, sample_count):
    """执行生成的代码，用得到的 groups 建一个 Group（不合法会在这里报错）。"""
    namespace = {}
    exec(code, namespace)
    return Group(make_data(sample_count), namespace['groups'])


def linestyles(groups):
    return [groups.linestyle(name) for name in groups.names]


def test_qt_groups_code_is_standard():
    """工具输出的标准线型、组名和成员可直接由 Group 读取。"""
    pytest.importorskip('PySide6')
    from tools.data_reorder_qt import ReorderLogic

    # 9 组：第一组有两个样品（顺序即角色，按书写顺序保留），其余各一个
    user_groups = [[1, 0]] + [[i] for i in range(2, 10)]
    groups = run_groups_code(ReorderLogic.generate_groups_code(user_groups), 10)
    assert linestyles(groups) == EXPECTED_LINESTYLES
    assert groups.names[:4] == ['1st', '2nd', '3rd', '4th']
    assert groups.sample_ids('1st') == [1, 0]


# 组名是从 1 开始的序数词；11 ~ 13 是特例（eleventh、twelfth、thirteenth），21 ~ 23 又回到 st / nd / rd
EXPECTED_ORDINALS = {0: '1st', 1: '2nd', 2: '3rd', 3: '4th', 9: '10th',
                     10: '11th', 11: '12th', 12: '13th',
                     20: '21st', 21: '22nd', 22: '23rd', 100: '101st', 110: '111th'}


def test_ordinal_names():
    """检查常见编号和特殊尾数的英文序数词组名。"""
    pytest.importorskip('PySide6')
    from tools.data_reorder_qt import ReorderLogic

    count = max(EXPECTED_ORDINALS) + 1
    groups = run_groups_code(ReorderLogic.generate_groups_code([[i] for i in range(count)]), count)
    qt_names = {i: groups.names[i] for i in EXPECTED_ORDINALS}
    assert qt_names == EXPECTED_ORDINALS
