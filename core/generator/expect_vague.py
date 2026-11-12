"""空话预期回收：把「页面元素正常」这类**没有可核对对象**的预期退回澄清。

为什么要单列一层（2026-11-12 官方审计实测）：C 稿 226 条 TODO 里 **122 条**
是「无可确定性抽取的字面量」，逐句看下来它们不是缺页面证据、也不是技术做不到，
而是**预期写成了泛指**：

    页面元素完整展示 / 列表加载中状态 / 数据展示正确 / 界面布局无异常

这类句子长得像断言，其实页面上任何状态都能算通过——执行人判不了 PASS/FAIL。
继续在断言层堆句式规则是白费（任何翻译策略都变不出一个观察点），必须退回
澄清清单让产品给具体判据。

与 `ask_park` 的分工：`ask_park` 管「疑问式标题 / 空占位」两种形态，会把整条
用例剔出 sheet；本模块只管**单句**，不改用例、不删句子、不动步骤↔预期对应，
只在澄清清单里登记「这个模块有哪几句缺判据」。

判据三条同时成立才收（宁少报不误报）：
① 该句过一遍确定性链仍是 todo（翻不出断言）；
② 句中出现**泛指名词**（页面元素/内容/信息/数据/状态/样式/布局/加载中/空态…）；
③ 句中没有引号字面量、也没有点名控件（输入框/下拉框/按钮/列/字段/页签）。

零业务词：①③ 是形态，② 是通用 QA 措辞清单，换项目零改码。
"""

from __future__ import annotations

import re

from core.ui import assertion_rules as _rules
from core.ui.assertion_tokens import split_expect

__all__ = ["scan", "summary"]

# 泛指名词：后面没有可核对对象。只收 QA 通用措辞，不含任何业务词。
_VAGUE = re.compile(
    r"页面元素|界面元素|元素|内容丰富|内容正确|信息完整|信息正确|数据正确|数据完整"
    r"|展示正常|显示正常|展示效果|样式|布局|加载中|加载完成|空态|无异常|一切正常"
    r"|符合预期|功能正常|可正常使用|使用正常")
# 点名了具体构件就不算空话（这几类是执行人真能核对的落点）
_NOUN = re.compile(
    r"输入框|下拉框|文本框|搜索框|按钮|复选框|单选框|页签|标签页|列头|表头|字段|弹窗|提示")
_SAMPLE_MAX = 3


def _is_vague(sentence: str) -> bool:
    s = str(sentence or "")
    if not s or "「" in s or "【" in s:
        return False
    if _NOUN.search(s):
        return False
    if not _VAGUE.search(s):
        return False
    code, kind, _note = _rules._deterministic(s)
    return kind == "todo" and bool(code)


def scan(cases: list[dict]) -> tuple[list[dict], dict]:
    """逐句扫空话预期 → (澄清条目, 统计)。用例本身一字不改。"""
    by_module: dict[str, dict] = {}
    stat = {"sentences": 0, "cases": 0}
    for case in cases or []:
        module = str(case.get("模块") or case.get("页面菜单") or "（未命名模块）")
        hit = [s for s in split_expect(case.get("预期结果")) if _is_vague(s)]
        if not hit:
            continue
        stat["cases"] += 1
        stat["sentences"] += len(hit)
        slot = by_module.setdefault(module, {"n": 0, "samples": [], "refs": []})
        slot["n"] += len(hit)
        for s in hit:
            if s not in slot["samples"] and len(slot["samples"]) < _SAMPLE_MAX:
                slot["samples"].append(s)
        cid = str(case.get("用例编号") or "")
        if cid and cid not in slot["refs"]:
            slot["refs"].append(cid)
    items = []
    for module in sorted(by_module, key=lambda m: -by_module[m]["n"]):
        slot = by_module[module]
        items.append({
            "question": (
                "「%s」有 %d 句预期只写了泛指对象（如「%s」），没有可核对的字段/文案/取值，"
                "执行人判不了 PASS/FAIL。请补充每句要断的具体构件与取值"
                % (module, slot["n"], "」「".join(slot["samples"])))
            , "ref": "、".join(slot["refs"][:12]),
            "source": "expect_vague"})
    stat["modules"] = len(items)
    stat["items"] = len(items)
    return items, stat


def summary(stat: dict) -> str:
    """一行留痕（写进交付审计）。"""
    if not stat or not stat.get("sentences"):
        return "空话预期回收：0 句"
    return ("空话预期回收：%d 条用例的 %d 句预期写法泛（无可核对对象），"
            "已按 %d 个模块登记澄清（不改用例内容）"
            % (stat.get("cases", 0), stat.get("sentences", 0), stat.get("modules", 0)))
