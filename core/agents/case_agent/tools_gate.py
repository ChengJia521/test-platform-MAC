"""case_agent 的质量门工具（从 tools.py 拆出来，逻辑一行没改）。

单独成文件的理由：tools.py 拆掉上下文/写盘后还剩 328 行，仍超单文件 300 行约定；
质量门本身就是自洽的一块（只读用例、纯校验、不落盘），跟前三类读工具没有耦合。

不改行为的三条：
- 装饰器、入参、docstring 原样保留——docstring 就是模型看到的工具说明，改一个字
  都可能影响它的调用方式。
- `_dump` / `current_cases` 仍取自 tools_io（同一份 _PENDING），不另起状态。
- tools.py 里 `from .tools_gate import quality_gate` 再暴露，`graph.TOOLS` 不变。
"""

from __future__ import annotations

import json

from langchain_core.tools import tool

from core.agents.case_agent import spec
from core.agents.case_agent.tools_io import _dump, current_cases, get_context
from core.generator.quality_check import RULES, VAGUE_WORDS, check_batch


# 内联自查里「必须当场改」的规则：结构类（编号/主干/维度/基础规则）错一条就白写。
# G4（优先级口径）/G5（步骤句式）是**写法口径**类，实测每次返修都要整批重写
# （单轮 30~160s），而且模型改一轮常常又踩另一条 —— 归到「口径提示」，不阻断收尾。
# 它们仍然照拦：正式 `quality_gate`、报告页、ci_gate 用的都是完整 gate.run_gate。
_HARD_RULES = ("G1", "G2", "G3", "G6")


def _points(req: str = "") -> list[dict] | None:
    """需求点账本：从需求原文确定性抽「功能点」，供 G9 核对覆盖。

    为什么放在这里：账本抽取（traceability.extract_points）早就实现了，但只在
    评测脚本里传过 points，**生产链路一次都没跑过** —— 于是「这条需求凭什么叫
    测过了」在交付物里始终答不上来（2026-11-04 评估的第一个结论）。
    抽取是纯正则，不花模型调用，放进门禁即可。
    """
    # 这里**故意用切给模型的片段**，不要统一改成 fact_text() 全集：门禁的
    # 需求点分母必须跟着本次变更段走。2026-11-13 实测同一份双文档输入，
    # 片段 extract_points=17、全集=600（多出来的是基线章节/角色名/边界推导项），
    # 拿 600 个点压 197 条用例会把门禁直接判废。事实核对另走
    # tools_meta.fact_text()，两边职责不同，别合并。
    body = str(req or get_context().get("requirement") or "")
    if not body.strip():
        return None
    from core.generator import traceability

    try:
        return traceability.extract_points(body, tag_chapters=True) or None
    except Exception:                     # noqa: BLE001 抽取失败不拦交付
        return None


def _rule_of(line: str) -> str:
    """从门禁行「阻断｜G5 …」里取规则号。"""
    import re
    m = re.search(r"G\d+", str(line or ""))
    return m.group(0) if m else ""


