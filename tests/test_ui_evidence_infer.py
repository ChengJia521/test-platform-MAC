"""断言证据推断的规则边界（`core/ui/assertion_evidence_infer.py`）。

这些用例守的是「换项目时能不能查得出这条断言凭什么」：证据档位定错，报告就会
把「没据的断言」显示成「有据」，比缺证据本身更危险。
"""

import json
import os

import pytest

from core.ui import assertion_evidence_infer as inf
from core.ui import assertion_cache as ac
from core import registry_schema as rs

P1 = '<div class="t">结果区标题</div>\n<input value="3">'


@pytest.fixture()
def kb(tmp_path, monkeypatch):
    """造一个最小知识库：一份快照 + 一份映射表。"""
    root = tmp_path / "kb"
    sel = root / "selectors" / "P"
    sel.mkdir(parents=True)
    (sel / "page1.html").write_text(P1, encoding="utf-8")
    (sel / "page1.json").write_text(json.dumps({
        "_meta": {"project": "P"},
        "字段A": {"role": "textbox", "name": "字段A", "count": 1},
        "查询时段（分钟）": {"role": "textbox", "name": "查询时段（分钟）", "count": 1},
        "页签A": {"role": "tab", "name": "页签A", "count": 1},
    }, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(inf, "_ROOT", str(root))
    inf._map_names.cache_clear()
    inf._map_norm.cache_clear()
    inf._snap_files.cache_clear()
    yield root
    inf._map_names.cache_clear()
    inf._map_norm.cache_clear()
    inf._snap_files.cache_clear()


def test_snapshot_hit_names_the_file(kb):
    """命中快照要能指到**具体文件**，「某处有」等于没法核对。"""
    ev = inf.infer('expect(page.get_by_text("结果区标题")).to_be_visible()', "P")
    assert ev == "snapshot#page1.html#结果区标题"
    assert inf.grade(ev) == "strong"


def test_probe_hit_when_snapshot_misses(kb, monkeypatch):
    """动作后才渲染的文案：静态快照没有，探针采到过也算强证据。"""
    monkeypatch.setattr(inf, "_probe_has", lambda lit, proj: lit == "动态提示")
    ev = inf.infer('expect(page.get_by_text("动态提示")).to_be_visible()', "P")
    assert ev == "probe#动态提示"
    assert inf.grade(ev) == "strong"


def test_field_map_exact(kb):
    ev = inf.infer('expect(_field(page, "字段A")).to_have_value("3")', "P")
    assert ev == "field_map#字段A"
    assert inf.grade(ev) == "medium"


def test_fullwidth_and_halfwidth_brackets_are_the_same_control(kb):
    """真机存量：用例侧全角括号、侦察侧半角——同一个控件，不能判成「未进表」。"""
    ev = inf.infer('expect(_field(page, "查询时段(分钟)")).to_have_value("5")', "P")
    assert ev == "field_map#查询时段（分钟）"
    assert inf.grade(ev) == "medium"


def test_partial_match_is_flagged_not_hidden(kb):
    """带限定的同名控件算近似命中，但必须标出来——近似是要人去对齐的。"""
    ev = inf.infer('expect(_field(page, "字段A的填充")).to_have_value("1")', "P")
    assert ev.startswith("field_map_partial#")
    assert inf.grade(ev) == "partial"


def test_short_names_never_do_containment_match(kb):
    """两个字的名字不做包含匹配，否则「时间」会命中一片控件，等于给错断言盖章。"""
    assert inf.match_field("时段", "P")[0] == "miss"


def test_text_without_evidence_is_not_called_structural(kb):
    """断文案却查不到证据，不能记成 structural（那会被读成「本来就无文案可断」）。"""
    ev = inf.infer('expect(page.locator("body")).to_contain_text("页面上没这句")', "P")
    assert ev == "text_unverified#页面上没这句"
    assert inf.grade(ev) == "weak"


def test_structural_only_when_no_text_literal(kb):
    assert inf.infer('expect(page.locator("body")).to_be_visible()', "P") == \
        "structural#body"
    assert inf.grade(inf.infer('expect(page).to_have_url("x")', "P")) == "weak"


def test_empty_code_has_no_evidence(kb):
    assert inf.infer("", "P") == ""
    assert inf.grade("") == "none"


def test_legacy_formats_are_graded_by_content():
    """老条目按「探针文件名 + #定位串」或截图路径写，不能因为前缀不同判成没证据。"""
    assert inf.grade("probe_stage7.json#validation.body") == "strong"
    assert inf.grade("runs/20261029/report/allure-results/x-attachment.png") == "strong"
    # 一整段人工说明机器核不了，单列 note，不算 medium 充数
    assert inf.grade("run 1029 快照：弹窗标题是 X 不是 Y，收窄到容器") == "note"


def test_put_fills_evidence_automatically(tmp_path, monkeypatch):
    """落库即带证据：新灌的断言不该再出现「无据可查」的老问题。"""
    monkeypatch.setattr(ac, "ROOT", str(tmp_path / "assertions"))
    cache = ac.Cache("P")
    cache.put("某预期", 'expect(page.locator("body")).to_be_visible()')
    from core.ui import assertion_evidence_infer as inf2
    monkeypatch.setattr(inf2, "_ROOT", str(tmp_path / "kb"))
    row = cache.data["rows"]["某预期"]
    assert row["evidence"].startswith(("structural#", "field_map", "snapshot", "probe",
                                       "text_unverified"))


def test_put_keeps_explicit_evidence(tmp_path, monkeypatch):
    monkeypatch.setattr(ac, "ROOT", str(tmp_path / "assertions"))
    cache = ac.Cache("P")
    cache.put("某预期", 'expect(page.locator("body")).to_be_visible()',
              evidence="hand#人工确认")
    assert cache.data["rows"]["某预期"]["evidence"] == "hand#人工确认"


def test_schema_accepts_platform_helpers_and_rejects_kind_override():
    """校验规则要跟着实现走：平台 helper 合法，写错字段名的覆盖标记要报清楚。"""
    ok = {"rows": {"x": {"code": '_expect_value(page, "字段A", "1")',
                         "kind": "llm", "evidence": "field_map#字段A"}}}
    assert rs.validate_assertions(ok) == []
    bad = {"rows": {"y": {"code": "expect(page).to_be_visible()",
                          "kind": "override", "evidence": "e"}}}
    errs = rs.validate_assertions(bad)
    assert len(errs) == 1 and "override" in errs[0]
