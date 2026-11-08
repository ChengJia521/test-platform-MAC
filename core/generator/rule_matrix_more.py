# -*- coding: utf-8 -*-
"""PRD 明文规则第二组句式：位数边界 / 大小写 / 留空合法 / 完成提示 / 保留期。

与既有层的能力边界（新增前已逐层核对，2026-11-06 mac 侧对照稿指出 5 条真缺口）：
- `field_spec` 长度类目只认「上限/下限/区间」（≤N 字符），不认「N位/M位号」
  这种**合法位数集合**，也不认「不区分大小写」；
- `rule_matrix.limit_cases` 只认数量单位（个/条/行/项），不认「近 N 个月」保留期；
- `rule_matrix.branch_cases` 只认「【按钮】：响应」，不认「用户未填写：为空」
  这种留空=合法口径；
- 没有任何层产出异步任务完成提示（Toast）。

五类判据全部是 PRD 逐字句式，命中即产、抽不到返回空：

    位数边界   「…+5位/6位号」→ 合法位数可过、其余位数被拦截
    大小写     「不区分大小写」→ 小写形式取值照常受理
    留空合法   「X：用户未填写：为空」→ 不填提交不被拦截
    完成提示   「Toast提示：{文件名称}后台处理完成…」→ 异步完成后核对提示
    保留期     「至多保留…近三个月…缓存」→ 列表只保留时间窗内的记录

四条纪律与 `rule_matrix` 完全一致：只按句式触发；字段名/提示语/期限一律取自
本段原文；步骤数必须等于预期数；抽出的词只在本条用例内用。
"""

from __future__ import annotations

import re

__all__ = ["format_cases", "caseless_cases", "empty_ok_cases",
           "toast_cases", "keep_cases", "build", "supplement"]

# 「…+5位/6位号」：合法位数集合。要求「号」收尾，避开「5位数字长度上限」这类
# 普通长度语义（那是 field_spec 的地盘）。
_DIGIT_SPAN = re.compile(r"(?P<lo>\d{1,2})\s*位\s*/\s*(?P<hi>\d{1,2})\s*位号")
_CASELESS = re.compile(r"不区分大小写")

# 「X：用户未填写：为空」——留空是合法口径（不是缺失待澄清）。
_EMPTY_OK = re.compile(
    r"(?P<field>[^\s：:，。；、（）()\n]{2,16})\s*[：:]\s*用户未填写\s*[：:]\s*为空")

# 「Toast提示：{文件名称}后台处理完成，请至「X」查看」——异步完成的用户通知。
_TOAST = re.compile(r"[Tt]oast提示\s*[：:]\s*(?P<msg>[^\n；;。]{4,80})")

# 「至多保留…近三个月…缓存」——下载记录的时间窗。期限常写作中文数字。
_KEEP = re.compile(
    r"(?:至多|最多)?保留[^\n；。]{0,40}?近\s*(?P<n>\d{1,2}|[一二三四五六七八九十]{1,3})\s*个?月")
_CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7,
           "八": 8, "九": 9, "十": 10}


def _num(s: str) -> int:
    s = str(s or "").strip()
    if s.isdigit():
        return int(s)
    if len(s) == 1:
        return _CN_NUM.get(s, 0)
    if len(s) == 2 and s[1] == "十":
        return _CN_NUM.get(s[0], 0) * 10
    return _CN_NUM.get(s[-1], 0) if "十" in s else 0

_ORDINAL = re.compile(r"^(?:[a-zA-Z][.．、]|（\d+）|\(\d+\)|\d+[.．、]|-{2,}|—+)\s*")


def _clean(s: str) -> str:
    return _ORDINAL.sub("", re.sub(r"\s+", " ", str(s or "")).strip())


def _case(title: str, module: str, menu: str, steps: list[str],
          expects: list[str], prio: str, note: str = "") -> dict:
    """与其它补全层同构的骨架（10 列必须一致）。"""
    return {
        "用例标题": title[:60],
        "前置条件": f"1. 已登录并进入「{module}」页。" if module else "1. 已登录。",
        "测试步骤": "\n".join(f"{i}、{s}" for i, s in enumerate(steps, 1)),
        "预期结果": "\n".join(f"{i}、{e}" for i, e in enumerate(expects, 1)),
        "优先级": prio,
        "备注": note,
        "页面菜单": menu or module,
        "模块": module,
        "测试结果": "",
        "截图": "",
    }


