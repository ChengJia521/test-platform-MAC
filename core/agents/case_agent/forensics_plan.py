# -*- coding: utf-8 -*-
"""待澄清问题的「取证可行性」分类（纯函数，无浏览器、无 web 依赖）。

把平台台账里 open 的待澄清问题分成四类，决定「这条能不能靠填了测试环境自动核」：

- interactive：要触发一个动作后看系统反馈（提示/toast/报错/拦截文案）。这类在
  填了环境 + 采了快照后，可由人在 Edge/平台按白名单动作（查询/筛选/校验/上传模板）
  实机采到——平台给出取证步骤，人执行后一键回填销号。
- snapshot：问的是静态控件事实（下拉有哪些选项、占位提示、最大长度、字段名/菜单名）。
  环境快照已采到的，可直接对照快照核实。
- design_gap：问的是权限/依赖/安全/是否支持等「产品决策/设计口径」，不靠浏览器，
  只能等产品答复或专项确认。
- manual：以上都不命中的兜底，需人肉看或产品答复。

只认语言模式，不认业务词（通用性红线）：换项目这几类问法一致，分类器不用改。
"""

from __future__ import annotations

PLAN_ORDER = ("interactive", "snapshot", "design_gap", "manual")
PLAN_LABELS = {
    "interactive": "需实机触发后看反馈（填环境可核）",
    "snapshot": "静态控件事实（快照可核）",
    "design_gap": "产品/设计决策（不靠浏览器）",
    "manual": "需人工/产品确认",
}
PLAN_HINT = {
    "interactive": "在对应页面填入非法/边界值，执行白名单动作（查询/筛选/校验/上传模板），观察系统反馈文案并回填。",
    "snapshot": "对照已采的环境快照，核对控件枚举/占位/长度等静态事实后回填。",
    "design_gap": "属权限/依赖/安全/能力类决策，需产品或设计确认，不在浏览器取证范围。",
    "manual": "需人工在系统里观察或等产品答复。",
}

# 三类判定词：只认语言模式，不认任何业务词（通用性红线，禁止加项目特例）。
_DESIGN = ("权限", "依赖", "安全", "是否支持", "是否需要", "设计", "能力",
           "能否", "有没有该功能", "是否提供")
_INTERACTIVE = ("提示", "文案", "toast", "报错", "反馈", "警告", "弹窗", "校验",
                "拦截", "提示语", "提示信息", "报错信息", "校验提示", "空态", "占位提示")
_SNAPSHOT = ("选项", "枚举", "下拉", "占位", "最大", "长度", "位数", "字段", "标签",
             "名称", "菜单", "页签", "表头", "列名", "默认值", "必填", "控件", "按钮")


def classify(question: str) -> str:
    """返回 interactive / snapshot / design_gap / manual。"""
    q = str(question or "")
    if any(w in q for w in _DESIGN):
        return "design_gap"
    if any(w in q for w in _INTERACTIVE):
        return "interactive"
    if any(w in q for w in _SNAPSHOT):
        return "snapshot"
    return "manual"


def build_plan(items: list[dict], snapshot: dict | None = None) -> dict:
    """把 open 问题按可行性分组。

    items 形如 question_store.open_items 的列表（需含 id/question/ref）。
    snapshot 为 selectors.summary 的结果或 None。返回结构供视图直接渲染。
    """
    ready = bool(snapshot and snapshot.get("ready"))
    groups: dict[str, list[dict]] = {k: [] for k in PLAN_ORDER}
    for it in items or []:
        cat = classify(it.get("question"))
        groups[cat].append({
            "id": str(it.get("id") or ""),
            "question": str(it.get("question") or ""),
            "ref": str(it.get("ref") or "-"),
        })
    return {
        "snapshot_ready": ready,
        "total": sum(len(v) for v in groups.values()),
        "groups": groups,
        "auto_amenable": len(groups["interactive"]) + len(groups["snapshot"]),
    }


def step_hint(category: str) -> str:
    return PLAN_HINT.get(category, PLAN_HINT["manual"])
