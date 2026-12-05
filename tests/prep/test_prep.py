"""数据预处理包 ``plotlib_prep``：多文件收集成 ``Dataloader`` 能读的标准 CSV。

期望输出由 ``tools/data_collector_qt.py`` 的逻辑层（``DataLoader`` + ``DataProcessor``）对同样的原始文件生成，
逐字节对照，保证迁移后产物不变。
"""
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

import numpy as np
import pandas as pd
import pytest

import plotlib_prep
from plotlib.dataloader import Dataloader
from plotlib_prep import CollectConfig, collect, list_files, read_raw, write_table

# 原始文件：CSV 带两行仪器信息；TXT 以制表符分隔，一个 UTF-8 一个 GBK；文件长短不一
RAW_TEXT = {
    'csv': {
        'S2.csv': 'Instrument,XYZ\nDate,2026-12-01\n1,10,100\n2,20,200\n3,30,300\n'.encode(),
        'S10.csv': 'Instrument,XYZ\nDate,2026-12-01\n1.5,15,150\n2.5,25,250\n'.encode(),
        'a1.csv': 'Instrument,XYZ\nDate,2026-12-01\n7,70,700\n8,80,800\n9,90,900\n'.encode(),
        'B.CSV': 'Instrument,XYZ\nDate,2026-12-01\n4,40,400\n5,50,500\n6,60,600\n'.encode(),
        'notes.txt': b'not collected\n',
    },
    'txt': {
        'u8.txt': '时间\t电压\t电流\n0.1\t1.1\t11\n0.2\t1.2\t12\n'.encode('utf-8'),
        'gb.txt': '时间\t电压\t电流\n0.3\t1.3\t13\n0.4\t1.4\t14\n0.5\t1.5\t15\n'.encode('gbk'),
    },
}
RAW_XLSX = {
    'x2.xlsx': [['time', 'volt', 'amp'], [1, 0.5, 5], [2, 0.6, 6]],
    'x1.xlsx': [['time', 'volt', 'amp'], [3, 0.7, 7], [4, 0.8, 8], [5, 0.9, 9]],
}

# (文件夹, 文件类型, 跳过行数, 通道, 期望的文件顺序, 现工具的输出行)
CASES = [
    ('csv', '*.csv', 2, [('电压 (V)', 3), ('时间 (s)', 1)], ['B.CSV', 'S10.csv', 'S2.csv', 'a1.csv'], [
        'B.CSV,电压 (V),时间 (s),S10.csv,电压 (V),时间 (s),S2.csv,电压 (V),时间 (s),a1.csv,电压 (V),时间 (s)',
        ',400,4,,150.0,1.5,,100,1,,700,7',
        ',500,5,,250.0,2.5,,200,2,,800,8',
        ',600,6,,,,,300,3,,900,9',
    ]),
    ('txt', '*.txt', 1, [('电流 (mA)', 3), ('时间 (s)', 1)], ['gb.txt', 'u8.txt'], [
        'gb.txt,电流 (mA),时间 (s),u8.txt,电流 (mA),时间 (s)',
        ',13.0,0.3,,11.0,0.1',
        ',14.0,0.4,,12.0,0.2',
        ',15.0,0.5,,,',
    ]),
    ('xlsx', '*.xlsx', 1, [('volt', 2), ('missing', 9)], ['x1.xlsx', 'x2.xlsx'], [
        'x1.xlsx,volt,missing,x2.xlsx,volt,missing',
        ',0.7,,,0.5,',
        ',0.8,,,0.6,',
        ',0.9,,,,',
    ]),
]


def make_raw_folders(root: Path) -> None:
    """在 *root* 下建 csv、txt、xlsx 三个原始数据文件夹。"""
    for kind, files in RAW_TEXT.items():
        (root / kind).mkdir()
        for name, data in files.items():
            (root / kind / name).write_bytes(data)
    (root / 'xlsx').mkdir()
    for name, rows in RAW_XLSX.items():
        pd.DataFrame(rows).to_excel(root / 'xlsx' / name, header=False, index=False)


def expected_bytes(lines: list[str]) -> bytes:
    return ('﻿' + ''.join(line + '\r\n' for line in lines)).encode('utf-8')


