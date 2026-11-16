"""unit_evidence：按单元正文取页面字段证据。

只钉两条口径：①没有侦察数据时一个字都不加；②分页控件这类噪音字段不往里带。
"""

from __future__ import annotations

from core.generator import page_fields, unit_evidence


def test_no_recon_returns_empty():
    assert unit_evidence.block("", "任意正文") == ""
    assert unit_evidence.block("__未侦察过的项目__", "任意正文") == ""


def test_block_keeps_real_fields_and_drops_pagination(monkeypatch):
    page = "/demo/page"
    rows = [{"page": page, "names": ["示例页面"], "fields": [
        {"name": "追踪号", "kind": "文本"},
        {"name": "20条/页", "kind": "下拉"},
    ]}]
    monkeypatch.setattr(page_fields, "_page_rows", lambda project: rows)
    monkeypatch.setattr(page_fields, "summary", lambda project, pg="": {
        "ok": True, "text": "追踪号 | 文本\n20条/页 | 下拉"})

    out = unit_evidence.block("__任意项目__", "本单元讲示例页面的查询")

    assert "追踪号 | 文本" in out
    assert "20条/页" not in out
    assert "【/demo/page】" in out
