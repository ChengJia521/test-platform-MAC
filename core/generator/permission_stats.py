# -*- coding: utf-8 -*-
"""权限场景覆盖统计（从 special_matrix 拆出，守 400 行单文件上限）。

为什么只认「预期结果里的拒绝断言」：前置条件写「受限账号」只是准备了账号，
没有断言任何拒绝行为，把它算成权限覆盖就是假绿（2026-12-15 复现）。
"""

from __future__ import annotations

import re

# 权限覆盖的证据：预期结果里有明确的拒绝断言，才算「测过拒绝」。
# 前置条件只写「受限账号」说明准备了账号，没断言任何拒绝行为，不算覆盖
# （2026-12-15 复现：正向用例仅前置写受限账号就被计为权限覆盖）。
_PERM_DENY_EXPECT = re.compile(
    r"无权|越权|拒绝|拦截|禁止|权限不足|无此权限|不允许|403|"
    r"不显示|隐藏|置灰|不可用|不可操作")
_PERM_STEP_CTX = re.compile(
    r"无「[^」]{1,20}」权限|无该操作权限|无权限账号|受限账号|越权|无权限")
_PERM_TITLE = re.compile(r"权限|越权|无权")
_OP_CLICK = re.compile(r"点击【([^】]{1,20})】")
_OP_DENY = re.compile(r"无「([^」]{1,20})」权限")


def permission_basis(case: dict) -> str:
    """这条用例凭什么算权限覆盖；不算返回空串（统计可解释，不只给数字）。"""
    title = str(case.get("用例标题") or "")
    steps = str(case.get("测试步骤") or "")
    hit = _PERM_DENY_EXPECT.search(str(case.get("预期结果") or ""))
    if not hit:
        return ""
    if not (_PERM_TITLE.search(title) or _PERM_STEP_CTX.search(steps)):
        return ""
    return f"预期拒绝断言「{hit.group(0)}」+ 标题/步骤权限语境"


def permission_ops(cases: list[dict]) -> dict[str, set[str]]:
    """操作项 → 已覆盖的维度（反=拒绝断言 / 正=正常可用）。

    正反两面都有，该操作的权限维度才算完整；只补了拒绝场景时，正向可用仍缺。
    """
    out: dict[str, set[str]] = {}
    for c in cases or []:
        text = " ".join(str(c.get(k) or "") for k in
                        "用例标题 测试步骤 预期结果".split())
        ops = set(_OP_DENY.findall(text)) or set(_OP_CLICK.findall(text))
        side = "反" if permission_basis(c) else "正"
        for op in ops:
            out.setdefault(op, set()).add(side)
    return out


def scenario_counts(cases: list[dict]) -> dict[str, int]:
    out = {"权限": 0, "依赖": 0, "幂等": 0}
    for c in cases or []:
        title = str(c.get("用例标题") or "")
        text = " ".join(str(c.get(k) or "") for k in
                        "用例标题 前置条件 测试步骤 预期结果".split())
        if permission_basis(c):
            out["权限"] += 1
        if "依赖" in title or re.search(r"依赖|前置条件未|前置流程未|前序未|未满足", text):
            out["依赖"] += 1
        if (any(k in title for k in "幂等|重复提交|重复点击".split("|"))
                or re.search(r"幂等|重复提交|重复点击|连续两次", text)):
            out["幂等"] += 1
    return out


def scenario_row(cases: list[dict], requirement: str) -> tuple[str, str]:
    from core.generator.special_matrix import requirement_scenarios

    need = [k for k, v in requirement_scenarios(requirement).items() if v]
    if not need:
        return ("权限/依赖/幂等场景覆盖", "未触发（PRD 未声明权限/依赖/幂等要求）")
    got = scenario_counts(cases)
    miss = [k for k in need if not got.get(k)]
    text = ("PRD 要求 " + "、".join(need) + "；已生成 "
            + "、".join(f"{k}{got.get(k, 0)}条" for k in need))
    if miss:
        text += "；缺口：" + "、".join(f"{k}场景 0 条" for k in miss)
    else:
        # 权限维度按操作项看正反两面：只有拒绝场景时正向可用仍是缺口。
        half = ([op for op, sides in permission_ops(cases).items() if len(sides) < 2]
                if "权限" in need else [])
        text += ("；权限维度未完整：" + "、".join(half[:3]) + "（缺正向或反向）"
                 if half else "；无缺口")
    return ("权限/依赖/幂等场景覆盖", text)
