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
_RULE_NUMBER_TOKEN = re.compile(r"^field:(?:r|br|tp|fr|req)[-_]?\d+$")
_HOLLOW_STATE_TOKENS = frozenset({
    "state:成功", "state:正常", "state:失败", "state:异常", "state:通过",
})


def _norm(text: str) -> str:
    return _PUNCT.sub("", str(text or "")).lower()


def _clean_target(text: str) -> str:
    t = _SUFFIX.sub("", str(text or ""))
    return _norm(_MOD.sub("", t))


def clean_contract_points(points) -> set[str]:
    """清洗通用噪声：规则编号型 token 与平台空心状态；真实状态/字段保留。"""
    return {p for p in (points or set())
            if not _RULE_NUMBER_TOKEN.match(str(p))
            and str(p) not in _HOLLOW_STATE_TOKENS}


def is_placeholder_point(point: dict) -> bool:
    """占位点：dim=custom 且三类关联 ID 均为空（不计 points≤25 与门禁分母）。"""
    return (str(point.get("dim") or "") == "custom"
            and not any(point.get(k) for k in
                        ("element_ids", "rule_ids", "scenario_ids")))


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
        pts = clean_contract_points(
            assertion_points(str(c.get("预期结果") or "")))
        for tp in set(_TP_RE.findall(str(c.get("备注") or ""))):
            grouped.setdefault(tp, set()).update(pts)
    return grouped


def contract_core(frozen: list[dict]) -> dict[str, set[str]]:
    """冻结测试点的契约核心要点：只取 expected 文本并清洗通用噪声。"""
    cores: dict[str, set[str]] = {}
    for p in frozen or []:
        tp = str(p.get("id") or "")
        if not tp:
            continue
        cores[tp] = clean_contract_points(
            assertion_points(str(p.get("expected") or "")))
    return cores


def contract_drift_metrics(frozen: list[dict], a_cases: list[dict],
                           b_cases: list[dict]) -> dict:
    """契约核心充分性 + 稳定性：

    - jointly_missing：两轮都漏掉的契约核心点数 / 全部非空核心点数（门禁 ≤0.25）。
    - drift_core：两轮对核心覆盖对称差按 TP 平均（门禁 <0.30）。
    - core_coverage_r1/r2：各轮核心覆盖点数 / 全部核心点数（观察）。
    - scope_variability / point_scope_ratio / wording_variability 为观察项。
    空核 TP 单列 core_empty；占位点单列 placeholder，均不计入门禁分母。
    """
    cores = contract_core(frozen)
    a, b = assertion_sig(a_cases), assertion_sig(b_cases)
    placeholder = sorted(tp for tp, p in (
        (str(x.get("id") or ""), x) for x in (frozen or []))
        if tp and is_placeholder_point(p))
    core_empty = sorted(tp for tp, c in cores.items() if not c)
    gate_tps = [tp for tp in sorted(cores)
                if tp not in placeholder and cores[tp]]
    drifts: list[float] = []
    sims: list[float] = []
    ratios: dict[str, float | None] = {}
    details: list[dict] = []
    total_core = total_r1 = total_r2 = total_joint_missing = 0
    for tp in sorted(cores):
        core = cores[tp]
        pa, pb = a.get(tp, set()), b.get(tp, set())
        ca, cb = len(pa), len(pb)
        missing_r1 = sorted(core - pa)
        missing_r2 = sorted(core - pb)
        common_missing = sorted(set(missing_r1) & set(missing_r2))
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
        if tp in gate_tps:
            drifts.append(drift)
            sims.append(sim)
            total_core += len(core)
            total_r1 += len(core & pa)
            total_r2 += len(core & pb)
            total_joint_missing += len(common_missing)
        ratios[tp] = ratio
        details.append({
            "tp": tp, "core": sorted(core), "core_count": len(core),
            "r1_points": sorted(pa), "r2_points": sorted(pb),
            "r1_count": ca, "r2_count": cb, "drift": round(drift, 4),
            "size_ratio": ratio,
            "missing_r1": missing_r1, "missing_r2": missing_r2,
            "jointly_missing": (round(len(common_missing) / len(core), 4)
                                if core else None),
            "jointly_missing_points": common_missing,
            "is_placeholder": tp in placeholder,
            "core_empty": not bool(core),
        })
    if not gate_tps:
        return {"drift_core": 0.0, "jointly_missing": 0.0,
                "core_coverage_r1": 0.0, "core_coverage_r2": 0.0,
                "core_points": 0, "core_empty": core_empty,
                "placeholder_points": placeholder,
                "scope_variability": 0.0,
                "point_scope_ratio": {}, "details": details}
    return {
        "drift_core": round(sum(drifts) / len(drifts), 4),
        "jointly_missing": round(total_joint_missing / total_core, 4),
        "core_coverage_r1": round(total_r1 / total_core, 4),
        "core_coverage_r2": round(total_r2 / total_core, 4),
        "core_points": total_core,
        "core_empty": core_empty,
        "placeholder_points": placeholder,
        "scope_variability": round(1.0 - sum(sims) / len(sims), 4),
        "point_scope_ratio": ratios,
        "details": details,
    }