def _act(plan: dict | None, default: str = "查询") -> str:
    return str((plan or {}).get("action") or default)


# ------------------------------------------------------------ 一类：位数边界
def format_cases(text: str, module: str, menu: str,
                 plan: dict | None = None) -> list[dict]:
    """「…+5位/6位号」→ 端点级用例：合法下限/上限各一条、越界两端各一条。

    V3.2 边界值要求**每个端点一条**（-1/边界/+1 各自可判定）。把 4/5/6/7 位压进
    一条，任一端点崩了分不清是哪个——所以拆成 4 条，每条 1 步 1 预期、无占位符。
    非法端的预期只写可判定事实（被拦截、不发起查询），拦截反馈文案归备注待澄清。
    """
    body = str(text or "")
    out: list[dict] = []
    seen: set[tuple[int, int]] = set()
    act = _act(plan)
    for m in _DIGIT_SPAN.finditer(body):
        lo, hi = int(m.group("lo")), int(m.group("hi"))
        if lo <= 0 or hi <= lo or (lo, hi) in seen:
            continue
        seen.add((lo, hi))
        src = m.group(0)
        # 合法下限 lo / 合法上限 hi / 越界下端 lo-1 / 越界上端 hi+1，各一条
        out.append(_case(
            f"【边界】取值 {lo} 位（合法下限）通过校验",
            module, menu,
            [f"按本段格式规则构造 {lo} 位合法取值，点击【{act}】。"],
            [f"{lo} 位取值通过校验，查询请求被触发，页面无位数类报错提示。"],
            "P1", note=f"位数取自需求原文「{src}」；前缀结构照抄原文"))
        out.append(_case(
            f"【边界】取值 {hi} 位（合法上限）通过校验",
            module, menu,
            [f"按本段格式规则构造 {hi} 位合法取值，点击【{act}】。"],
            [f"{hi} 位取值通过校验，查询请求被触发，页面无位数类报错提示。"],
            "P1", note=f"位数取自需求原文「{src}」；前缀结构照抄原文"))
        out.append(_case(
            f"【边界】取值 {lo - 1} 位（低于下限）被校验拦截",
            module, menu,
            [f"构造 {lo - 1} 位取值，点击【{act}】。"],
            [f"{lo - 1} 位取值被校验拦截，不发起查询。"],
            "P1", note=f"位数取自需求原文「{src}」；拦截反馈文案需求未写，以实测为准"))
        out.append(_case(
            f"【边界】取值 {hi + 1} 位（高于上限）被校验拦截",
            module, menu,
            [f"构造 {hi + 1} 位取值，点击【{act}】。"],
            [f"{hi + 1} 位取值被校验拦截，不发起查询。"],
            "P1", note=f"位数取自需求原文「{src}」；拦截反馈文案需求未写，以实测为准"))
    return out


# ------------------------------------------------------------ 二类：大小写
def caseless_cases(text: str, module: str, menu: str,
                   plan: dict | None = None) -> list[dict]:
    """「不区分大小写」→ 小写形式取值照常受理一条。"""
    if not _CASELESS.search(str(text or "")):
        return []
    act = _act(plan)
    return [_case(
        "【正向】取值不区分大小写",
        module, menu,
        [f"将一个合法取值改为全小写形式后点击【{act}】。"],
        ["取值未因大小写形式被拦截，查询请求被触发，页面无校验拦截提示。"],
        "P2",
        note="需求原文写明「不区分大小写」；与合法位数取值共用同一处输入口")]


# ------------------------------------------------------------ 三类：留空合法
def empty_ok_cases(text: str, module: str, menu: str,
                   plan: dict | None = None) -> list[dict]:
    """「X：用户未填写：为空」→ 留空是合法口径，提交不被拦截。"""
    body = str(text or "")
    out: list[dict] = []
    seen: set[str] = set()
    act = _act(plan)
    for m in _EMPTY_OK.finditer(body):
        field = _clean(m.group("field"))
        if not field or field in seen:
            continue
        seen.add(field)
        out.append(_case(
            f"【边界】{field}留空提交不受拦截",
            module, menu,
            [f"其余条件齐备、{field}不填任何值，直接点击【{act}】。"],
            [f"不因「{field}」为空被校验拦截，查询请求被触发，后续页面无报错提示。"],
            "P1",
            note="需求原文写明「用户未填写：为空」——留空属合法口径而非缺失；"
                 "留空时的默认行为（是否取默认值）以实测为准"))
    return out