def test_collect_matches_current_tool(tmp_path):
    """收集结果符合既有 CSV 格式。再次扫描时排除已经写出的文件。"""
    make_raw_folders(tmp_path)
    for kind, file_type, skip_lines, channels, order, lines in CASES:
        folder = tmp_path / kind
        output = folder / 'data_Set.csv'
        for exclude in ([output], [str(output)]):        # 第二遍时产物已在文件夹里
            files = list_files(folder, file_type, exclude=exclude)
            assert [path.name for path in files] == order, kind
            write_table(collect(files, channels, skip_lines=skip_lines), output)
            assert output.read_bytes() == expected_bytes(lines), kind

    # 文件名通配支持固定前缀，且不区分大小写。
    patterns = [('*.CSV', ['B.CSV', 'S10.csv', 'S2.csv', 'a1.csv', 'data_Set.csv']),
                ('S*.csv', ['S10.csv', 'S2.csv']),
                ('*.txt', ['notes.txt']),
                ('csv', [])]                              # 无通配符时匹配完整文件名。
    for pattern, expected in patterns:
        assert [path.name for path in list_files(tmp_path / 'csv', pattern)] == expected, pattern


def test_collected_table_reads_back(tmp_path):
    """产物用库的 Dataloader 读回：样品名是文件名，单位是通道标签，数值对得上，短文件补 NaN。"""
    make_raw_folders(tmp_path)
    output = tmp_path / 'collected.csv'
    files = list_files(tmp_path / 'csv', '*.csv')
    write_table(collect(files, [('电压 (V)', 3), ('时间 (s)', 1)], skip_lines=2), output)

    dataset = Dataloader(columns_per_sample=3).load_data(output)
    assert dataset.names == ['B.CSV', 'B.CSV', 'S10.csv', 'S10.csv', 'S2.csv', 'S2.csv', 'a1.csv', 'a1.csv']
    assert dataset.units == ['电压 (V)', '时间 (s)'] * 4
    expected = np.array([[400, 4, 150.0, 1.5, 100, 1, 700, 7],
                         [500, 5, 250.0, 2.5, 200, 2, 800, 8],
                         [600, 6, np.nan, np.nan, 300, 3, 900, 9]])
    np.testing.assert_array_equal(dataset.data, expected)


def test_read_raw_text_formats(tmp_path):
    """验证文本分隔、UTF-8 BOM 处理和跳行后的空输入。

    按首个非空数据行确定分隔符。连续空白合为一个分隔符，单列数字保留为一列。
    带 BOM 的文件首列仍读为数值，跳行后无数据时返回空列表。
    """
    cases = [  # (文件名, 内容, 跳过行数, 期望)
        ('bom.csv', '1.0,2.0\n3.0,4.0\n'.encode('utf-8-sig'), 0, [[1.0, 2.0], [3.0, 4.0]]),
        ('one.csv', b'1.0\n2.0\n3.0\n', 0, [[1.0], [2.0], [3.0]]),
        ('ints.csv', b'10\n20\n30\n', 0, [[10], [20], [30]]),
        ('spaces.txt', b'1.0   2.0\n3.0   4.0\n', 0, [[1.0, 2.0], [3.0, 4.0]]),
        ('indent.txt', b'  1.0  2.0\n  3.0  4.0\n', 0, [[1.0, 2.0], [3.0, 4.0]]),
        ('semi.csv', b'1;2\n3;4\n', 0, [[1, 2], [3, 4]]),
        ('header.txt', b'time volt amp\n1\t2\t3\n', 1, [[1, 2, 3]]),     # 表头里的空格不算数
        ('empty.csv', b'', 0, []),
        ('skipped.csv', b'1,2\n3,4\n', 5, []),
    ]
    for name, content, skip_lines, expected in cases:
        path = tmp_path / name
        path.write_bytes(content)
        assert read_raw(path, skip_lines=skip_lines) == expected, name


