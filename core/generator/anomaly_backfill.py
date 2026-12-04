# -*- coding: utf-8 -*-
"""通用异常覆盖兜底：任意模块若【异常】用例数为 0，按模块含的通用动作信号
注入一组「通用异常」用例，补齐不漏测（异常维度）缺口。

与 special_matrix 互补：special_matrix 按 PRD 明文信号补「安全/幂等/空态(边界)/
性能」，是「需求写了才补」；本层按「模块异常覆盖是否为零」兜底，是「需求没写
异常路径也不能漏」——两者维度不重叠（空态是【边界】，本层全是【异常】）。

四条纪律（与 rule_matrix / special_matrix 同）：
① 纯语言模式：只用通用 UI 动作动词（导出/可视化/提交…）识别模块性质，
   业务词一律不进代码（含注释）；② 断言只写可观测事实（出现错误提示/置灰/
   跳转登录），具体文案以实测为准——不硬编业务消息；③ 仅当该模块【异常】=0
   才注入，已有异常用例的模块不重复造；④ 步骤数=预期数；单文件 ≤300 行。
"""

from __future__ import annotations

from collections import Counter

from core.generator import field_matrix as _fm
from core.generator.dimensions import DIMENSIONS as _DIMENSIONS
from core.generator.dimensions import _PREFIX_DIM

__all__ = ["supplement", "backfill_module", "gaps"]

_ANOMALY_PREFIX = "【异常】"

# 通用动作信号：命中即认为模块涉及该类操作；均为 UI 通用动词，非业务名词
# （刻意只留通用 UI 动词，不收项目专属的具象对象词，避免换项目串味）。
_EXPORT_MARKS = ("导出", "下载")
_VISUAL_MARKS = ("可视化", "图表", "大屏", "看板", "渲染")
_SUBMIT_MARKS = ("提交", "保存", "上传", "新建", "创建", "导入", "发布")


def _case(title, module, menu, steps, expects, prio, note="", pre=""):
    """与 rule_matrix/special_matrix 同构的用例骨架（10 列必须一致）。"""
    return {
        "用例标题": title,
        "前置条件": pre or (f"1. 已登录并进入「{module}」页。" if module else "1. 已登录。"),
        "测试步骤": "\n".join(f"{i}、{s}" for i, s in enumerate(steps, 1)),
        "预期结果": "\n".join(f"{i}、{e}" for i, e in enumerate(expects, 1)),
        "优先级": prio,
        "备注": note,
        "页面菜单": menu or module,
        "模块": module,
        "测试结果": "",
        "截图": "",
    }


import re as _re

# 动词直接写成语言结构（正则），不建可枚举的业务词表：换项目零改动。
# 控件名的包裹：交付稿里【】与「」两种都用（需求原文常用「」），只认【】会让
# 一半模块取不到锚点、边界兜底整条不产出（2026-12-02 某项目实测：字段锚点全空）。
_OPEN = r"[【\[「]"
_CLOSE = r"[】\]」]"
_NAME = _OPEN + r"([^】\]」\n]{1,20})" + _CLOSE
_FIELD_CTX = _re.compile(
    r"(?:输入|填写|选择|录入)[^。；\n]{0,10}" + _NAME
    + r"|" + _NAME + r"[^。；\n]{0,4}(?:输入|填写|选择|录入)")
_ACTION_CTX = _re.compile(
    r"(?:点击|按|提交|保存|新建|创建|发布|导入|查询|搜索|筛选|导出|下载)"
    r"[^。；\n【\]\[「」]{0,6}" + _NAME
    + r"|" + _NAME + r"[^。；\n【\]\[「」]{0,4}"
    r"(?:提交|保存|查询|搜索|导出|下载)")

# (模块, 原因)：模块内找不到可用控件时，该条兜底不产出，登记为覆盖缺口。
_GAPS: list[tuple[str, str]] = []


def gaps() -> list[tuple[str, str]]:
    """本次进程内因缺控件而未产出的兜底条（模块, 原因）。"""
    return list(_GAPS)


# 维度前缀（【正向】【异常】…）不是控件名：宽括号后它们也会被括号正则抓到，
# 直接拿来当锚点会写出「在【正向】输入…」这种执行不了的步骤。
_TAGS = {v[0] for v in _DIMENSIONS.values()} | {
    k.strip("【】") for k, _ in _PREFIX_DIM}


def _anchor(cases: list[dict], pat) -> str:
    """从本模块**已有用例正文**里取一个真实控件名（正则限定上下文用途）。

    兜底用例的步骤不能凭空写「在文本输入框粘贴…」——那是任何页面都成立的废话。
    已有用例的控件名来自需求原文/快照，取它来定位才是可执行的。
    """
    for c in cases or []:
        txt = " ".join(str(c.get(k) or "") for k in ("测试步骤", "用例标题"))
        tags = set(_TAGS) | set(_re.findall(r"【([^】]{1,8})】", str(c.get("用例标题") or "")))
        m = pat.search(txt)
        if m:
            name = (m.group(1) or m.group(2) or "").strip()
            if name and name not in tags:
                return name
    return ""


def _signals(text: str) -> dict:
    t = str(text or "")
    return {
        "export": any(w in t for w in _EXPORT_MARKS),
        "visual": any(w in t for w in _VISUAL_MARKS),
        "submit": any(w in t for w in _SUBMIT_MARKS),
    }


