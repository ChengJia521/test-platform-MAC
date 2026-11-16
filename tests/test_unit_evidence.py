"""unit_evidence：按单元正文取页面字段证据。

只钉两条口径：①没有侦察数据时一个字都不加；②命中的页面按路径分组带进来。
分页控件（`20条/页`）的过滤在 `page_fields` 源头做，见 tests/test_page_fields.py。
"""

from __future__ import annotations

from core.generator import page_fields, unit_evidence


def test_no_recon_returns_empty():
    assert unit_evidence.block("", "任意正文") == ""
    assert unit_evidence.block("__未侦察过的项目__", "任意正文") == ""


def test_block_carries_page_field_list(monkeypatch):
    page = "/demo/page"
    rows = [{"page": page, "names": ["示例页面"], "fields": [
        {"name": "追踪号", "kind": "文本"},
        {"name": "20条/页", "kind": "下拉"},
    ]}]
    monkeypatch.setattr(page_fields, "_page_rows", lambda project: rows)
    monkeypatch.setattr(page_fields, "summary", lambda project, pg="": {
        "ok": True, "text": "追踪号 | 文本"})

    out = unit_evidence.block("__任意项目__", "本单元讲示例页面的查询")

    assert "追踪号 | 文本" in out
    assert "【/demo/page】" in out
