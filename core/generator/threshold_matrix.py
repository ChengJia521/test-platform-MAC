# -*- coding: utf-8 -*-
"""需求写明的数值阈值 → 边界用例（「每个阈值都要测端点与越界」，2026-11-04）。

V3.2 的三条纪律里，「每个阈值测三个点」是最能量化的一条。平台此前只做到
长度上下限（`field_spec` 的字符数约束），叙述型阈值（「单次≤ 7天」
「最长为 72 小时」「最长回溯 6 个月内」「至多 20 个同时展示」）抽不出来，
于是既没用例、也没法核对 —— 基准台 trio 只能算到 3/9。

本层与 `scripts/bench_metrics` 共用 `core.generator.thresholds` 这一个抽取器：
生成与度量必须是同一套判据，否则「覆盖率涨了」只是度量换了算法。

## 三条口径

1. **只补缺的**：先用与度量相同的判据（数字+单位同现）看现有用例覆盖了哪些
   取值，只补没覆盖的那个点。已经有人写了 7 天/72 小时，就不再补一遍。
2. **动作要有据**：时间类阈值用本段推导出的动作（读/写都成立）；计数类阈值
   （行/条/个/项/次）必须该段存在写路径，否则超限行为无从触发 —— 产待澄清，
   不编一个点不动的按钮。
3. **预期按需求判定**：越界就写「不能按该取值发起」，备注补「若实际是自动截断
   而非拒绝，本条应报缺陷」。以需求为准的断言，实现偏离时正是缺陷。
"""

from __future__ import annotations

import re

from core.generator import thresholds as _th
from core.generator.act_kind import accepted, is_read, no_effect
from core.generator.case_skeleton import case as _case, pending as _pending
from core.generator.action_plan import has_write_path
from core.generator.threshold_span import is_backward, is_span, over_kind

__all__ = ["build", "summary"]

# 计数类阈值（行数/条数/个数）：超限表现为「超出部分不被处理」，不是「拒绝」。
_CNT_UNITS = ("行", "条", "个", "项", "次")
_FILE_ACTS = ("导入", "上传")
_SEL_ACTS = ("勾选", "选择", "选中", "批量")
# 以这些词结尾的作用域说的是**位置/呈现**而不是输入项（「查询结果返回」
# 「定位呈现」），不能写成「把它设置为 N」。遇到就退回中性表述或转待澄清。
_UNFIT_TAIL = ("返回", "展示", "显示", "结果", "列表", "页面", "反馈", "详情",
               "统计", "控制", "说明", "提示", "面板", "区域")


def _fit(scope: str) -> str:
    """能当输入项用的作用域名；不能就返回空。"""
    s = str(scope or "").strip()
    return "" if (not s or s.endswith(_UNFIT_TAIL)) else s


def _blob(cases) -> str:
    return "\n".join(str(c.get(k) or "") for c in (cases or [])
                     for k in ("用例标题", "测试步骤", "预期结果"))


def _missing(it: dict, hit: set[int]) -> list[tuple[int, bool]]:
    """还缺哪些点：[(取值, 是否越界)]，最多两个（端点一个、越界一个）。"""
    need, edge = _th.required_points(it)
    got = set(hit)
    out: list[tuple[int, bool]] = []
    for v in need:
        if v not in got:
            out.append((v, False))
    if not (set(edge) & got) and edge:
        # 区间两侧越界都要有（「恰好下限/上限」+「低于下限」+「超过上限」四点是
        # 区间阈值的完整边界）；单向阈值一个越界点即完整。
        out.extend([(v, True) for v in edge] if it["kind"] == "range"
                   else [(edge[0], True)])
    # 区间要三个点（下限/上限/越界），单向阈值两个点（端点/越界）就够。
    return out[:4] if it["kind"] == "range" else out[:2]


def _act_for(it: dict, body: str, plan: dict) -> str:
    """这条阈值该由哪个动作触发；判不出来返回空（调用方转待澄清）。"""
    unit = str(it.get("unit") or "")
    act = str((plan or {}).get("action") or "")
    if unit not in _CNT_UNITS:
        return act or "查询"
    # 计数类上限（行数/条数/个数）只能由写路径触发，且动作必须与阈值**同一行**
    # ——按整段找动作会把「本段别处出现的导入」硬套到「同时展示上限」上
    # （2026-11-04 实测：展示数量上限被配上【导入】，预期写成「导入成功」）。
    clause = str(it.get("clause") or it.get("line") or body)
    if not has_write_path(clause):
        return ""
    for w in _FILE_ACTS + _SEL_ACTS:
        if w in clause:
            return w
    return act if act and not is_read(act) else ""


