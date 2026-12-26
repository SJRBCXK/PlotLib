"""将峰参数、按峰汇总结果或曲线转换成可导出的数据集。

三种结果都是普通的 `plotlib.DataSet`，通道标题在各样品里一致，可以直接画图、计算、分组。标题用英文，不随界面语言变，
免得换了语言后同一种结果的标题对不上。
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np

from plotlib import DataSet

from . import analysis
from .document import Document
from .texts import PeaksError, text

type Kind = Literal['peaks', 'summary', 'curves']

_SHAPE_NAMES = ('mix', 'skew', 'alpha', 'beta')
_WITH_ERROR = ('position', 'height', 'width', 'area', *_SHAPE_NAMES, 'strength', 'tau')


@dataclass(frozen=True)
class Result:
    """
    交给主程序的一份结果。

    Attributes
    ----------
    kind : {'peaks', 'summary', 'curves'}
        峰参数、按峰汇总、曲线。
    name : str
        建议的名字，按界面语言。
    dataset : DataSet
        用于预览、保存或登记为子数据集的结果表。
    same_samples : bool
        是否保留输入样品号。按峰汇总时以峰号组织结果，此时为 False，不能直接继承原分组。
    summary : str
        用了哪些设置，一行，按界面语言；供主程序写进来源说明。
    """

    kind: Kind
    name: str
    dataset: DataSet
    same_samples: bool
    summary: str


def result(document: Document, kind: Kind, *, errors: bool = True) -> Result:
    """
    做好一份结果。

    Raises
    ------
    PeaksError
        一个峰也没有。
    """
    dataset = (curve_table(document) if kind == 'curves' else
               peak_table(document, errors=errors) if kind == 'peaks' else summary_by_peak(document, errors=errors))
    return Result(kind, text(f'output.name_{kind}', name=document.name), dataset, kind != 'summary', _summary(document))


def _summary(document: Document) -> str:
    """分析设置的一行摘要：模式、纵轴通道、峰形、基线。"""
    settings = document.settings
    shapes = sorted({peak.model.shape for sample in document.samples if document.problem(sample) is None
                     for peak in document.state(sample).peaks if peak.model is not None}) if settings.mode == 'fit' else []
    return ' · '.join([text(f'mode.{settings.mode}'), document.title(settings.y), *(text(f'shape.{shape}') for shape in shapes),
                       text(f'baseline.{settings.baseline}')])


def _titles(document: Document) -> dict[str, str]:
    """各量的通道标题。"""
    settings = document.settings
    x, y = document.title(settings.x), document.title(settings.y)
    across = 'decades' if settings.log_x else x
    return {'position': x, 'height': f'height({y})', 'width': f'FWHM({across})',
            'area': f'∫({y})d(log10({x}))' if settings.log_x else f'∫({y})d({x})', 'left': f'left({x})',
            'right': f'right({x})', 'mix': 'Lorentz fraction', 'skew': 'skew', 'alpha': 'alpha', 'beta': 'beta',
            'strength': f'strength({y})', 'tau': 'tau (s)' if document.time_unit[1] == 's' else document.time_unit[1]}


def _names(document: Document, tables: dict[int, dict[int, dict[str, float]]], errors: bool) -> list[tuple[str, bool]]:
    """结果的各列 ``(量, 是不是误差)``；形状参数只列用到的。"""
    if document.settings.mode == 'measure':
        return [(name, False) for name in analysis.MEASURES]
    used = {name for table in tables.values() for values in table.values() for name in values}
    names = [name for name in _WITH_ERROR if name in used]
    return [(name, False) for name in names] + ([(name, True) for name in names] if errors else [])


def _collected(document: Document, samples: Sequence[int]) -> dict[int, dict[int, dict[str, float]]]:
    tables = {sample: document.values(sample) for sample in samples if document.problem(sample) is None}
    if not any(tables.values()):
        raise PeaksError('error.no_results')
    return tables


def _cell(document: Document, tables: dict[int, dict[int, dict[str, float]]], sample: int, number: int, name: str,
          error: bool) -> float:
    if error:
        return document.errors(sample).get(number, {}).get(name, math.nan)
    return tables[sample].get(number, {}).get(name, math.nan)


def _dataset(data: np.ndarray, names: list[str], titles: list[str], samples: list[int],
             fathers: list[int] | None = None, initials: list[int] | None = None) -> DataSet:
    result = DataSet()
    result.data, result.names, result.units, result.sample_idx = data, names, titles, samples
    result.father_idx = [-1] * len(names) if fathers is None else fathers
    result.initial_idx = [-1] * len(names) if initials is None else initials
    return result.update_attributes()


def peak_table(document: Document, samples: Sequence[int] | None = None, *, errors: bool = True) -> DataSet:
    """
    峰参数：样品和样品号不变，每行一个峰，第 k 行总是 k 号峰，没有时为 NaN；第一列是峰号。

    Parameters
    ----------
    document : Document
        分析文档，按当前模式取测量或拟合的结果。
    samples : sequence of int, optional
        只要这些样品，省略时是全部。
    errors : bool, default: True
        拟合模式下是否附上标准误差。

    Raises
    ------
    PeaksError
        一个峰也没有。
    """
    samples = document.samples if samples is None else samples
    tables = _collected(document, samples)
    columns, titles = _names(document, tables, errors), _titles(document)
    rows = max(number for table in tables.values() for number in table)
    blocks, names, units, owners = [], [], [], []
    for sample in tables:
        block = np.array([[number, *(_cell(document, tables, sample, number, name, error) for name, error in columns)]
                          for number in range(1, rows + 1)], dtype=np.float64)
        blocks.append(block)
        names += [document.sample_name(sample)] * block.shape[1]
        units += ['peak', *(f'error({titles[name]})' if error else titles[name] for name, error in columns)]
        owners += [sample] * block.shape[1]
    return _dataset(np.hstack(blocks), names, units, owners)


def summary_by_peak(document: Document, samples: Sequence[int] | None = None, *, errors: bool = True) -> DataSet:
    """
    按峰汇总：每个峰号一个样品，每行一个原样品，第一列是原样品号，用来画各峰随样品的变化。

    参数同 `peak_table`。
    """
    samples = document.samples if samples is None else samples
    tables = _collected(document, samples)
    columns, titles = _names(document, tables, errors), _titles(document)
    blocks, names, units, owners = [], [], [], []
    for number in sorted({number for table in tables.values() for number in table}):
        blocks.append(np.array([[sample, *(_cell(document, tables, sample, number, name, error) for name, error in columns)]
                                for sample in tables], dtype=np.float64))
        names += [f'P{number}'] * (len(columns) + 1)
        units += ['sample', *(f'error({titles[name]})' if error else titles[name] for name, error in columns)]
        owners += [number] * (len(columns) + 1)
    return _dataset(np.hstack(blocks), names, units, owners)


def curve_table(document: Document, samples: Sequence[int] | None = None) -> DataSet:
    """
    曲线：样品和样品号不变，行和原数据一样。

    测量模式给出 X、Y、基线、扣掉基线的 Y；用各峰两脚作基线时，峰以外没有基线，为 NaN。
    拟合模式给出 X、Y、背景、拟合、残差和各号峰。没有参加分析的行为 NaN。

    Parameters
    ----------
    document, samples
        同 `peak_table`。

    Raises
    ------
    PeaksError
        一个峰也没有。
    """
    samples = document.samples if samples is None else samples
    tables = _collected(document, samples)
    settings, dataset = document.settings, document.dataset
    x_title, y_title = document.title(settings.x), document.title(settings.y)
    fitting = settings.mode == 'fit'
    numbers = sorted({number for table in tables.values() for number in table})
    titles = [x_title, y_title, *((f'background({y_title})', f'fit({y_title})', f'residual({y_title})',
                                   *(f'P{number}({y_title})' for number in numbers)) if fitting
                                  else (f'baseline({y_title})', f'{y_title} - baseline'))]
    blocks, names, units, owners, fathers, initials = [], [], [], [], [], []
    for sample in tables:
        curve, state = document.curve(sample), document.state(sample)
        block = np.full((dataset.data.shape[0], len(titles)), np.nan)
        block[:, 0], block[:, 1] = document.raw(sample, settings.x), document.raw(sample, settings.y)
        if fitting:
            floor, parts, total = analysis.model_curves(curve, state, document.base(sample, state))
            block[curve.rows, 2], block[curve.rows, 3], block[curve.rows, 4] = floor, total, curve.y - total
            for column, number in enumerate(numbers, start=5):
                if number in parts:
                    block[curve.rows, column] = parts[number]
        else:
            floor = measured_floor(document, sample)
            block[curve.rows, 2], block[curve.rows, 3] = floor, curve.y - floor
        blocks.append(block)
        names += [document.sample_name(sample)] * len(titles)
        units += titles
        owners += [sample] * len(titles)
        for channel in (settings.x, settings.y):
            place = -1 if channel == 'index' else dataset.column_positions[sample, channel]
            fathers.append(place)
            initials.append(-1 if place < 0 else dataset.initial_idx[place])
        fathers += [-1] * (len(titles) - 2)
        initials += [-1] * (len(titles) - 2)
    return _dataset(np.hstack(blocks), names, units, owners, fathers, initials)


def measured_floor(document: Document, sample: int) -> np.ndarray:
    """测量模式的基线，和整理好的曲线一样长；两脚基线只在各峰的范围内有值。"""
    curve, base = document.curve(sample), document.base(sample)
    if base is not None:
        return base
    if document.settings.measure_baseline == 'zero':
        return np.zeros(curve.x.size)
    floor = np.full(curve.x.size, np.nan)
    for found in document.measured(sample).values():
        ends = [curve.to_u(found.left), curve.to_u(found.right)]
        levels = curve.display(np.array(found.base))
        inside = (curve.u >= ends[0]) & (curve.u <= ends[1])
        line = np.interp(curve.u[inside], ends, levels)
        floor[inside] = 10 ** line if curve.log_y else line
    return floor

