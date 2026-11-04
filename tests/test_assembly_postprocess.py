"""真机 9 条失败的通用层修复回归（2026-11-02 下午）。

对应 run 20261101-205555 的四类根因，修复全在通用层（语言模式/装配编排），
业务事实只进项目配置（vocab_alias.json 的 field_alias）：
- test_59 条件句式预期落成 to_contain_text("保留") → 条件句 TODO + 保留【X】断对象；
- test_61 「恢复…显示（3条轨迹）」→ 表格行数假断言 → canvas 弱断言；
- test_35 异步查询后断言默认 5s → 装配期放宽 60s；
- test_82 文档「定位时间」页面「车辆最后定位」→ 字段别名改写（项目配置）。
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest                                                    # noqa: E402

from core.ui import assertion_rules as ar                        # noqa: E402
from core.ui import field_alias as fa                            # noqa: E402
from core.ui import page_evidence as pe                          # noqa: E402
from core.ui import step_targets as tg                           # noqa: E402


# ------------------------------------------------------ 条件句式与「保留」
def test_conditional_expectation_is_todo_not_literal():
    """「若A则B；若未A则C」无法用单断言表达 → TODO，绝不落成断「保留」字面。"""
    code, kind, _ = ar._deterministic(
        "若按实时位置口径保留【批量查询】图标则可点击进入上传页；"
        "若未保留则该区域无图标")
    assert kind == "todo"
    assert "条件句式" in code


def test_keep_bracketed_entry_becomes_presence_assert(monkeypatch):
    """「保留【X】」且页面有 X → 断 X 可见（弱断言），不断「保留」二字。"""
    monkeypatch.setattr(pe, "has", lambda phrase, project="": True)
    code, kind, _ = ar._deterministic("结果列表页保留【某查询入口】图标")
    assert kind == "weak"
    assert 'get_by_text("某查询入口")' in code


def test_keep_without_evidence_is_todo(monkeypatch):
    """「保留【X】」的 X 页面查无证据 → TODO，不猜入口名。"""
    monkeypatch.setattr(pe, "has", lambda phrase, project="": False)
    code, kind, _ = ar._deterministic("结果列表页保留【某查询入口】图标")
    assert kind == "todo"


# ------------------------------------------------------ canvas 轨迹条数
def test_restored_track_count_is_canvas_weak():
    """「恢复…显示（3条轨迹）」是地图内部渲染 → canvas 弱断言，不是表格行数。"""
    code, kind, _ = ar._deterministic(
        "返回结果列表页后恢复多对象轨迹显示（3条轨迹）")
    assert kind == "weak"
    assert "canvas" in code


# ------------------------------------------------------ 装配后处理
def _units_with_query():
    return [
        {"step_no": "1", "raw": "1、输入车牌号并点击【查询】",
         "lines": ['    _click_named(page, "查询")']},
        {"step_no": "2", "raw": "2、查看结果区", "lines": []},
    ]


def test_async_bump_adds_timeout(monkeypatch):
    """查询动作之后的断言没写 timeout → 追加 60s（异步结果等得不够久=假失败）。"""
    monkeypatch.setattr(fa, "aliases", lambda name: [])
    row = {"code": 'expect(page.get_by_text("某指标").or_('
                   'page.get_by_text("暂无")).first).to_be_visible()',
           "kind": "llm", "note": "回填"}
    units = _units_with_query()
    tg.post_process(units, units[1], row)
    assert "timeout=60000" in row["code"]


def test_no_async_trigger_keeps_code(monkeypatch):
    """没有异步动作的断言一字不动（已带 timeout 的也不动）。"""
    monkeypatch.setattr(fa, "aliases", lambda name: [])
    row = {"code": 'expect(page.get_by_text("某标题")).to_be_visible()',
           "kind": "llm", "note": ""}
    tg.post_process([{"step_no": "1", "raw": "1、打开页面",
                      "lines": ["    _goto(page)"]}],
                    {"step_no": "1"}, row)
    assert row["code"] == 'expect(page.get_by_text("某标题")).to_be_visible()'


def test_field_alias_rewrites_missing_copy(monkeypatch):
    """get_by_text 的字段在页面查无此词、别名表有 → 改 _expect_any_text 弱断言。"""
    monkeypatch.setattr(fa, "aliases", lambda name: ["页面真叫法"] if name == "文档字段" else [])
    monkeypatch.setattr(pe, "check", lambda phrase, project="": "miss")
    row = {"code": 'expect(page.get_by_text("文档字段")).to_be_visible()',
           "kind": "llm", "note": "回填"}
    tg.post_process(_units_with_query(), {"step_no": "2"}, row)
    assert row["code"].startswith('_expect_any_text(page, "文档字段", "页面真叫法"')
    assert "wait=60" in row["code"]          # 查询动作后等待同步放宽
    assert row["kind"] == "weak"


def test_field_alias_not_applied_when_evidence_ok(monkeypatch):
    """页面真有这个词（hit）→ 保持原断言（精确断言能抓文案回归）。"""
    monkeypatch.setattr(fa, "aliases", lambda name: ["别名"] )
    monkeypatch.setattr(pe, "check", lambda phrase, project="": "hit")
    row = {"code": 'expect(page.get_by_text("文档字段")).to_be_visible()',
           "kind": "llm", "note": ""}
    tg.post_process(_units_with_query(), {"step_no": "2"}, row)
    assert row["code"] == 'expect(page.get_by_text("文档字段")).to_be_visible(timeout=60000)'


def test_field_alias_project_config_roundtrip(tmp_path, monkeypatch):
    """field_alias 走项目配置：有配置读到别名，无配置/坏配置 = 空表。"""
    monkeypatch.setattr("core.project_config.load",
                        lambda proj, name, default, cache=False:
                        {"field_alias": {"字段甲": ["页面叫法"]}}
                        if proj == "P" else (_ for _ in ()).throw(ValueError("bad")))
    fa.use("P")
    assert fa.aliases("字段甲") == ["页面叫法"]
    fa.use("")
    assert fa.aliases("字段甲") == []
