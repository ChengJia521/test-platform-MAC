"""数据恢复步骤：写完数据要能还原，不留脏数据（用户口径，2026-11-12 明确要求）。

「对页面的操作，比如新增了 1，验证完之后要恢复，减少 1」——测试环境是所有测试
共用的，留下脏数据会让后续用例、别人的执行、甚至下一轮侦察结果全部失真。所以
凡是**改变了环境数据**的用例，交付稿里必须写清楚怎么还原。

为什么不加编号步骤：步骤↔预期必须一一对应（平台硬约束），凭空加一步就得造一条
预期，那是编造判据。这里只把恢复动作写进**备注**（"数据恢复：" 前缀），执行人
照着做即可；后续 UI 自动化把它当 teardown 指令解析同一段文本。

零业务词：只认语言形态——创建类动词 / 状态变更类动词，以及步骤里的引号录入值。
"""

from __future__ import annotations

import re

__all__ = ["apply", "summary"]

# 创建类：结果会多出一条数据 → 恢复动作是删除
_CREATE = re.compile(r"新增|新建|创建|添加|导入|上传|录入|提交保存")
# 状态变更类：数据还在，状态变了 → 恢复动作是改回去（记录原状态）
_STATE = re.compile(r"启用|停用|禁用|绑定|解绑|置顶|排序|审核通过|审批通过|发布")
# 备注里已有恢复说明就不再追加（重跑幂等）
_DONE = re.compile(r"数据恢复[:：]")
# 步骤里的引号录入值：优先取最后一个（通常是被创建的记录名）
_QUOTED = re.compile(r"[「『]([^」』]{1,40})[」』]")


def _kind(case: dict) -> str:
    steps = str(case.get("测试步骤") or "")
    expect = str(case.get("预期结果") or "")
    title = str(case.get("用例标题") or "")
    hay = steps + expect + title
    # 有「成功/已新增」类结果才算写成功；纯拦截/校验类不产生数据
    if not re.search(r"成功|已新增|已创建|已导入|生成成功|已生效", expect):
        return ""
    if _CREATE.search(steps) or _CREATE.search(title):
        return "create"
    if _STATE.search(steps) or _STATE.search(title):
        return "state"
    return ""


def _key(case: dict) -> str:
    """恢复时的定位值：步骤里最后一个引号录入值（通常是记录名/编号）。"""
    got = [x.strip() for x in _QUOTED.findall(str(case.get("测试步骤") or "")) if x.strip()]
    return got[-1] if got else ""


def apply(cases: list[dict]) -> tuple[list[dict], dict]:
    """给写类用例的备注补「数据恢复：…」，返回 (用例, 统计)。不改步骤与预期。"""
    stat = {"create": 0, "state": 0, "skipped": 0}
    for case in cases or []:
        kind = _kind(case)
        if not kind:
            continue
        note = str(case.get("备注") or "").strip()
        if _DONE.search(note):
            stat["skipped"] += 1
            continue
        key = _key(case)
        if kind == "create":
            act = ("执行后删除本次新增的%s，确认列表中不再出现该记录"
                   % (f"「{key}」" if key else "记录"))
        else:
            act = ("执行后把%s的开关/状态改回执行前的取值，确认恢复原状态"
                   % (f"「{key}」" if key else "该记录"))
        tag = "数据恢复：" + act + "（自建数据自清理，不留脏数据）"
        case["备注"] = (note + "；" + tag).strip("；")
        stat[kind] += 1
    stat["total"] = stat["create"] + stat["state"]
    return cases, stat


def summary(stat: dict) -> str:
    """一行留痕（写进交付审计）。"""
    if not stat or not stat.get("total"):
        return "数据恢复：无需清理的写类用例"
    return ("数据恢复：%d 条写类用例已补还原动作（新增/导入类 %d、状态变更类 %d，"
            "已有说明跳过 %d）"
            % (stat.get("total", 0), stat.get("create", 0), stat.get("state", 0),
               stat.get("skipped", 0)))