def backfill_module(module: str, menu: str, cases: list[dict]) -> list[dict]:
    """模块内【异常】=0 才注入；返回新增的通用异常用例列表（可能为空）。"""
    if not module:
        return []
    if any(str(c.get("用例标题") or "").startswith(_ANOMALY_PREFIX) for c in cases):
        return []
    # 信号来源：模块名 + 该模块已有用例的全部文本（标题/步骤/预期/前置/备注）。
    blob = " ".join([
        module,
        *(str(c.get(k) or "") for c in cases
          for k in ("用例标题", "测试步骤", "预期结果", "前置条件", "备注")),
    ])
    sig = _signals(blob)
    out: list[dict] = []

    # —— 通用三件套（任何交互模块都成立）——
    out.append(_case(
        "【异常】接口调用超时或网络异常时给出错误提示", module, menu,
        [f"在「{module}」页通过【{_anchor(cases, _ACTION_CTX) or _anchor(cases, _FIELD_CTX) or module}】发起一次页面操作，使后端接口超时或网络中断（断开网络后操作）。",
         "观察页面提示区域。"],
        ["页面出现错误/超时提示（具体文案以实测为准），停在当前页、未进入结果页。",
         "未因超时导致页面崩溃或无响应；网络恢复后重试可完成本次操作。"],
        "P1",
        note="通用异常兜底：报错具体文案、超时阈值与重试策略以实测为准"))
    out.append(_case(
        "【异常】当前账号无操作权限时功能受限", module, menu,
        ["使用无该模块操作权限的账号登录并进入模块页。",
         "尝试执行模块内的操作。"],
        ["功能入口置灰或点击后提示无权限（具体文案以实测为准）。",
         "未执行越权操作，数据不被非法修改。"],
        "P1",
        note="通用异常兜底：无权限提示文案与置灰粒度以实测为准"))
    out.append(_case(
        "【异常】登录态失效后操作被引导重新登录", module, menu,
        ["进入模块页后使登录态过期（等待会话超时或清除登录态）。",
         "在页面发起一次操作。"],
        ["系统提示登录失效并跳转登录页（或弹出登录框），具体文案以实测为准。",
         "未在无登录态下完成操作；重新登录后可继续执行。"],
        "P1",
        note="通用异常兜底：会话超时时长与跳转方式以实测为准"))

    # —— 信号触发（模块确实涉及该类操作才加，避免无中生有）——
    if sig["export"]:
        out.append(_case(
            "【异常】导出或下载失败时有失败提示且不生成残缺文件", module, menu,
            ["在模块页点击导出/下载。",
             "制造导出失败条件（如存储不可用、超出系统导出上限）。"],
            ["页面给出导出失败提示（具体文案以实测为准），未生成残缺文件。",
             "提供重试入口或明确告知失败原因；已生成的不完整文件不被误用。"],
            "P1",
            note="通用异常兜底：导出失败提示与重试方式以实测为准"))
    if sig["visual"]:
        out.append(_case(
            "【异常】数据异常或渲染失败时给出异常提示而非崩溃", module, menu,
            ["在模块页加载一份数据格式异常/缺失的源数据。",
             "观察图表/可视化区域的反馈。"],
            ["可视化区域给出异常提示（具体文案以实测为准），而非白屏或脚本报错。",
             "异常区域之外的其余区块仍照常展示，不影响整体使用。"],
            "P1",
            note="通用异常兜底：渲染异常提示与降级策略以实测为准"))
    if sig["submit"]:
        out.append(_case(
            "【异常】服务端整体不可用（5xx）时提交被拒并提示", module, menu,
            ["在模块页填写合法数据后点击提交。",
             "制造服务端 5xx（服务不可用）。"],
            ["提交被拒绝，页面给出服务异常提示（具体文案以实测为准）。",
             "已填写数据保留在页面可重试，未产生重复或脏数据。"],
            "P1",
            note="通用异常兜底：5xx 提示文案与数据保留策略以实测为准"))
    return out


def supplement(requirement: str, cases: list[dict]) -> tuple[list[dict], dict]:
    """对所有模块补异常兜底：按模块分组，异常=0 的模块注入通用异常用例。

    与 field_matrix.supplement 同口径：按模块名分组、标题带模块去重、菜单取模块映射。
    不扫 PRD 章节——本层只看「模块现有异常覆盖是否为零」，与 PRD 是否写异常无关。
    """
    names = [n for n, _ in Counter(
        str(c.get("模块") or "").strip() for c in cases
        if str(c.get("模块") or "").strip()).most_common()]
    titles = {_fm._key(c.get("模块"), c.get("用例标题")) for c in cases}
    menus = {str(c.get("模块") or "").strip(): str(c.get("页面菜单") or "").strip()
             for c in cases}
    by_module: dict[str, list[dict]] = {}
    for c in cases:
        m = str(c.get("模块") or "").strip()
        if m:
            by_module.setdefault(m, []).append(c)
    added: list[dict] = []
    hits = {"modules_checked": len(by_module), "modules_filled": 0, "added": 0}
    for module in names:
        rows = backfill_module(module, menus.get(module, module),
                              by_module.get(module, []))
        if rows:
            hits["modules_filled"] += 1
        for c in rows:
            key = _fm._key(module, c["用例标题"])
            if key in titles:
                continue
            titles.add(key)
            added.append(c)
    hits["added"] = len(added)
    return added, hits
