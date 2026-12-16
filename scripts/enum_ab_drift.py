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


def contract_core(frozen: list[dict]) -> dict[str, set[str]]:
    """冻结测试点的契约核心要点：取其预期与动作文本的通用可观察要点并集。"""
    cores: dict[str, set[str]] = {}
    for p in frozen or []:
        tp = str(p.get("id") or "")
        if not tp:
            continue
        pts = assertion_points(str(p.get("expected") or ""))
        pts |= assertion_points(str(p.get("action") or ""))
        cores[tp] = pts
    return cores


def contract_drift_metrics(frozen: list[dict], a_cases: list[dict],
                           b_cases: list[dict]) -> dict:
    """契约锚定漂移：只看两轮对固定契约核心要点集的断言覆盖对称差。

    - drift_core：按 TP 平均 |(core∩A) △ (core∩B)| / |core|，额外断言不计入；
      门禁只看此值（阈值 <0.30）。
    - scope_variability：1 - 各 TP 两轮要点数的平均最小包含率
      min(|A|,|B|)/max(|A|,|B|)，用于定位断言体量摆动。
    - point_scope_ratio：每 TP 要点数 max/min 比值（任一轮为 0 记 None）。
    """
    cores = contract_core(frozen)
    a, b = assertion_sig(a_cases), assertion_sig(b_cases)
    drifts: list[float] = []
    sims: list[float] = []
    ratios: dict[str, float | None] = {}
    details: list[dict] = []
    for tp in sorted(cores):
        core = cores[tp]
        pa, pb = a.get(tp, set()), b.get(tp, set())
        ca, cb = len(pa), len(pb)
        if core:
            covered_a, covered_b = pa & core, pb & core
            drift = len(covered_a ^ covered_b) / len(core)
        else:
            drift = 0.0
        if max(ca, cb) == 0:
            sim, ratio = 1.0, 1.0
        elif min(ca, cb) == 0:
            sim, ratio = 0.0, None
        else:
            sim = min(ca, cb) / max(ca, cb)
            ratio = round(max(ca, cb) / min(ca, cb), 2)
        drifts.append(drift)
        sims.append(sim)
        ratios[tp] = ratio
        details.append({
            "tp": tp, "core": sorted(core), "core_count": len(core),
            "r1_points": sorted(pa), "r2_points": sorted(pb),
            "r1_count": ca, "r2_count": cb, "drift": round(drift, 4),
            "size_ratio": ratio,
            "missing_r1": sorted(core - pa), "missing_r2": sorted(core - pb),
        })
    if not cores:
        return {"drift_core": 0.0, "scope_variability": 0.0,
                "point_scope_ratio": {}, "details": []}
    return {
        "drift_core": round(sum(drifts) / len(drifts), 4),
        "scope_variability": round(1.0 - sum(sims) / len(sims), 4),
        "point_scope_ratio": ratios,
        "details": details,
    }
