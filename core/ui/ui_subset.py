"""UI 精简子集：哪些功能用例值得进 UI 自动化（用例 → 脚本之间的过滤器）。

全量喂脚本有三个代价：
1. 用例越多跑得越久，回归反馈从 4 分钟变 40 分钟；
2. 同一场景的参数化变体（同一句话只差一个数字）在 UI 层没有增量价值；
3. 人工/环境依赖用例混进来自动失败，把真实缺陷淹掉。

所以分三档而不是一刀切「能/不能自动化」：
    core     默认勾选，进本次 UI 自动化
    optional 列出来但不勾（人工想跑可以勾），通常是重复覆盖/超预算/P2 读
    exclude  不进 UI 层，附原因（转接口用例或人工执行）

**U5 判重的教训（2026-11-01 归因）**：旧版按「维度集合 ⊆ 已覆盖」判重，把
「机型代码为空」和「机型名称为空」、「重新上传」和「下载结果」这种**不同字段、
不同页面的场景**全判成重复——真实产物里 U5 占可选档的 64/78 和 50/71，
UI 子集比例被压到 12~14%，而模块预算（U6）根本没机会生效。判重必须只认
**正向证据**：同模块 + 标题归一化相同（同一场景的参数变体）；场景独立性
宁可高估——多几条脚本只慢一点，漏掉场景是实打实的覆盖缺口。
"""

from __future__ import annotations

import re

from core.generator.dimensions import infer_dims
from core.ui.automatable import is_automatable, manual_reason, split_steps
from core.ui.step_vocabulary import clean_step, mapped_ratio, step_action, translatable_ratio

CORE, OPTIONAL, EXCLUDE = "core", "optional", "exclude"

RULES = {
    "U1": "步骤不含 UI 动作，应转接口用例或人工执行",
    "U2": "含人工观察/核对步骤，脚本无法判定",
    "U3": "依赖环境状态（会话过期/定时/推送/第三方故障），不可稳定复现",
    "U4": "单步可映射率过低，生成出来大段 TODO",
    "U5": "与已保留用例是同一场景的参数化变体（标题归一化相同），重复投入",
    "U6": "超出每模块预算，降级为可选",
    "U7": "P2 读操作，接口层验证成本更低",
    "U8": "模块主路径（正向），保底保留",
    "U9": "独立场景（新维度或新场景骨架），保留",
    "U10": "首步即查看/整条无动作链，缺前置动作，补前置步骤后可进自动化",
}

# 环境依赖：这些场景在 UI 层无法稳定复现，靠脚本只会稳定失败。
_ENV_DEP = ("等待登录会话过期", "会话过期", "定时任务", "定时推送", "到点", "时间窗口",
            "短信", "邮件通知", "审批", "灰度", "第三方推送", "断网", "网络断开",
            "重启服务", "并发多端", "同一时刻", "跨天", "真实第三方")

_PRIO_ORDER = {"P0": 0, "P1": 1, "P2": 2}
_DEFAULT_RATIO = 0.6
_DEFAULT_PER_MODULE = 8
# 预算随模块规模走：小模块按下限，大模块按候选数的 40% 放开。
_BUDGET_SCALE = 0.4


def _module_of(case: dict) -> str:
    return str(case.get("模块") or case.get("页面菜单") or "未分类").strip()


def _priority(case: dict) -> str:
    p = str(case.get("优先级", "") or "").strip().upper()
    return p if p in _PRIO_ORDER else "P1"          # 缺失按 P1，保守地给机会


def _is_positive(case: dict) -> bool:
    return str(case.get("用例标题", "")).startswith("【正向】")


def _norm_title(title: str) -> str:
    """标题归一化：去空白、数字遮成 N——识别「同一场景的参数化变体」。

    「上传100行模板全部解析成功」与「上传200行模板全部解析成功」归一化后
    相同 = 真·参数变体；「机型代码为空」与「机型名称为空」不同 = 独立场景。
    """
    return re.sub(r"\d+", "N", re.sub(r"\s+", "", str(title or "")))


def _budget(module_size: int, per_module: int) -> int:
    """模块预算 = max(下限, 候选数 × 40%)。大模块不能被固定下限卡死。"""
    import math
    return max(per_module, math.ceil(module_size * _BUDGET_SCALE))


def _missing_prologue(case: dict) -> str:
    """「缺前置动作」识别（B-4 生成期提示，非阻断）。

    阶段0 真机教训：34 条用例补「开始校验」步骤——首步直接「查看统计/列表」，
    上传/校验/进入页面的链路没走，脚本断言必失败。判定：第 1 步就是查看类
    （assert_only），而它自己不做任何页面动作。
    """
    steps = split_steps(case.get("测试步骤", []))
    if not steps or step_action(steps[0]) != "assert_only":
        return ""
    rest = [step_action(s) for s in steps[1:]]
    if any(a and a != "assert_only" for a in rest):
        return (f"首步即为查看类（{clean_step(steps[0])[:24]}），缺前置动作："
                "先补「进入页面/上传/开始校验」等前置步骤，再进自动化")
    return "整条用例只有查看类步骤、无动作链，缺前置动作（先补进入/操作步骤）"