def _edge_of(it: dict, v: int) -> tuple[str, int]:
    """越界值对应的是哪一侧、那一侧的上/下限是多少。"""
    if it["kind"] == "range":
        return ("上限", it["hi"]) if v >= it["hi"] else ("下限", it["lo"])
    side = "上限" if it["kind"] == "upper" else "下限"
    return side, int(it["value"])


def _span_one(it: dict, v: int, edge: bool, act: str, res: str,
              module: str, menu: str, body: str = "") -> dict | None:
    """区间型阈值的边界用例。返回 None 表示需求没写超限表现、只能转待澄清。"""
    scope = _fit(it.get("scope"))
    val = _th.label(it, v)
    side, limit = _edge_of(it, v)
    lim = _th.label(it, limit)
    src = f"需求原文「{it['source'][:36]}」"
    word = ("超过" if v > limit else "低于") if edge else "取"
    obj = f"「{scope}」" if scope else "该时间范围"
    hay = "".join(str(it.get(k) or "") for k in ("clause", "raw"))
    if is_backward(it):
        # 回溯型：终点钉在当前时刻，往前推 val
        steps = [f"将{obj}的结束时间设为当前时刻，开始时间设为结束时间 − {val}。",
                 f"点击【{act}】。"]
    else:
        steps = [f"将{obj}的开始时间设为当前时刻，结束时间设为开始时间 + {val}。",
                 f"点击【{act}】。"]
    if not edge:
        return _case(
            f"【边界】{scope or it['raw']}-取{side}（跨度 {val}）可正常查询", module, menu,
            steps,
            [f"跨度恰为 {val}（需求{side} {lim}），查询被放行。", accepted(act, res)],
            "P1", note=f"{src}；取值等于{side} {lim}，属合法取值", act=act, res=res)
    kind = over_kind(it, body)
    if kind == "unknown":
        return None
    if kind == "handle":
        # 需求说「超出由后端分段请求并拼接」——这类必须验**覆盖是否完整**，
        # 断言「被拦截」既与需求相反，也放过了分段拼接丢数据的真实风险。
        return _case(
            f"【边界】{scope or it['raw']}-{word}{side}（跨度 {val}）由后端分段拼接",
            module, menu, steps,
            [f"跨度 {val} {word}需求写明的{side} {lim}，查询仍被放行。",
             f"返回数据覆盖整个 {val} 区间（首条定位时间不晚于开始时间，"
             f"末条定位时间不早于结束时间）。"],
            "P1", note=f"{src}；需求写明超限由后端分段请求拼接，故不判拦截，"
                       f"判覆盖完整性；若出现拒绝即为缺陷", act=act, res=res)
    tail = "，不发起查询请求" if kind == "reject" else ""
    note = f"{src}；按{side} {lim} 判定"
    if kind == "hard":
        note += "；需求只写了约束未写超限表现，本条按「不能发起」判，以实测为准"
    return _case(
        f"【边界】{scope or it['raw']}-{word}{side}（跨度 {val}）时不可查询", module, menu,
        steps,
        [f"跨度 {val} {word}需求写明的{side} {lim}，{obj}出现校验反馈{tail}。",
         no_effect(act, res)],
        "P1", note=note, act=act, res=res)


