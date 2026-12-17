"""生成 PlotLib 使用指南、API 参考和内部结构说明。"""
import re
import sys
from pathlib import Path

DOCS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(DOCS_DIR.parents[1] / 'src'))
sys.path.insert(0, str(DOCS_DIR))

from sync_api import REFERENCE, read_version, reference_problems  # noqa: E402

project = 'PlotLib'
author = 'PlotLib'
release = read_version()
version = '.'.join(release.split('.')[:2])
language = 'zh_CN'

problems = reference_problems(REFERENCE.read_text(encoding='utf-8'))
if problems:
    details = '\n'.join(problems)
    raise ValueError(f'API 索引需要同步。可运行 python docs/api/sync_api.py 补登记，再核对旧条目。\n{details}')

extensions = [
    'sphinx.ext.autodoc',        # 从文档字符串生成说明
    'sphinx.ext.autosummary',    # 汇总表，每个对象一页
    'sphinx.ext.doctest',        # 执行指南中使用示例文件的代码块
    'sphinx.ext.napoleon',       # 解析 numpydoc 格式（Parameters / Returns / Notes ...）
    'sphinx.ext.viewcode',       # 每页附「源码」链接
]

# ── autodoc / autosummary ─────────────────────────────────────
autosummary_generate = True                 # 自动生成每个对象的页面（generated/ 目录）
autosummary_filename_map = {'plotlib.points': 'plotlib.points_function'}  # 避免与 Points 的文件名在 Windows 上冲突
autoclass_content = 'both'                  # 类页面同时显示类说明和 __init__ 的参数说明
autodoc_member_order = 'bysource'           # 成员按源码顺序排列
autodoc_typehints = 'none'                  # 类型已写在 Parameters 里，签名不再重复显示
autodoc_default_options = {
    'members': True,
    'show-inheritance': False,
}

# ── napoleon（numpydoc 格式）──────────────────────────────────
napoleon_numpy_docstring = True
napoleon_google_docstring = False
napoleon_use_rtype = False                  # Returns 节里的类型和说明写在一起
napoleon_preprocess_types = True            # 类型里的 {'a', 'b'} 取值当字面量显示，类型名生成链接
napoleon_attr_annotations = True

# 文档字符串里用单反引号 `name` 引用对象（numpydoc 惯例），找得到就生成链接
default_role = 'py:obj'

# 仅执行指南中明确选定的示例，部分 API 片段依赖调用方的数据或窗口。
doctest_test_doctest_blocks = ''
doctest_global_setup = '\n'.join([
    'from pathlib import Path',
    'from matplotlib import pyplot as plt',
    'plt.switch_backend("Agg")',
    f'sample_csv = Path({str(DOCS_DIR / "examples" / "two-samples.csv")!r})',
])
doctest_global_cleanup = 'plt.close("all")'

# ── HTML ──────────────────────────────────────────────────────
html_theme = 'pydata_sphinx_theme'          # numpy、pandas 使用的主题
html_title = f'PlotLib {release} 文档'
html_static_path = ['_static']
html_css_files = ['site.css']
html_theme_options = {
    'navigation_with_keys': False,
    'show_toc_level': 2,
    'github_url': 'https://github.com/SJRBCXK/PlotLib',     # 页面右上角的 GitHub 图标
}
exclude_patterns = ['_build']

# viewcode 按源码模块共用一个文档前缀。模块同时有顶层重导出和完整路径页时，
# 用 Python 域登记的锚点修正指回同一文档的链接。
_VIEWCODE_BACKLINK = re.compile(
    r'(<div class="viewcode-block" id="([^"]+)">\s*'
    r'<a class="viewcode-back" href="([^"#]+)#)[^"]+'
)


def _fix_viewcode_backlinks(app, pagename, _template, context, _doctree):
    """让源码页返回对应文档实际登记的对象锚点。"""
    if not pagename.startswith('_modules/'):
        return

    prefix = pagename.removeprefix('_modules/').replace('/', '.') + '.'
    targets = {
        (app.builder.get_relative_uri(pagename, docname), name.removeprefix(prefix)): anchor
        for name, _, _, docname, anchor, _ in app.env.get_domain('py').get_objects()
        if name.startswith(prefix)
    }

    def replace(match):
        anchor = targets.get((match[3], match[2]))
        return match[1] + anchor if anchor else match[0]

    context['body'] = _VIEWCODE_BACKLINK.sub(replace, context['body'])


def setup(app):
    """在生成 HTML 源码页时同步文档锚点。"""
    app.connect('html-page-context', _fix_viewcode_backlinks)
