"""UI 自动化入口开关：点了只弹提示，直达 URL 进不去（资产保留）。"""

from web import app2


def test_nav_entry_shows_alert_instead_of_link():
    html = app2.page("首页", "/", "body")
    assert "onclick=\"alert('功能未开发完毕，暂停使用');return false\"" in html
    assert 'href="/ui"' not in html
    assert 'href="/cases"' in html          # 别的入口不受影响


def test_direct_url_lands_on_paused_page():
    html = app2.view_ui({})
    assert app2.UI_PAUSED_MSG in html
    assert "环境侦察" not in html            # 真正的页面内容没渲染
    assert "UI_AUTOMATION_PAUSED" in html    # 恢复方式写在页面上
