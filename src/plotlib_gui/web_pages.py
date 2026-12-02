"""通过内存中的 ``plotlib://`` 页面向内嵌浏览器提供 Plotly 图形。

`PageServer` 提供由 `plotlib.html_export.build_fit_html` 生成的 HTML。各页通过相对网址加载
同一份 ``plotly.min.js``。独立协议使页面大小不受 ``setHtml`` 的数据网址限制，图窗也无需
在磁盘上创建临时页面。

导入模块时注册 ``plotlib`` 协议。Qt 要求在创建 ``QApplication`` 前注册协议，因此图窗模块
在应用启动时导入本模块。
"""

import itertools
from functools import cache

from plotly.offline import get_plotlyjs
from PySide6.QtCore import QBuffer, QCoreApplication, QIODevice, QObject, QUrl
from PySide6.QtWebEngineCore import (
    QWebEngineProfile,
    QWebEngineUrlRequestJob,
    QWebEngineUrlScheme,
    QWebEngineUrlSchemeHandler,
)

SCHEME = b'plotlib'
_HOST = 'figures'               # 网页与 plotly.min.js 共用同一个主机和目录。
_PLOTLYJS = '/plotly.min.js'


def _register_scheme() -> None:
    scheme = QWebEngineUrlScheme(SCHEME)
    scheme.setSyntax(QWebEngineUrlScheme.Syntax.Host)
    scheme.setFlags(QWebEngineUrlScheme.Flag.SecureScheme)
    QWebEngineUrlScheme.registerScheme(scheme)


_register_scheme()


class PageServer(QWebEngineUrlSchemeHandler):
    """保存打开的 Plotly 页面并处理内嵌浏览器的请求。

    页面使用进程内唯一的编号，多个图窗管理器共用此服务。关闭窗口时由调用方通过 `remove`
    释放页面，隐藏窗口时保留页面供恢复使用。
    """

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._pages: dict[str, bytes] = {}      # 网址路径 → 网页（UTF-8）
        self._ids = itertools.count(1)
        self._plotlyjs: bytes | None = None     # 第一次被请求时才生成

    def add(self, html: str) -> QUrl:
        """保存 HTML 页面，返回内嵌浏览器可加载的网址。"""
        path = f'/{next(self._ids)}.html'
        self._pages[path] = html.encode('utf-8')
        return QUrl(f'{SCHEME.decode()}://{_HOST}{path}')

    def remove(self, url: QUrl) -> None:
        """释放网址对应的页面。页面不存在时直接返回。"""
        self._pages.pop(url.path(), None)

    def __contains__(self, url: QUrl) -> bool:
        return url.path() in self._pages

    def requestStarted(self, job: QWebEngineUrlRequestJob) -> None:
        """处理 Qt 发出的协议请求，返回对应的 HTML 或 Plotly.js。"""
        url = job.requestUrl()
        path = url.path()
        if url.host() != _HOST:
            job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)
            return
        if path == _PLOTLYJS:
            if self._plotlyjs is None:
                self._plotlyjs = get_plotlyjs().encode('utf-8')
            data, mime = self._plotlyjs, b'text/javascript'
        elif path in self._pages:
            data, mime = self._pages[path], b'text/html'      # 网页里自己声明了 UTF-8
        else:
            job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)
            return
        buffer = QBuffer(job)       # 让响应缓冲区随请求释放。
        buffer.setData(data)
        buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        job.reply(mime, buffer)


@cache
def page_server() -> PageServer:
    """返回安装在 QtWebEngine 默认配置上的共享页面服务。

    首次调用时创建服务并将其挂在应用对象下。应在创建 ``QApplication`` 后调用。
    """
    server = PageServer(QCoreApplication.instance())
    QWebEngineProfile.defaultProfile().installUrlSchemeHandler(SCHEME, server)
    return server