def test_config_json(tmp_path):
    """配置读写沿用现工具的 JSON 格式并加 skip_lines；旧文件没有 skip_lines 时按 0。"""
    old = tmp_path / 'old.json'
    old.write_text(json.dumps({'file_type': '*.txt', 'columns': [{'name': '电压 (V)', 'col': 2},
                                                                 {'name': '时间 (s)', 'col': 1}]}), encoding='utf-8')
    config = CollectConfig.load(old)
    assert config == CollectConfig(file_type='*.txt', channels=[('电压 (V)', 2), ('时间 (s)', 1)], skip_lines=0)

    saved = tmp_path / 'saved.json'
    CollectConfig(file_type='*.xlsx', channels=[('电流 (mA)', 3)], skip_lines=4).save(saved)
    assert json.loads(saved.read_text(encoding='utf-8')) == {
        'file_type': '*.xlsx', 'skip_lines': 4, 'columns': [{'name': '电流 (mA)', 'col': 3}]}
    assert '电流' in saved.read_text(encoding='utf-8')            # 中文原样写出，不转义
    assert CollectConfig.load(saved) == CollectConfig(file_type='*.xlsx', channels=[('电流 (mA)', 3)], skip_lines=4)

    # 加载阶段校验 JSON 结构、字段类型和取值范围。
    bad_files = [
        ([1, 2, 3], TypeError),                                                   # 顶层不是对象
        ({'file_type': 123}, TypeError),
        ({'skip_lines': 'two'}, TypeError),
        ({'skip_lines': True}, TypeError),                                        # bool 不算整数
        ({'skip_lines': -5}, ValueError),
        ({'columns': {'name': 'V'}}, TypeError),                                  # columns 不是列表
        ({'columns': ['V']}, TypeError),                                          # 列不是对象
        ({'columns': [{'name': 99, 'col': 1}]}, TypeError),
        ({'columns': [{'name': 'V', 'col': '1'}]}, TypeError),
        ({'columns': [{'name': 'V'}]}, ValueError),                               # 源列号是必填字段。
        ({'columns': [{'name': 'V', 'col': 0}]}, ValueError),                     # 列号从 1 数
    ]
    bad = tmp_path / 'bad.json'
    for data, error in bad_files:
        bad.write_text(json.dumps(data), encoding='utf-8')
        with pytest.raises(error):
            CollectConfig.load(bad)


def test_collect_rejects_bad_input(tmp_path):
    """核对无输入、无通道、未知格式和没有数据行时的异常。

    源列号和跳行数必须为整数，布尔值也会触发 TypeError。
    源列号小于 1 或跳行数为负时触发 ValueError。
    """
    make_raw_folders(tmp_path)
    files = list_files(tmp_path / 'csv', '*.csv')
    unsupported = tmp_path / 'raw.dat'
    unsupported.write_text('1 2\n', encoding='utf-8')
    cases = [
        (lambda: collect([], [('电压 (V)', 1)]), ValueError, '没有'),
        (lambda: collect(files, []), ValueError, '通道'),
        (lambda: collect(files, [('电压 (V)', 0)]), ValueError, '列号'),
        (lambda: read_raw(unsupported), ValueError, '.dat'),
        (lambda: collect(files, [('电压 (V)', 1)], skip_lines=5), ValueError, 'B.CSV.*a1.csv'),    # 列出没有数据的文件
        (lambda: collect(files, [('电压 (V)', True)]), TypeError, 'True'),
        (lambda: collect(files, cast(Any, [('电压 (V)', 1.5)])), TypeError, '1.5'),
        (lambda: read_raw(files[0], skip_lines=-1), ValueError, '-1'),
        (lambda: read_raw(files[0], skip_lines=True), TypeError, 'True'),
        (lambda: collect(files, [('电压 (V)', 1)], skip_lines=cast(Any, 1.0)), TypeError, '1.0'),
    ]
    for call, error, message in cases:
        with pytest.raises(error, match=message):
            call()


def test_prep_imports_neither_qt_nor_plotlib():
    """边界：plotlib_prep 在库的上游，导入它不会带进 Qt 或 plotlib。"""
    code = ('import sys, plotlib_prep; '
            'print(sorted({m.split(".")[0] for m in sys.modules} & {"PySide6", "shiboken6", "plotlib", "plotlib_gui"}))')
    src = Path(__file__).resolve().parents[2] / 'src'
    result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, check=True,
                            env=dict(os.environ, PYTHONPATH=str(src)))
    assert result.stdout.strip() == '[]'


def test_prep_localized_errors(tmp_path):
    """语言切换覆盖输入校验与配置读取，异常类型和动态参数仍可用。"""
    malformed = tmp_path / 'invalid.json'
    malformed.write_text('{"columns":[{"name":"电压"}]}', encoding='utf-8')
    try:
        for language, required, missing in (
            ('en', 'At least one channel', "Channel '电压' is missing"),
            ('zh-CN', '至少要选一个通道', "通道 '电压' 缺少"),
        ):
            plotlib_prep.set_language(language)
            with pytest.raises(ValueError, match=required):
                collect([malformed], [])
            with pytest.raises(ValueError, match=missing):
                CollectConfig.load(malformed)
    finally:
        plotlib_prep.set_language('zh-CN')
