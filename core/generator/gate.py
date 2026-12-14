"""交付门禁：把「能不能交」从模型自觉变成确定性判定。

四个必查项（任务书第 3 条）：
    编号规范   —— 前缀/三位序号/模块内连号/不重复
    P0 主路径  —— 每个模块至少一条【正向】主路径；含关键写路径时该主路径必须是
                  P0（纯读模块主路径 P1 即合规，见 _p0_section）
    8 维覆盖   —— 按优先级要的维度，模块内逐维核对（见 dimensions）
    单步可映射 —— UI 走 step_vocabulary 白名单，API 走 case_spec 结构检查

另外两件「只报告不拦截」的事：
    T-xx/【待确认】汇总 —— 交付时必须一次性列出来，不能让用户自己翻表
    UI 子集            —— 用例 → 脚本之间走精简筛选，不把全量直接喂给生成器

再加一件（2026-11-03，G11）：**预期表述守卫**——把「数据准备写进预期」
「动作复述」这两类必然翻不出断言的句子点出来，附改写建议。
不阻断的理由：表述要人改，卡住生成等于零产出（同 G10 设计方法）。

分级原则：**硬规则**（编号、主路径、主干/异常维度、句式、结构化）阻断；
**覆盖深度**（B/T/A/D/I/S 缺维）以「待补」列出，Agent 按清单补齐即可——
八维全硬拦会让生成永远收敛不了，反而零产出。
"""

from __future__ import annotations

import re

from core.agents.case_agent import spec
from core.generator import dimensions as _dim, gate_deliver
from core.generator.gate_sections import (  # 纯判定段拆出去，这里只做编排
    is_region_name,                                    # noqa: F401  基线/外部共用
    module_alignment,                                  # noqa: F401
    module_section as _module_section,
    zone_section as _zone_section,
    ids_section as _ids_section,
    p0_section as _p0_section,
    priority_section as _priority_section,
    scope_section as _scope_section,
    t_section as _t_section,
    threshold_section as _threshold_section,
    ui_subset_warnings as _ui_subset_warnings,
)
from core.generator.quality_check import RULES as BASE_RULES, check_batch
from core.ui.automatable import split_steps

# UI 前置条件里的环境准备词（B-2）：无法判 PASS/FAIL，应写成状态，导航写到步骤 1。
_FRONT_ENV = ("已打开", "打开页面", "进入页面", "打开浏览器", "浏览器",
              "已安装", "环境准备")

# 阻断码。G3 只收硬缺口（主干 N / 异常 E），其余维度进 warnings。
BLOCK_CODES = ("G1", "G2", "G3", "G4", "G5", "G6")


def _granularity_section(cases: list[dict], kind: str) -> dict:
    """单步可映射：UI 走句式白名单，API 走前置/步骤/预期结构化。"""
    if kind == "api":
        from core.api import case_spec
        res = case_spec.check_batch(cases)
        # 统一挂 G5（粒度闸），具体违反哪条结构放进 rule，页面按 G5 聚合仍能下钻。
        issues = [{"code": "G5", "rule": code, "count": n,
                   "detail": f"{code} {case_spec.RULES[code]}（{n} 条）"}
                  for code, n in sorted(res["by_rule"].items())]
        return {"ok": res["pass"], "mode": "api", "cases": res["clean"],
                "total": res["total"], "issues": issues}

    from core.ui import step_vocabulary as vocab
    rows = vocab.iter_issues(cases)
    unmapped = sum(1 for r in rows if r["code"] == "VOCAB_UNMAPPED")
    multi = sum(1 for r in rows if r["code"] == "VOCAB_MULTI")
    no_obj = sum(1 for r in rows if r["code"] == "VOCAB_NO_OBJECT")
    vague = sum(1 for r in rows if r["code"] == "VOCAB_VAGUE")
    env = sum(1 for r in rows if r["code"] == "VOCAB_ENV")
    # B-2：UI 前置只许业务状态，不许环境准备与页面导航（导航属步骤 1）。
    front_env = []
    for case in cases:
        front = str(case.get("前置条件", "") or "")
        hit = [w for w in _FRONT_ENV if w in front]
        if hit:
            front_env.append({"title": str(case.get("用例标题", ""))[:36],
                              "words": hit[:2]})
    return {
        "ok": not rows, "mode": "ui",
        "cases": len(cases) - len({r["title"] for r in rows}),
        "total": len(cases),
        "counts": {"一句多动作": multi, "缺操作对象": no_obj,
                   "句式不在白名单": unmapped, "不可判定": vague,
                   "环境等待": env},
        "issues": [{"code": "G5", "title": r["title"], "step": r["step"],
                    "detail": r["detail"], "kind": r["code"]}
                   for r in rows[:10]],
        "front_env": front_env,
    }


