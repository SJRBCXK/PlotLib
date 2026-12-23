"""公式常数的菜单及提示文案。

数值和可用名称以库的 ``formula_constants()`` 为准。单位按 SciPy 物理常数及换算因子的定义整理，
名称别名共享说明。界面显示换算量纲，计算仍由公式内核完成。
"""

import math
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass

from PySide6.QtWidgets import QMenu, QWidget

from plotlib import formula_constants
from plotlib_gui.i18n import ui_text
from plotlib_gui.theme.qt_theme import plain_tooltip


_MATH = {"pi": math.pi, "e": math.e, "inf": math.inf, "nan": math.nan}
_SI_PREFIXES = (
    "quecto", "ronto", "yocto", "zepto", "atto", "femto", "pico", "nano", "micro", "milli", "centi", "deci",
    "deka", "hecto", "kilo", "mega", "giga", "tera", "peta", "exa", "zetta", "yotta", "ronna", "quetta",
)
_BINARY_PREFIXES = ("kibi", "mebi", "gibi", "tebi", "pebi", "exbi", "zebi", "yobi")

# 每行的首个名称是双语说明键，其他名称为 SciPy 同义名。单位为 SI 量纲或明确的单位转换倍率。
_UNITS = (
    ("pi", ""), ("golden golden_ratio", ""), ("tau", ""),
    ("c speed_of_light", "m/s"), ("h Planck", "J·s"), ("hbar", "J·s"),
    ("e elementary_charge", "C"), ("epsilon_0", "F/m"), ("mu_0", "H/m"),
    ("G gravitational_constant", "m³/(kg·s²)"), ("g", "m/s²"), ("alpha fine_structure", ""),
    ("m_e electron_mass", "kg"), ("m_p proton_mass", "kg"), ("m_n neutron_mass", "kg"),
    ("m_u u atomic_mass", "kg"), ("Rydberg", "m⁻¹"),
    ("mu_B", "J/T"), ("mu_N", "J/T"), ("a_0", "m"), ("Z_0", "Ω"), ("Phi_0", "Wb"),
    ("G_0", "S"), ("R_K", "Ω"), ("k_e", "N·m²/C²"),
    ("k Boltzmann", "J/K"), ("N_A Avogadro", "mol⁻¹"), ("R gas_constant", "J/(mol·K)"),
    ("F", "C/mol"), ("sigma Stefan_Boltzmann", "W/(m²·K⁴)"), ("Wien", "m·K"),
    ("zero_Celsius", "K"), ("degree_Fahrenheit", "K/°F"),
    ("gram", "kg/g"), ("metric_ton", "kg/t"), ("grain", "kg/gr"), ("pound lb", "kg/lb"),
    ("blob slinch", "kg/slinch"), ("slug", "kg/slug"), ("ounce oz", "kg/oz"), ("stone", "kg/st"),
    ("long_ton", "kg/long ton"), ("short_ton", "kg/short ton"), ("troy_ounce", "kg/ozt"),
    ("troy_pound", "kg/lbt"), ("carat", "kg/ct"),
    ("degree", "rad/°"), ("arcmin arcminute", "rad/′"), ("arcsec arcsecond", "rad/″"),
    ("minute", "s/min"), ("hour", "s/h"), ("day", "s/d"), ("week", "s/wk"),
    ("year", "s/yr"), ("Julian_year", "s/yr"),
    ("inch", "m/in"), ("foot", "m/ft"), ("yard", "m/yd"), ("mile", "m/mi"),
    ("mil", "m/mil"), ("point pt", "m/pt"), ("survey_foot", "m/ft"), ("survey_mile", "m/mi"),
    ("nautical_mile", "m/nmi"), ("fermi", "m/fm"), ("angstrom", "m/Å"), ("micron", "m/μm"),
    ("au astronomical_unit", "m/au"), ("light_year", "m/ly"), ("parsec", "m/pc"),
    ("atm atmosphere", "Pa/atm"), ("bar", "Pa/bar"), ("torr mmHg", "Pa/Torr"), ("psi", "Pa/psi"),
    ("hectare", "m²/ha"), ("acre", "m²/acre"),
    ("liter litre", "m³/L"), ("gallon gallon_US", "m³/gal"), ("gallon_imp", "m³/gal"),
    ("fluid_ounce fluid_ounce_US", "m³/fl oz"), ("fluid_ounce_imp", "m³/fl oz"), ("barrel bbl", "m³/bbl"),
    ("kmh", "(m/s)/(km/h)"), ("mph", "(m/s)/mph"), ("mach speed_of_sound", "m/s"), ("knot", "(m/s)/kn"),
    ("eV electron_volt", "J/eV"), ("calorie calorie_th", "J/cal"), ("calorie_IT", "J/cal"),
    ("erg", "J/erg"), ("Btu Btu_IT", "J/Btu"), ("Btu_th", "J/Btu"), ("ton_TNT", "J/t TNT"),
    ("horsepower hp", "W/hp"), ("dyne dyn", "N/dyn"), ("pound_force lbf", "N/lbf"), ("kilogram_force kgf", "N/kgf"),
)
_DETAILS = {name: (aliases.split()[0], unit) for aliases, unit in _UNITS for name in aliases.split()}
# 数值相同、原单位名称不同的转换别名仍显示各自正确的单位符号。
_DETAILS["mmHg"] = ("torr", "Pa/mmHg")
_DETAILS["blob"] = ("blob", "kg/blob")