def quick_check(cases: list[dict], kind: str = "") -> dict:
    """落库后内联自查：只回「过没过 + 前几条阻断 + 怎么改」，供 write_cases 一次性带走。

    为什么内联：模型原本要走「write_cases → quality_gate → 再 write_cases」三轮，
    其中 quality_gate 那轮纯属取回一个确定性结论。把它并进 write_cases 的返回值，
    同样的信息一轮就能拿到，典型轮次从 6~8 降到 3~4。
    门禁自身异常不许影响落库结果，所以这里吞掉异常只回 error。

    返修口径（2026-10-31 实测定）：只列前 3 条结构类阻断，并明确「只改这几条、
    用 update 只提交改动的条目」。否则模型会把 15 条整批重写，一轮 160s+，
    空转到轮次上限还零产出（真实端到端实测 8 轮 329s 收 0 条）。

    需求正文取自本次生成上下文（set_context 登记的 requirement）：有它才能核对
    「决策表/状态转换」这类设计方法是否真做了（G10 归口径提示，不阻断）。
    """
    try:
        from core.generator import gate as _gate
        req = str(get_context().get("requirement") or "")
        gated = _gate.run_gate(cases, kind, requirement=req,
                               points=_points(req))
        lines = _gate.gate_lines(gated, 999)
        hard = [l for l in lines if _rule_of(l) in _HARD_RULES]
        soft = [l for l in lines if _rule_of(l) not in _HARD_RULES]
        if not hard:
            hint = "结构类检查通过：直接收尾，不必单独调 quality_gate"
        else:
            hint = ("按下面这几条改，**只提交改动的那几条**（mode=\"update\"），"
                    "其余用例原样保留；改一次仍不通过就收尾并把未修项写进总结")
        review = advisory(cases)
        if review["条数"]:
            hint += ("；另有「其他核对」里的问题（后台实现语言/字段串章节/操作无出处），"
                     "能改就改，改不了写进总结，不要为它整批重写")
        return {"pass": not hard,
                "阻断": hard[:3],
                "剩余阻断数": max(0, len(hard) - 3),
                # 口径类：告诉模型「知道就行」，不要为了它反复重写
                "口径提示": soft[:2],
                "口径提示条数": len(soft),
                "其他核对": review["明细"] or None,
                "其他核对条数": review["条数"],
                "by_rule": gated.get("by_rule") or {},
                "提示": hint}
    except Exception as e:  # noqa: BLE001
        return {"pass": None, "error": f"{type(e).__name__}: {e}"}


def advisory(cases: list[dict]) -> dict:
    """非阻断的核对：后台实现语言 / 字段串章节 / 操作无出处（2026-12-09）。

    三项都不阻断（阻断会让模型整批重写、把已对的改写坏），但必须让它**当场看见**
    ——这三类错靠事后人工翻稿成本最高，靠模型自己再读一遍最便宜。本轮生成上下文里
    有章节号 + 需求原文时才跑章节归属；没有就跳过（宁可漏报）。
    """
    from core.generator import backend_lang
    lines: list[str] = []
    n = 0
    try:
        be = backend_lang.audit(cases)
        n += len(be)
        lines += backend_lang.feedback(be)
    except Exception:                     # noqa: BLE001  附加核对失败不拦交付
        pass
    try:
        ctx = get_context()
        project = str(ctx.get("project") or "")
        req = str(ctx.get("fact_source") or ctx.get("requirement") or "")
        chs = _chapter_nums(req, project)
        if chs and req:
            from core import kb_store
            from core.generator import case_chapter_guard as guard
            if isinstance(chs, dict):
                chapters = kb_store.load_kb("prd_baseline_chapters", project) or {}
                res = guard.check_cases(cases, chapters, str(chs["own"]),
                                        background=chs["bg"], background_text=req)
                n += len(res)
                lines += guard.feedback(res)
    except Exception as e:                    # noqa: BLE001  章节归属核对失败只少一项提示
        lines.append(f"章节归属核对未执行（{type(e).__name__}: {e}）")
    return {"条数": n, "明细": lines[:10]}


def _chapter_nums(req: str, project: str = "") -> dict:
    """从本次拼给模型的需求原文里取「本批章节 + 背景章节」。

    本批 = 改动段里**最后一个**【k 标题】段（compose 把重点放在改动段最后），
    背景 = 其余全部段。模型可一次拿多章，多章时取第一个当本批（保守，宁可漏报）。
    """
    import re as _re

    from core.generator import chapter_scope

    req = str(req or "")
    segs = list(dict.fromkeys(_re.findall(r"【(\d+(?:\.\d+)*)\s", req)))
    if not segs:
        return {}
    own = segs[0]
    if chapter_scope.CHANGE_LABEL in req:
        after = list(dict.fromkeys(_re.findall(
            r"【(\d+(?:\.\d+)*)\s", req.split(chapter_scope.CHANGE_LABEL, 1)[1])))
        if not after:
            return {}
        own = after[-1]
    bg = chapter_scope.find_references([own], chapter_scope.load_chapters(project)) \
        if project else []
    return {"own": own, "bg": [k for k in bg if k != own]}