def _one(it: dict, v: int, edge: bool, act: str, res: str,
         module: str, menu: str, body: str = "") -> dict:
    """一条阈值边界用例。"""
    scope = _fit(it.get("scope"))
    unit = str(it.get("unit") or "")
    val = _th.label(it, v)
    side, limit = _edge_of(it, v)
    lim = _th.label(it, limit)
    src = f"需求原文「{it['source'][:36]}」"
    word = ("超过" if v > limit else "低于") if edge else "取"
    if unit in _CNT_UNITS:      # 计数类：超限表现为「超出部分不被处理」
        obj = "数据"
        steps = [f"准备 {val}{obj}，点击【{act}】。"]
        tail = "无超限提示" if not edge else f"仅前 {lim} 被处理，并出现超限提示"
        expects = [f"{val}{obj}全部被处理，{tail}。" if not edge
                   else f"{val} {word}需求写明的{side} {lim}，" + tail + "。"]
        title = f"【边界】{scope or it['raw']}-{word}{side}（{val}）"
        note = (f"{src}；按{side} {lim} 判定。若实际是整体拒绝而非截断，"
                "本条应报缺陷；提示文案以实测为准")
    else:                       # 时间/数值类：作为条件取值
        if is_span(it):
            # 约束的是「起止时间之差」，不是可填的数 → 走区间写法
            return _span_one(it, v, edge, act, res, module, menu, body)
        obj = f"「{scope}」" if scope else "该条件"
        steps = [f"将{obj}设置为 {val}。", f"点击【{act}】。"]
        if edge:
            title = f"【边界】{scope or it['raw']}-{word}{side}（{val}）时被拦截"
            expects = [f"{val} {word}需求写明的{side} {lim}，该取值被拒绝。",
                       no_effect(act, res)]
            note = (f"{src}；按{side} {lim} 判定。若实现是自动截断到 {lim} "
                    "而非拒绝，本条应报缺陷；提示文案以实测为准")
        else:
            title = f"【边界】{scope or it['raw']}-取{side}（{val}）时可正常使用"
            expects = [f"{obj}的取值回显为 {val}，未被截断或改写。", accepted(act, res)]
            note = f"{src}；取值等于{side} {lim}，属合法取值；文案以实测为准"
    return _case(title, module, menu, steps, expects, "P1", note=note,
                 act=act, res=res)


def build(body: str, module: str = "", menu: str = "",
          plan: dict | None = None, existing: list[dict] | None = None,
          done: set | None = None) -> tuple[list[dict], dict]:
    """按本段阈值补边界用例；返回 (新增用例, 统计)。

    existing 传「已有用例」（模型稿 + 前面补全层产出的），用于只补缺的；
    done 传调用方的「已处理阈值」集合 —— 同一个阈值常在多个章节重复出现
    （本次实测某范围约束在两章各写一遍），不共享就会生成两份边界用例。
    """
    items = _th.extract(body)
    blob = _blob(existing)
    act_default = str((plan or {}).get("action") or "")
    res = str((plan or {}).get("result") or "结果")
    out: list[dict] = []
    stat = {"thresholds": len(items), "full": 0, "added": 0, "pending": 0,
            "missing": []}
    for it in items:
        key = (it["kind"], it["unit"], it.get("value"), it.get("lo"), it.get("hi"))
        if done is not None:
            if key in done:
                continue
            done.add(key)
        miss = _missing(it, _th.count_hit(it, blob))
        if not miss:
            stat["full"] += 1
            continue
        act = _act_for(it, body, plan or {})
        # 计数类阈值必须能指认「往哪儿放 N 行/条数据」：作用域取不出来，
        # 说明这条阈值描述的是呈现结果而不是可录入项，硬造会写出点不动的步骤。
        if act and str(it.get("unit") or "") in _CNT_UNITS \
                and not _fit(it.get("scope")):
            act = ""
        if not act:
            c = _pending(
                it["scope"] or it["raw"],
                f"需求写明「{it['source'][:40]}」，但本段找不到触发该阈值的"
                "写操作，超限后的表现（拒绝/截断/提示）无从判定，请补充操作路径与提示口径",
                module, menu, f"阈值超限口径未定义：{it['raw']}")
            out.append(c)
            stat["pending"] += 1
            continue
        made: list[dict] | None = []
        for v, edge in miss:
            c = _one(it, v, edge, act, res, module, menu, body)
            if c is None:            # 需求连超限表现都没写 → 转待澄清，不编
                made = None
                break
            made.append(c)
        if made is None:
            out.append(_pending(
                it["scope"] or it["raw"],
                f"需求写明「{it['source'][:40]}」，但没写超限后的表现"
                "（拒绝 / 截断 / 分段拼接 / 放行取整），越界用例无法判定，请确认口径",
                module, menu, f"阈值超限口径未定义：{it['raw']}"))
            stat["pending"] += 1
            continue
        out.extend(made)
        stat["added"] += len(made)
        stat["missing"].append(it["source"][:40])
    if not act_default and out:
        stat["no_act"] = True
    return out, stat


def summary(stat: dict) -> str:
    """一行日志（进任务日志，评审可复核）。"""
    if not stat or not stat.get("thresholds"):
        return "阈值边界：本段未识别到数值阈值"
    return (f"阈值边界：识别 {stat['thresholds']} 个阈值，"
            f"已覆盖 {stat['full']} 个，补用例 {stat['added']} 条"
            + (f"，转待澄清 {stat['pending']} 条" if stat.get("pending") else ""))