_COMMON = (
    ("math", ("pi", "e", "inf", "nan", "const.golden", "const.tau")),
    ("physics", tuple(f"const.{name}" for name in (
        "c", "h", "hbar", "e", "epsilon_0", "mu_0", "G", "g", "alpha", "m_e", "m_p", "m_n", "m_u",
        "Rydberg", "mu_B", "mu_N", "a_0", "Z_0", "Phi_0", "G_0", "R_K", "k_e",
    ))),
    ("thermal", tuple(f"const.{name}" for name in ("k", "N_A", "R", "F", "sigma", "Wien", "zero_Celsius", "degree_Fahrenheit"))),
    ("prefixes", tuple(f"const.{name}" for name in _SI_PREFIXES)),
    ("conversion", tuple(f"const.{name}" for name in (
        "eV", "angstrom", "micron", "gram", "liter", "minute", "hour", "day", "degree", "atm", "bar", "torr", "mmHg", "psi", "calorie", "erg",
    ))),
)

_CONSTANT_TOKEN = re.compile(r"(?<![\w.])const[ \t]*\.[ \t]*([A-Za-z_]\w*)(?![\w.])")


@dataclass(frozen=True)
class ConstantInfo:
    """一个可插入常数的原文、说明、实际数值及显示单位。"""

    token: str
    name: str
    value: float
    unit: str

    def menu_text(self, *, compact: bool = False) -> str:
        key = "compute.constant_entry_compact" if compact else "compute.constant_entry"
        return ui_text(key, token=self.token.removeprefix("const."), name=self.name, unit=self.unit)

    def tooltip(self) -> str:
        return ui_text("compute.constant_tooltip", token=self.token, name=self.name, value=str(float(self.value)), unit=self.unit)


def constant_info(token: str) -> ConstantInfo | None:
    """按确切公式写法查询常数。库未登记的名称不生成提示。"""
    if token in _MATH:
        key = "natural_e" if token == "e" else token
        unit = "—" if token in ("inf", "nan") else ui_text("compute.constant_dimensionless")
        return ConstantInfo(token, ui_text(f"compute.constant_name.{key}"), _MATH[token], unit)
    if not token.startswith("const."):
        return None
    name = token.removeprefix("const.")
    value = formula_constants().get(name)
    if value is None:
        return None
    if name in _SI_PREFIXES:
        mantissa, exponent = f"{value:.0e}".split("e")
        unit = f"{mantissa}e{int(exponent)}"
        key = name
    elif name in _BINARY_PREFIXES:
        unit = ui_text("compute.constant_multiplier")
        key = name
    elif name in _DETAILS:
        key, unit = _DETAILS[name]
        unit = unit or ui_text("compute.constant_dimensionless")
    else:
        # 新版本新增的常数仍可插入，未确认的量纲不做猜测。
        return ConstantInfo(token, name, value, ui_text("compute.constant_unit_unknown"))
    return ConstantInfo(token, ui_text(f"compute.constant_name.{key}"), value, unit)


def constant_references(text: str) -> Iterator[re.Match[str]]:
    """识别库中有效的完整科学常数引用，供悬停和视觉标记共用。"""
    registered = formula_constants()
    for match in _CONSTANT_TOKEN.finditer(text):
        if match.group(1) in registered:
            yield match


def constant_at(text: str, position: int) -> ConstantInfo | None:
    """查找 Python 字符位置所在的完整科学常数引用，区分名称大小写。"""
    for match in constant_references(text):
        if match.start() <= position < match.end():
            return constant_info(f"const.{match.group(1)}")
    return None


def constant_menu(parent: QWidget, insert: Callable[[str], None]) -> QMenu:
    """构建常用分类和依库登记动态生成的全部科学常数入口。"""
    menu = QMenu(parent)

    def submenu(owner: QMenu, title: str) -> QMenu:
        section = QMenu(title, owner)
        owner.addMenu(section)
        return section

    def add(section: QMenu, tokens: Iterable[str], *, compact: bool = False):
        section.setToolTipsVisible(True)
        for token in tokens:
            info = constant_info(token)
            if info is None:
                continue
            action = section.addAction(info.menu_text(compact=compact))
            action.setData(info.token)
            action.setToolTip(plain_tooltip(info.tooltip()))
            action.triggered.connect(lambda _checked=False, value=info.token: insert(value))

    for group, tokens in _COMMON:
        add(submenu(menu, ui_text(f"compute.constants_group.{group}")), tokens)
    menu.addSeparator()
    complete = submenu(menu, ui_text("compute.constants_group.all"))
    names = sorted(formula_constants(), key=str.casefold)
    for first, last in (("a", "d"), ("e", "h"), ("i", "l"), ("m", "p"), ("q", "t"), ("u", "z")):
        tokens = [f"const.{name}" for name in names if first <= name[0].casefold() <= last]
        if tokens:
            add(submenu(complete, f"{first.upper()}–{last.upper()}"), tokens, compact=True)
    other = [f"const.{name}" for name in names if not "a" <= name[0].casefold() <= "z"]
    if other:
        add(submenu(complete, ui_text("compute.constants_group.other")), other, compact=True)
    return menu
