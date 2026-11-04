"""提示类 / 展示类预期的结构断言锁（2026-11-01 全量真机归因）。

真机事实（run 20261101-174506）：
- 预期「非法车牌号」，页面提示的是「车牌号格式错误」→ 断文案永不通过，
  但「有没有给出错误反馈」可判定 → 断错误区域可见；
- 预期「最新定位数据」「定位数据」，页面写的是「车辆最后定位」→ 取页面真有的
  片段来断，取不到就留 TODO，**绝不臆造页面文案**；
- 无项目上下文 / 没侦察过（check=none）时不动，保持原行为。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.ui import assertion_map as am         # noqa: E402
from core.ui import assertion_types as at       # noqa: E402
from core.ui import page_evidence as ev         # noqa: E402


@pytest.fixture()
def snap(tmp_path, monkeypatch):
    """造快照：有「车牌号」「车辆最后定位」，没有「非法车牌号」「最新定位数据」。"""
    root = tmp_path / "selroot"
    (root / "甲项目").mkdir(parents=True)
    (root / "甲项目" / "v.html").write_text(
        "<html><body>车牌号 车牌号格式错误 车辆最后定位 定位时间 经纬度 在线状态"
        "</body></html>", encoding="utf-8")
    monkeypatch.setattr(ev, "ROOT", str(root))
    ev._text_of.cache_clear()

    class _Ctx:
        project = "甲项目"
    monkeypatch.setattr(am, "_ctx_project", lambda: "甲项目", raising=False)
    monkeypatch.setattr(ev, "_project", lambda: "甲项目")
    yield
    ev._text_of.cache_clear()


def test_tip_without_evidence_becomes_error_region(snap):
    """「提示 X」而页面查无此词 → 断结构（错误区域可见），不断措辞。"""
    code, kind, note = am.one("提示「非法车牌号」并可重新输入")
    assert kind == "weak" and code == "_expect_error_region(page)"
    assert "错误提示区域" in note


def test_tip_with_evidence_keeps_text_assert(snap):
    """页面上真有这句提示 → 照旧断文案（能抓文案回归，别白降级）。"""
    code, kind, _ = am.one("提示「车牌号格式错误」")
    assert kind == "text" and "车牌号格式错误" in code


def test_view_literal_takes_real_fragment(snap):
    """「展示 X」X 查无此词 → 断页面真有的片段（弱断言），不断 X。"""
    code, kind, note = am.one("结果区展示「定位经纬度」")
    assert kind == "weak" and 'to_contain_text("经纬度")' in code
    assert "查无此词" in note and "经纬度" in note


def test_view_fragment_never_picks_meaningless_short_word(snap):
    """片段下限 3 字：只剩「数据」这种 2 字残片时宁可留 TODO，不做假通过。"""
    code, kind, _ = am.one("结果区展示「最新定位数据」")
    assert kind == "todo" and 'to_contain_text("数据")' not in code


def test_view_literal_without_fragment_leaves_todo(snap):
    """一个片段都取不到 → TODO，写明原因；绝不臆造页面文案。"""
    code, kind, note = am.one("结果区展示「最新定位数据」")
    assert kind == "todo" and "查无此词" in code
    assert "取不到片段" in note


def test_no_project_keeps_text_assert(monkeypatch):
    """无项目上下文（未侦察）→ 保持原行为，不擅自降级（与 page_evidence 同口径）。"""
    monkeypatch.setattr(ev, "_project", lambda: "")
    code, kind, _ = am.one("提示「非法车牌号」")
    assert kind == "text" and "非法车牌号" in code


def test_error_region_helper_emitted_with_generic_selectors():
    """运行时 helper 必须随脚本下发，且只认通用错误载体（不写业务类名）。"""
    body = at.ASSERT_TYPE_HELPERS
    assert "def _expect_error_region(" in body
    assert "[role=alert]" in body and ".u-form-item__error" in body


def test_empty_state_and_disabled_are_not_error_regions(snap):
    """「无数据提示」「置灰」是状态不是错误反馈 → 不许改成断错误区域。

    2026-11-01 第一次收紧时把它们算进提示类，当场把 3 条本来通过的用例
    （空态提示 / 按钮置灰）断成「必须出现错误区域」，全量里直接变红。
    """
    for text in ("查询无定位数据时展示无数据提示",
                 "校验未通过时开始查询按钮置灰",
                 "全部行校验不通过时【查看结果】禁用"):
        code, kind, _ = am.one(text)
        assert "_expect_error_region" not in code, text