# ---------------------------------------------------------------- 工具 5
@tool
def quality_gate(cases_json: str = "", kind: str = "", strict: bool = False) -> str:
    """跑确定性质量门：基础规则（必填列/步骤编号/预期可判定性/T-xx 重复）
    + testcase-standard 规范（9 列、标题前缀、P0/P1/P2、步骤「1、」编号、
    预期与步骤对应、运行时两列留空、模块或页面菜单存在）
    + 交付门禁（编号规范、P0 主路径、8 维覆盖、单步可映射、待澄清汇总）。

    cases_json 留空则校验最近一次 write_cases 落库的用例。
    kind 留空按批次内容自动识别 ui/api。
    strict=True 时 8 维里任何缺失维度都算阻断（默认只阻断主干 N 与异常 E，
    其余以「待补」列出——八维全硬拦会让生成永远收敛不了）。
    pass=false 时应按「阻断」清单改完重新 write_cases，再重跑本工具。
    """
    try:
        raw = cases_json.strip() if cases_json else ""
        cases = json.loads(raw) if raw else current_cases()
        if isinstance(cases, dict):
            cases = [cases]
        if not cases:
            return _dump({"ok": False, "error": "没有可校验的用例，请先调用 write_cases"})
        base = check_batch(cases)
        result = spec.spec_check(cases)

        flagged = [{"idx": f["idx"], "title": f["title"],
                    "issues": {k: RULES.get(k, k) for k in f["issues"]}}
                   for f in base["flagged"][:10]]
        for item in flagged:
            expected = str(cases[item["idx"]].get("预期结果", ""))
            item["模糊词"] = [w for w in VAGUE_WORDS if w in expected]
        spec_flagged = [{"idx": f["idx"], "title": f["title"],
                         "issues": {k: spec.SPEC_RULES[k] for k in f["issues"]}}
                        for f in result["flagged"][:10]]

        # 交付门禁：编号 / P0 主路径 / 8 维 / 粒度 / 待澄清 / UI 子集。
        # 单独 try：门禁自身异常不能把「基础规则」的结论也吞掉。
        try:
            from core.generator import gate as _gate
            _req = str(get_context().get("requirement") or "")
            gated = _gate.run_gate(cases, kind, strict=strict,
                                   requirement=_req, points=_points(_req))
            gate_ok, gate_view = gated["pass"], {
                "阻断": gated["blocked"],
                "待补": gated["warnings"],
                "行": _gate.gate_lines(gated),
                "8维覆盖": [{"module": m["module"],
                             "required": m["required"],
                             "missing": m["missing"]}
                            for m in gated["sections"]["8维覆盖"]["modules"]],
                "粒度": gated["sections"]["粒度"],
                "待澄清": gated["sections"]["待澄清"],
                # G11：预期写成了数据准备/动作复述的句子，附逐条改写建议。
                # 只提示不阻断，但必须让模型看见——它不改，脚本阶段一定翻不出断言。
                "预期表述": gated["sections"].get("预期表述") or {},
                "UI子集": gated["sections"].get("UI子集") or {},
            }
        except Exception as e:  # noqa: BLE001
            gate_ok, gate_view = False, {"error": f"{type(e).__name__}: {e}"}

        return _dump({
            "ok": True,
            "pass": bool(base["pass"] and result["pass"] and gate_ok),
            "total": len(cases),
            "clean": result["clean"],
            "by_rule": {**base["by_rule"], **result["by_rule"]},
            "门禁": {"基础规则": base["pass"], "标准规范": result["pass"],
                     "8维粒度": gate_ok},
            "flagged": flagged,
            "规范问题": spec_flagged,
            "交付门禁": gate_view,
            "其他核对": advisory(cases),
        })
    except Exception as e:  # noqa: BLE001
        return f"[quality_gate 失败] {type(e).__name__}: {e}"
