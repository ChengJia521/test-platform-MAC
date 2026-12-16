#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""两轮用例的语义要点漂移：只比可观察断言要点，不比措辞与用例条数。"""
from __future__ import annotations

import re

_TP_RE = re.compile(r"TP-\d+")
_PUNCT = re.compile(
    r"[\s，,。.；;、：:！!？?「」『』【】\[\]\"'“”‘’（）()《》<>—\-/]+")
_QUOTED = re.compile(r"[「『“\"'`]([^」』”\"'`]{1,40})[」』”\"'`]")
_NUM = re.compile(
    r"(?<![A-Za-z0-9_.])(\d+(?:\.\d+)?)\s*"
    r"(%|[A-Za-z]{1,6}|个|条|件|笔|元|次|天|小时|分钟|秒|页|位|人|米|公斤|kg|g|MB|GB|KB)?")
_IDENT = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z_][A-Za-z0-9_]{1,30}(?![A-Za-z0-9_])")
_ACTION = re.compile(
    r"(?:跳转(?:至|到)?|进入|打开|回到|弹出)\s*[【「“\"']?"
    r"([^，。；,;：:并后且及、\s【「“\"']{1,10})")
_DIALOG = re.compile(r"([\u4e00-\u9fa5A-Za-z0-9_]{2,12})(?:弹窗|页面|表单)")
_MOD = re.compile(
    r"^(?:该|此|本|原|新|所选|当前|列表|页面|表单|弹窗|其中|中|的|提交后|"
    r"点击后|查询后|修改后|重置后|导入后|上传后|保存后|显示|展示|所有|全部|"
    r"每条|每行|对应|相关|其他|其|并且|且|后|内|上|下|与|和|或|及|并|点击|上述)+")
_SUFFIX = re.compile(r"(?:页面|页|弹窗|表单|窗口|提示|对话框|框)$")
_BAD_TARGET = {"提示", "弹窗", "页面", "表单", "框", "列表", "成功", "失败", "无", "空"}
_STATE = re.compile(
    r"(?:成功|失败|通过|拒绝|正常|异常|有效|无效|只读|可编辑|禁用|启用|"
    r"必填|可选|为空|非空|置灰|高亮|不可用|可用|已删除|已取消|已完成|进行中|"
    r"待处理|待确认|已提交|已保存|已加载|默认|生效|失效|解除|锁定|解锁|激活|"
    r"停用|暂停|恢复|开启|关闭|选中|勾选)")
_FIELD = re.compile(
    r"([\u4e00-\u9fa5A-Za-z_]{2,10})(?:字段|列|按钮|菜单)")


def _norm(text: str) -> str:
    return _PUNCT.sub("", str(text or "")).lower()


def _clean_target(text: str) -> str:
    t = _SUFFIX.sub("", str(text or ""))
    return _norm(_MOD.sub("", t))


def assertion_points(expected: str) -> set[str]:
    """从预期结果提取通用可观察要点（不含任何项目业务词表）。"""
    s = str(expected or "")
    pts: set[str] = set()
    for m in _QUOTED.finditer(s):
        if _norm(m.group(1)):
            pts.add("lit:" + _norm(m.group(1)))
    for m in _NUM.finditer(s):
        pts.add("num:" + m.group(1) + (m.group(2) or ""))
    for m in _IDENT.finditer(s):
        pts.add("field:" + m.group(0).lower())
    for m in _ACTION.finditer(s):
        t = _clean_target(m.group(1))
        if len(t) >= 2 and t not in _BAD_TARGET:
            pts.add("act:" + t)
    for m in _DIALOG.finditer(s):
        t = _clean_target(m.group(1))
        if len(t) >= 2 and t not in _BAD_TARGET:
            pts.add("act:" + t)
    for m in _STATE.finditer(s):
        pts.add("state:" + m.group(0))
    for m in _FIELD.finditer(s):
        p = re.split(r"[点击上述该此出现显示提示勾选返回保持进行完成需应可]", m.group(1))[0]
        t = _norm(_MOD.sub("", p))
        if len(t) >= 2:
            pts.add("field:" + t)
    return pts


def assertion_sig(cases: list[dict]) -> dict[str, set[str]]:
    """按 TP 汇总该点所有用例预期结果的要点并集。"""
    grouped: dict[str, set[str]] = {}
    for c in cases or []:
        pts = assertion_points(str(c.get("预期结果") or ""))
        for tp in set(_TP_RE.findall(str(c.get("备注") or ""))):
            grouped.setdefault(tp, set()).update(pts)
    return grouped


def semantic_drift(a_cases: list[dict], b_cases: list[dict]) -> float:
    """按 TP 要点集合 Jaccard 相似度汇总整体漂移，整点缺失记 0 相似。"""
    a, b = assertion_sig(a_cases), assertion_sig(b_cases)
    keys = set(a) | set(b)
    if not keys:
        return 0.0
    sims: list[float] = []
    for k in keys:
        pa, pb = a.get(k, set()), b.get(k, set())
        if not pa and not pb:
            sims.append(1.0)
        elif not pa or not pb:
            sims.append(0.0)
        else:
            sims.append(len(pa & pb) / len(pa | pb))
    return round(1.0 - sum(sims) / len(sims), 4)