def _subset_section(cases: list[dict], per_module: int) -> dict:
    """UI 子集摘要：交付时就要说清「哪 30 条进自动化，其余为什么不进」。"""
    from core.ui import ui_subset
    res = ui_subset.select(cases, per_module=per_module)
    return {"ok": True, "summary": ui_subset.describe(res),
            "pick": [r["title"][:40] for r in res["pick"]][:15],
            "optional": [{"title": r["title"][:40], "why": r["reasons"][:1]}
                         for r in res["optional"]][:10],
            "exclude": [{"title": r["title"][:40], "why": r["reasons"][:1]}
                        for r in res["exclude"]][:10],
            # B-4：缺前置动作的用例要显式点名，模型看到清单才知道往哪补步骤。
            "u10": [r["title"][:40] for r in res["optional"] if r["code"] == "U10"][:10],
            "stats": res["stats"]}


def _trace_section(points: list[dict], cases: list[dict],
                   project: str = "") -> dict:
    """REQ→用例双向溯源：未覆盖需求点只报警告（G9），不阻断生成。"""
    from core.generator import traceability

    res = traceability.check(points, cases, project=project)
    res["issues"] = [
        {"code": "G9",
         "detail": f"【需求点未覆盖】{p['id']}：{p['text'][:60]}"}
        for p in res["uncovered"][:10]
    ]
    return res


def _method_section(cases: list[dict], requirement: str) -> dict | None:
    """设计方法覆盖（决策表 / 状态转换）：有需求原文才算，判不出就沉默。

    只出「待补」不阻断：从自然语言判「某个条件项测到没有」有误报空间，
    拿它拦交付会把正常批次拖进无穷返修（口径同八维的 A/D/S/I）。
    """
    if not str(requirement or "").strip():
        return None
    from core.generator import method_check

    res = method_check.analyze(requirement, cases)
    res["lines"] = method_check.gate_lines(res)
    return res


def _expect_section(cases: list[dict]) -> dict:
    """预期表述守卫（G11）：把「写了但翻不成断言」的句子在交付前点出来。

    只提示不阻断——理由同 G10：表述要人改，卡住生成等于零产出。但它必须出现在
    交付清单里，否则这类句子会以「TODO」的身份混进通过率统计，让可判定率看着
    比实际差（2026-11-03 真机：60 句无字面量里有 16 句属于写错对象）。
    """
    from core.generator import expect_guard

    res = expect_guard.scan(cases)
    # warnings 的 detail 是单行展示，多行会糊成一段：取首行 + 前两条示例。
    detail = ""
    if res["hit"]:
        detail = res["lines"][0]
        if len(res["lines"]) > 1:
            detail += "；" + "；".join(x.strip(" ·") for x in res["lines"][1:3])
    return {**res, "detail": detail}


