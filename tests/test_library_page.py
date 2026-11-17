"""左侧导航与用例库页面：骨架与数据都来自既有 store，不新增存储。"""

from web import app2


def test_sidebar_layout_and_paused_entry():
    html = app2.page("首页", "/", "body")
    assert '<div class="app"><aside class="side">' in html       # 左侧栏外壳
    assert 'href="/library"' in html                            # 用例库入口
    assert 'href="/cases"' in html and 'href="/forensics"' in html
    assert 'UI自动化 · 暂停</a>' in html                          # 灰置暂停标
    assert 'alert(\'功能未开发完毕，暂停使用\')' in html         # 点击弹窗
    assert '<div class="topbar">' in html                       # 顶栏只剩全局条
    assert '<div class="top">' not in html                      # 旧顶栏不再用


def test_library_page_lists_case_files(real_projects):
    html = app2.view_library({})
    assert '<h1>用例库</h1>' in html
    assert '<th>用例数</th>' in html and '<th>生成时间</th>' in html
    assert '/download?f=' in html or 'href="/download?' in html   # 下载入口
    assert app2.page.__name__ == "page"
