"""生成侧 `nav_entries` 工具回归：根治「导航名写成页面控件断言」一类假 miss。

守三件事（全用虚构项目/名字，零业务词）：
1. **采到的入口名判 true** —— 模型据此写「进入 X 页面」而非「X」列表断言；
2. **没采到 / 没挂上下文降级为 false 且不报错** —— 通用性底线，行为与改造前一致；
3. **换项目不串** —— A 项目的入口不会被当成 B 项目的入口（验收=换项目不再犯）。
"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.agents.case_agent import graph, prompt, tools
from core.agents.case_agent import tools_io, tools_nav
from core.ui import menu_nav, menu_tree

PROJ_A = "虚构项目甲"
PROJ_B = "虚构项目乙"


@pytest.fixture
def fake_menu(monkeypatch):
    """用虚构菜单树替换事实源；名字全是项目专属词、只活在本测试里。"""
    trees = {
        PROJ_A: [("总览台", ["车辆总览", "船舶总览"])],
        PROJ_B: [("结算台", ["对账页"])],
    }
    routes = {PROJ_A: ["报表中心"], PROJ_B: ["发票页"]}
    monkeypatch.setattr(menu_tree, "grouped",
                        lambda p: trees.get(str(p) or "", []))
    monkeypatch.setattr(menu_tree, "route_items",
                        lambda p: routes.get(str(p) or "", []))
    tools_io.set_context(project=PROJ_A, kind="", doc="")
    yield
    tools_io.set_context(project="", kind="", doc="")


def _invoke(name=""):
    raw = tools_nav.nav_entries.invoke({"name": name})
    if not isinstance(raw, str) or not raw.lstrip().startswith("{"):
        return {"failed": True, "error": str(raw)}  # 异常时工具按约定返回文本
    return json.loads(raw)


# ---------------------------------------------------------------- 判据接线
def test_menu_item_is_entry(fake_menu):
    out = _invoke("车辆总览")
    assert out["ok"] is True and out["is_entry"] is True


def test_top_group_and_route_title_are_entries(fake_menu):
    assert _invoke("总览台")["is_entry"] is True       # 一级菜单
    assert _invoke("报表中心")["is_entry"] is True     # 路由页标题


def test_whitespace_is_normalized(fake_menu):
    assert _invoke(" 车辆 总览 ")["is_entry"] is True


def test_unknown_name_is_not_entry(fake_menu):
    out = _invoke("随便一个字段名")
    assert out["ok"] is True and out["is_entry"] is False


def test_empty_name_lists_all_entries(fake_menu):
    out = _invoke("")
    assert out["ok"] is True
    for name in ("总览台", "车辆总览", "船舶总览", "报表中心"):
        assert name in out["entries"]


# ---------------------------------------------------------------- 通用性底线
def test_no_project_context_degrades(fake_menu):
    tools_io.set_context(project="", kind="", doc="")
    assert _invoke("车辆总览")["is_entry"] is False


def test_cross_project_does_not_leak(fake_menu):
    """A 的入口在 B 项目下不算入口——换项目不再犯的核心断言。"""
    tools_io.set_context(project=PROJ_B, kind="", doc="")
    assert _invoke("车辆总览")["is_entry"] is False
    assert _invoke("对账页")["is_entry"] is True


def test_menu_tree_failure_degrades_not_crash(fake_menu, monkeypatch):
    def boom(_):
        raise RuntimeError("采集文件坏")
    monkeypatch.setattr(menu_tree, "grouped", boom)
    out = _invoke("车辆总览")
    assert out.get("failed") or "失败" in out.get("error", "") or out.get("is_entry") is False


# ---------------------------------------------------------------- 接线与引导
def test_tool_is_registered():
    assert tools.nav_entries is not None
    assert "nav_entries" in [t.name for t in graph.TOOLS]


def test_prompt_tells_model_to_distinguish_entry_from_field():
    assert "nav_entries" in prompt.SYSTEM_PROMPT
    assert "is_entry=true" in prompt.SYSTEM_PROMPT
    assert "导航" in prompt.SYSTEM_PROMPT