def triage(case: dict, min_ratio: float = _DEFAULT_RATIO) -> dict:
    """单条用例的初判（不含模块内去重/预算）：返回档位 + 原因码。"""
    ok, why = is_automatable(case)
    if not ok:
        return {"tier": EXCLUDE, "code": "U1", "reason": why}
    manual = manual_reason(case)
    if manual:
        return {"tier": EXCLUDE, "code": "U2", "reason": manual}
    text = " ".join(str(case.get(k, "") or "") for k in ("用例标题", "前置条件", "测试步骤"))
    hit = [w for w in _ENV_DEP if w in text]
    if hit:
        return {"tier": EXCLUDE, "code": "U3",
                "reason": f"依赖环境状态「{hit[0]}」，UI 层无法稳定复现"}
    miss = _missing_prologue(case)
    if miss:
        return {"tier": OPTIONAL, "code": "U10", "reason": miss}
    # 用**宽松**口径判门槛：一句两动作属于写法待优化，翻译器还能出语句；
    # 严格口径（mapped_ratio）留给门禁报告，避免存量用例被一刀切成不可自动化。
    ratio = translatable_ratio(case)
    if ratio < min_ratio:
        return {"tier": OPTIONAL, "code": "U4",
                "reason": f"单步可翻译率 {ratio:.0%} < {min_ratio:.0%}，"
                          "生成出来大段 TODO（先按白名单句式重写步骤）"}
    return {"tier": CORE, "code": "", "reason": "", "ratio": ratio}


def select(cases: list[dict], per_module: int = _DEFAULT_PER_MODULE,
           min_ratio: float = _DEFAULT_RATIO) -> dict:
    """把一批用例分成 core / optional / exclude 三档。

    返回 {pick, optional, exclude, stats, modules}，三个列表里都是
    {idx, title, module, priority, reasons:[...], code}。
    idx 是**传入列表的下标**，页面直接拿它勾选框。
    """
    rows: list[dict] = []
    for idx, case in enumerate(cases):
        got = triage(case, min_ratio)
        rows.append({
            "idx": idx,
            "title": str(case.get("用例标题", "")),
            "module": _module_of(case),
            "priority": _priority(case),
            "tier": got["tier"],
            "reasons": [f"{got['code']}：{got['reason']}"] if got["code"] else [],
            "code": got["code"],
            "ratio": got.get("ratio", 0.0),
            # 严格口径留档：页面/报告里能看出「能跑」与「写得规范」是两回事。
            "strict_ratio": mapped_ratio(case),
            "dims": infer_dims(case),
        })

    # 模块内再判一次：保底主路径 → 维度去重 → 预算。
    by_module: dict[str, list[dict]] = {}
    for row in rows:
        if row["tier"] == CORE:
            by_module.setdefault(row["module"], []).append(row)

    for module, group in by_module.items():
        # 排序：正向优先 → P0 优先 → 可映射率高优先（稳定用例先占预算）。
        group.sort(key=lambda r: (not _is_positive({"用例标题": r["title"]}),
                                 _PRIO_ORDER.get(r["priority"], 1),
                                 -r["ratio"]))
        covered_dims: set[str] = set()
        seen_scenes: set[str] = set()
        budget = _budget(len(group), per_module)
        used = 0
        for row in group:
            if used == 0:
                row["code"] = "U8"
                row["reasons"].append("U8：模块主路径，保底保留")
            elif _norm_title(row["title"]) in seen_scenes:
                row["tier"] = OPTIONAL
                row["code"] = "U5"
                row["reasons"].append(
                    "U5：与已保留用例是同一场景的参数化变体，重复投入")
                continue
            elif row["priority"] == "P2":
                row["tier"] = OPTIONAL
                row["code"] = "U7"
                row["reasons"].append("U7：P2 读操作，接口层验证成本更低")
                continue
            elif used >= budget:
                row["tier"] = OPTIONAL
                row["code"] = "U6"
                row["reasons"].append(f"U6：超出每模块预算 {budget} 条")
                continue
            else:
                row["code"] = "U9"
                if set(row["dims"]) and not set(row["dims"]) <= covered_dims:
                    row["reasons"].append("U9：新维度，保留")
                else:
                    row["reasons"].append("U9：独立场景（同维度、不同场景），保留")
            covered_dims |= set(row["dims"])
            seen_scenes.add(_norm_title(row["title"]))
            used += 1

    def pack(tier: str) -> list[dict]:
        return [r for r in rows if r["tier"] == tier]

    pick, optional, exclude = pack(CORE), pack(OPTIONAL), pack(EXCLUDE)
    modules: dict[str, dict] = {}
    for row in rows:
        slot = modules.setdefault(row["module"],
                                  {"total": 0, CORE: 0, OPTIONAL: 0, EXCLUDE: 0})
        slot["total"] += 1
        slot[row["tier"]] += 1
    return {
        "pick": pick, "optional": optional, "exclude": exclude,
        "modules": modules,
        "stats": {"total": len(rows), "pick": len(pick),
                  "optional": len(optional), "exclude": len(exclude),
                  "ratio": round(len(pick) / len(rows), 3) if rows else 0.0},
    }


def describe(result: dict) -> str:
    """一行摘要，页面与日志共用同一套措辞。"""
    s = result.get("stats") or {}
    return (f"共 {s.get('total', 0)} 条：进自动化 {s.get('pick', 0)} 条、"
            f"可选 {s.get('optional', 0)} 条、不推荐 {s.get('exclude', 0)} 条")


def pick_cases(cases: list[dict], **kw) -> list[dict]:
    """直接拿到 core 档的用例对象（脚本生成侧只需要这一层）。"""
    got = select(cases, **kw)
    return [cases[r["idx"]] for r in got["pick"]]
