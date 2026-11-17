"""待澄清取证页：分组筛选 + 分页，只改视图不碰台账。"""

from web import forensics_views as fv


def test_filter_tabs_and_pagination(monkeypatch):
    """造 45 条同组问题，验证默认只出第一页 20 条，且有下一页。"""
    monkeypatch.setattr(fv.qs, "open_items", lambda p: [
        {"id": f"T-{i:03d}", "question": "x" * 600, "ref": "r"}  # 600 字→manual
        for i in range(45)])
    monkeypatch.setattr(fv.selectors, "summary", lambda p: None)
    html = fv.view_forensics({"project": ["P"]})
    assert html.count("<b>T-") == 20             # 每条问题只在 <b> 标题里出现一次
    assert "下一页" in html and "20/45" in html
    assert "cat=manual" in html

    page2 = fv.view_forensics({"project": ["P"], "cat": ["manual"], "page": ["2"]})
    assert "<b>T-" in page2
    assert "cat=manual&page=3" in page2          # 45 条分 3 页，第 2 页仍有下一页