def run_gate(cases: list[dict], kind: str = "", strict: bool = False,
             per_module: int = 8, points: list[dict] | None = None,
             project: str = "", requirement: str = "") -> dict:
    """跑一次交付门禁。kind 留空按批次内容自动识别（ui/api）。

    points 非空时追加「需求点覆盖」核对：有需求点无用例报 G9（warning）。
    project 传给溯源：边界特征词要合并该项目自己的 trace_boundary.json
    （哪个业务对象不可断言是项目事实，不能内置在代码里）。
    requirement 非空时追加「设计方法覆盖」核对（G10）：需求写了多条件规则/
    状态流转，用例里却只做了单条件或只测合法路径 → 待补，不阻断。
    """
    from core.api.case_spec import looks_like_api

    cases = [c for c in (cases or []) if isinstance(c, dict)]
    if not cases:
        return {"pass": False, "kind": kind or "ui",
                "blocked": [{"code": "G0", "detail": "没有可校验的用例"}],
                "warnings": [], "by_rule": {"G0": 1}, "sections": {}}
    kind = (kind or ("api" if looks_like_api(cases) else "ui")).strip().lower()

    module_cases = spec.group_by_module(cases)
    base = check_batch(cases)
    strict_spec = spec.spec_check(cases)
    section_ids = _ids_section(cases, kind)
    section_p0 = _p0_section(module_cases)
    section_dim = _dim.matrix(module_cases, strict=strict)
    section_prio = _priority_section(cases)
    section_gran = _granularity_section(cases, kind)
    section_t = _t_section(cases)
    section_trace = _trace_section(points, cases, project) if points else None
    section_method = _method_section(cases, requirement)
    section_expect = _expect_section(cases)
    section_mod = _module_section(cases, project)
    section_zone = _zone_section(cases)
    # G12 串台 / G13 阈值边界：都要需求原文才判（没有原文就无从定位归属与阈值）。
    _has_req = bool(str(requirement or "").strip())
    section_scope = (_scope_section(cases, requirement, project)
                     if _has_req else None)
    section_thr = _threshold_section(cases, requirement) if _has_req else None
    # G14 交付审计：8 维 16 分制。日常生成只提醒，strict（对外交付）才阻断。
    section_deliver = gate_deliver.section(cases, requirement, project, strict)

    blocked: list[dict] = []
    warnings: list[dict] = []
    blocked += section_ids["issues"]
    blocked += section_p0["issues"]
    warnings += section_p0["warnings"]
    blocked += section_prio["issues"]
    blocked += [i for i in section_gran["issues"] if i.get("code") == "G5"]
    # 基础规则/标准规范沿用原有软性问题清单，但仍是「不通过」——与旧行为一致。
    for item in base["flagged"][:10]:
        blocked.append({"code": "G6", "title": item["title"],
                        "detail": "；".join(BASE_RULES.get(k, k) for k in item["issues"])})
    for item in strict_spec["flagged"][:10]:
        blocked.append({"code": "G6", "title": item["title"],
                        "detail": "；".join(spec.SPEC_RULES[k] for k in item["issues"])})
    for row in section_dim["hard_missing"]:
        blocked.append({"code": "G3",
                        "detail": f"模块「{row['module']}」缺必需维度 "
                                  f"{_dim.dim_labels(row['dims'])}"})
    for row in section_dim["weak_missing"]:
        # 只提醒不阻断：A/D/S/I 缺的是 PRD 口径，平台不臆造，改为在待澄清清单里问。
        warnings.append({"code": "G3w",
                         "detail": f"模块「{row['module']}」待补维度 "
                                   f"{_dim.dim_labels(row['dims'])}"
                                   f"（PRD 未给口径的已进待澄清清单追问）"})
    if section_t["missing_note"]:
        warnings.append({"code": "G7", "detail": section_t["detail"]})
    if section_trace:
        warnings += section_trace["issues"]
    if section_method:
        for line in section_method["lines"]:
            warnings.append({"code": "G10", "detail": line})
    if section_expect["hit"]:
        # G11 分层：E7（整句无可观测落点，如「页面正常展示，可进行查询」）是
        # 全批最坏的一类——读起来像断言，开发把功能改坏也照样「通过」。这类
        # 必须硬阻断，否则门禁形同虚设。E4/E5/E6（句式问题，要人改）仍只提醒，
        # 全阻断会像八维那样把生成功能关掉（口径见 gate_deliver 注释）。
        by_code = section_expect.get("by_code", {})
        # E10/E11（值位空缺、占位页面名）在 strict（对外交付）时同样硬阻断：
        # 2026-12-10 的 20 条人工裁决里，不可交付的一半是这两类，交付稿留着就是
        # 半成品；日常生成期只提醒，免得卡死产出（口径同 E4-E6）。
        hard = {"E7", "E9"} | ({"E10", "E11"} if strict else set())
        labels = {"E7": "整句无可观测落点", "E9": "把判定推给实测",
                  "E10": "值位空缺", "E11": "占位页面名"}
        hard_hits = [(c, by_code.get(c, 0)) for c in ("E7", "E9", "E10", "E11")
                     if c in hard and by_code.get(c, 0)]
        if hard_hits:
            parts = [f"{labels[c]}（{c}）{n} 句" for c, n in hard_hits]
            blocked.append({"code": "G11",
                            "detail": "；".join(parts) + "："
                                      f"改坏也判不出 PASS/FAIL，必须重写"})
        if section_expect["hit"] - sum(n for _, n in hard_hits):
            warnings.append({"code": "G11", "detail": section_expect["detail"]})
    blocked += section_mod["blocked"]
    blocked += section_zone["blocked"]
    warnings += section_mod["warnings"]
    if section_scope:
        # 串台是事实性错误（点了本页没有的按钮），阻断；无法证伪的降级为提醒。
        blocked += section_scope["issues"]
        warnings += section_scope["warnings"]
    if section_thr:
        blocked += section_thr["issues"]
        warnings += section_thr["warnings"]
    if strict:
        blocked += section_deliver["issues"]
    warnings += section_deliver["warnings"]
    if kind == "ui":
        subset = _subset_section(cases, per_module)
        warnings += _ui_subset_warnings(subset, section_gran)  # G8/G8w/G5w，判定在 gate_sections
    else:
        subset = {}

    by_rule: dict[str, int] = {}
    for item in blocked:
        by_rule[item["code"]] = by_rule.get(item["code"], 0) + 1
    sections = {
        "编号": section_ids,
        "P0主路径": section_p0,
        "8维覆盖": section_dim,
        "优先级口径": section_prio,
        "粒度": section_gran,
        "待澄清": section_t,
        "预期表述": section_expect,
    }
    if section_trace:
        sections["需求点覆盖"] = section_trace
    if section_scope:
        sections["串台"] = section_scope
    if section_thr:
        sections["阈值边界"] = section_thr
    sections["交付审计"] = section_deliver
    if section_method:
        sections["设计方法"] = section_method
    if kind == "ui":
        sections["UI子集"] = subset
    return {
        "pass": not blocked,
        "kind": kind,
        "strict": bool(strict),
        "blocked": blocked[:20],
        "warnings": warnings[:10],
        "by_rule": by_rule,
        "sections": sections,
    }


def gate_lines(result: dict, limit: int = 8) -> list[str]:
    """把门禁结果压成几行可读文本（工具返回与页面提示共用）。"""
    lines = []
    for item in result.get("blocked", [])[:limit]:
        head = f"{item['code']} {item.get('title', '')}".strip()
        lines.append(f"阻断｜{head}：{item.get('detail', '')}")
    for item in result.get("warnings", [])[:limit]:
        lines.append(f"待补｜{item['code']}：{item.get('detail', '')}")
    return lines


def steps_of(case: dict) -> list[str]:
    """对外暴露统一切分口径，避免调用方各写一份正则（历史上就吃过亏）。"""
    return split_steps(case.get("测试步骤", []))
