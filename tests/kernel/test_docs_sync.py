"""验证 API 参考的版本号与导出项自动同步。

通过内存文本和临时配置核对新增接口的归类、重复同步以及构建时读取的版本。

- 版本号从 pyproject.toml 读，conf.py 用它设 release 和网页标题；
- plotlib、plotlib.operators 和 plotlib_prep 的 __all__ 中缺失的名字自动登记，优先放进同一模块的公开对象所在分节。
  没有同模块分节时使用对应包的其他接口分节。
"""
import runpy

from docs.api import sync_api

REFERENCE_TEXT = sync_api.REFERENCE.read_text(encoding='utf-8')


def test_reference_is_in_sync():
    """已登记各包的全部公开入口时，重复同步返回原文本。"""
    text, added = sync_api.sync_reference(REFERENCE_TEXT)
    assert added == []
    assert text == REFERENCE_TEXT
    assert sync_api.reference_problems(REFERENCE_TEXT) == []


def test_reference_check_reports_missing_duplicate_and_unresolvable_entries():
    """同名的模块级引用不能替代公开入口，任一索引问题都可在构建前发现。"""
    changed = REFERENCE_TEXT.replace('   DataSet\n', '   dataset.DataSet\n')
    changed = changed.replace('   Dataloader\n', '   Dataloader\n   Dataloader\n   MissingObject\n')
    assert sync_api.reference_problems(changed) == [
        '缺少公开接口：plotlib.DataSet',
        '重复登记：plotlib.Dataloader',
        '无法导入：plotlib.MissingObject',
    ]


def test_preprocessing_exports_are_checked_and_restored_in_their_section():
    """漏登记预处理接口时，检查会报出完整路径，同步仍把接口放回预处理分节。"""
    missing = REFERENCE_TEXT.replace('   CollectConfig\n', '')
    assert sync_api.reference_problems(missing) == ['缺少公开接口：plotlib_prep.CollectConfig']
    synced, added = sync_api.sync_reference(missing)
    assert (synced, added) == (REFERENCE_TEXT, ['CollectConfig'])


def test_operator_exports_use_the_subpackage():
    """同名顶层函数不能掩盖算子子包的缺项，恢复时沿用算子的导入路径。"""
    missing = REFERENCE_TEXT.replace('   fit_peaks\n', '')
    assert sync_api.reference_problems(missing) == ['缺少公开接口：plotlib.operators.fit_peaks']
    synced, added = sync_api.sync_reference(missing)
    assert added == ['fit_peaks']
    assert sync_api.reference_problems(synced) == []
    assert sync_api.sync_reference(synced) == (synced, [])


def test_new_name_placement():
    """
    新名称优先登记到同模块已导出对象所在的分节，其余名称进入「其他」分节。
    重复同步保持相同的索引内容。
    """
    synced, added = sync_api.sync_reference(REFERENCE_TEXT.replace('   LineStyle\n', ''))
    assert added == ['LineStyle']
    assert '   TickStyle\n   LineStyle\n' in synced and synced.count('   LineStyle\n') == 1

    synced, added = sync_api.sync_reference(REFERENCE_TEXT, names=['color_positions'])
    assert added == ['color_positions']
    body = REFERENCE_TEXT.rstrip('\n')
    assert synced.startswith(body)
    tail = synced[len(body):]
    assert '\n其他\n----\n' in tail and '.. autosummary::' in tail
    assert synced.endswith('   color_positions\n')

    again, added_again = sync_api.sync_reference(synced, names=['color_positions'])
    assert (again, added_again) == (synced, [])

    # 「其他」节里已有别的对象时，接着放进去，不再新建一节
    existing = synced.replace('   color_positions\n', '   html_export.figure_size\n')
    reused, _ = sync_api.sync_reference(existing, names=['color_positions'])
    assert reused.count('\n其他\n') == 1
    assert reused.endswith('   html_export.figure_size\n   color_positions\n')


def test_version_from_pyproject(tmp_path):
    """版本号从 pyproject.toml 读；conf.py 的 release 和标题跟着它走，改版本只改 pyproject 一处。"""
    pyproject = tmp_path / 'pyproject.toml'
    pyproject.write_text('[project]\nname = "x"\nversion = "1.2.3"\n', encoding='utf-8')
    assert sync_api.read_version(pyproject) == '1.2.3'

    conf = runpy.run_path(str(sync_api.REFERENCE.parent / 'conf.py'))
    release = sync_api.read_version()
    assert conf['release'] == release
    assert conf['version'] == '.'.join(release.split('.')[:2])
    assert conf['html_title'] == f'PlotLib {release} 文档'