# ------------------------------------------------------------ 四类：完成提示
def toast_cases(text: str, module: str, menu: str,
                plan: dict | None = None) -> list[dict]:
    """「Toast提示：{文件名称}后台处理完成…」→ 异步完成后核对提示内容。"""
    body = str(text or "")
    out: list[dict] = []
    seen: set[str] = set()
    for m in _TOAST.finditer(body):
        msg = _clean(m.group("msg"))
        if len(msg) < 4 or msg in seen:
            continue
        seen.add(msg)
        out.append(_case(
            "【正向】异步任务完成后页面给出完成提示",
            module, menu,
            ["发起一次会进入异步处理的操作。",
             "不离开页面，等待任务处理完成。"],
            [f"页面出现完成提示，内容与需求一致：「{msg}」"
             "（花括号占位按实际值替换）。"],
            "P2",
            note=f"提示语逐字取自需求原文「{m.group(0)[:40]}」；"
                 "提示的出现时机（处理完成即弹/刷新后出现）以实测为准"))
    return out


# ------------------------------------------------------------ 五类：保留期
def keep_cases(text: str, module: str, menu: str,
               plan: dict | None = None) -> list[dict]:
    """「至多保留…近三个月…缓存」→ 列表只保留时间窗内的记录。"""
    body = str(text or "")
    out: list[dict] = []
    seen: set[int] = set()
    for m in _KEEP.finditer(body):
        n = _num(m.group("n"))
        if n <= 0 or n in seen:
            continue
        seen.add(n)
        out.append(_case(
            f"【边界】下载记录仅保留近 {n} 个月",
            module, menu,
            ["打开下载记录列表。",
             "逐条核对列表中记录的生成日期与当前日期的距离。",
             f"如有生成时间超过 {n} 个月的存量记录，核对其是否仍展示。"],
            [f"列表成功打开，展示近 {n} 个月内的下载记录。",
             f"每条记录的生成日期都落在近 {n} 个月时间窗内。",
             f"超过 {n} 个月的存量记录不再展示。"],
            "P2",
            note=f"期限取自需求原文「{m.group(0)[:30]}」；时间边界当天"
                 "（恰好第 N 个月）算窗内还是窗外，需求未写死，以实测为准并记入报告"))
    return out


# ------------------------------------------------------------ 汇总入口
def build(text: str, module: str = "", menu: str = "",
          plan: dict | None = None) -> list[dict]:
    """一段需求 → 五类明文规则用例（没信号就返回空列表）。"""
    body = str(text or "")
    return (format_cases(body, module, menu, plan)
            + caseless_cases(body, module, menu, plan)
            + empty_ok_cases(body, module, menu, plan)
            + toast_cases(body, module, menu, plan)
            + keep_cases(body, module, menu, plan))


# ------------------------------------------------------------ 批量挂载
def supplement(requirement: str, cases: list[dict]) -> tuple[list[dict], dict]:
    """在已有用例上补第二组明文规则：按章节匹配模块，标题去重（同模块口径）。"""
    from collections import Counter

    from core.generator import field_matrix as _fm
    from core.generator import sections as _sec
    from core.generator.action_plan import action_plan

    names = [n for n, _ in Counter(
        str(c.get("模块") or "").strip() for c in cases
        if str(c.get("模块") or "").strip()).most_common()]
    titles = {_fm._key(c.get("模块"), c.get("用例标题")) for c in cases}
    menus = {str(c.get("模块") or "").strip(): str(c.get("页面菜单") or "").strip()
             for c in cases}
    added: list[dict] = []
    hits = {"sections": 0, "added": 0}
    for title, body in _fm._scope_sections(requirement):
        module = (_fm._match_module(title, names) or _sec.short_title(title)
                  or _fm._by_body(body, names) or (names[0] if names else "功能规则"))
        menu = menus.get(module, module)
        rows = build(body, module, menu, action_plan(body))
        if rows:
            hits["sections"] += 1
        for c in rows:
            key = _fm._key(module, c["用例标题"])
            if key in titles:
                continue
            titles.add(key)
            added.append(c)
    hits["added"] = len(added)
    return added, hits
