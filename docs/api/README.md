# API 文档维护

网站首页是 `index.rst`。`quickstart.rst`、`data.rst` 和 `plotting.rst` 共用一份示例 CSV，收集示例在临时目录创建原始文件。`reference.rst` 管理 `plotlib` 和 `plotlib_prep` 的公开入口，参考页说明来自源码中的 numpydoc 文档字符串。桌面用法和模块结构分别写在 `desktop.rst` 和 `internals.rst`。

## 接口变化时

- 在源码文档字符串中更新签名对应的参数、返回值、异常和用法。版本号沿用 `pyproject.toml` 的项目版本。
- `plotlib` 或 `plotlib_prep` 新增公开对象后，运行 `python docs/api/sync_api.py` 并检查 `reference.rst` 中的分节。改名或移除接口时，同步处理旧条目、引用与示例。
- 构建会核对索引。构建不写回 `reference.rst`，索引的改动可以独立审阅。Sphinx 自动生成的对象页在 `generated/` 下。

## 本地检查

在仓库根目录运行以下命令。

```bash
python -m pip install -e ".[docs,interactive]"
python docs/api/sync_api.py --check
sphinx-build -W --keep-going -b doctest docs/api docs/api/_build/doctest
sphinx-build -W --keep-going -b html docs/api docs/api/_build/html
```

打开 `docs/api/_build/html/index.html`，检查指南、公开对象页和下载链接。指南中标记为 `testcode` 的示例由 doctest 执行，Matplotlib 使用无界面后端。`generated/` 和 `_build/` 由 Sphinx 生成。

## 发布

涉及源码、文档或构建配置的 PR 运行索引检查、指南示例和 HTML 构建。把相关改动推到 `main` 后，同样的检查通过才发布到 GitHub Pages。也可以从 Actions 页面手动运行 `main` 上的工作流。仓库的 Pages 发布来源使用 **GitHub Actions**。 [工作流](../../.github/workflows/docs.yml)
