# -*- coding: utf-8 -*-
"""冻结测试点 → 模型逐点渲染用例（不静默降级、不靠模型自觉漏点）。

每个批次把冻结测试点契约与需求原文交给既有模型链（core.generator.case_generator.generate，
模型链不改），要求纯 JSON 数组；逐条做句式白名单校验（角色级前置/编号步骤/可观测预期/
无回声短语），缺失或无效的测试点单独返回并逐点点名，不伪造用例补齐。
落库统一走 case_agent write_cases 漏斗（归一/自检/归档）。
"""

from __future__ import annotations

import json
import re

_SYSTEM = """你是测试用例渲染器：只依据给定的冻结测试点与需求原文，把每个测试点渲染成可执行用例。
硬规则：
1. 每条用例「备注」必须写它覆盖的测试点编号（如 TP-01；多条用空格分隔），编号只能来自本批测试点。
2. 每个测试点至少 1 条用例；复杂测试点可拆多条，但不得遗漏任何测试点。
3. 「前置条件」首行必须写「账号与角色：…」，明确角色/权限/账号状态。
4. 「测试步骤」用「1、」「2、」逐条编号，每步一个具体操作；禁止写「验证关键词/确认包含/核对关键词」这类自指句。
5. 「预期结果」同样用「1、」「2、」编号，且条数与步骤一一对应；每条写可观察结果（状态/数量/字段/弹窗/文案/格式/跳转）；
   禁止「正常展示/操作成功/符合预期」等空心句，禁止只复述测试点里的规则编号或关键词（如「必须包含X」）。
6. 「用例标题」格式【正向/边界/异常】+ 触发条件或结果，去掉【…】前缀后不超过 40 字。
7. 只使用需求原文或测试点中出现的字段、值、角色、状态；需求未给出的具体值不得编造，写【待确认】。
8. 「模块」字段等于测试点维度；「优先级」取 P0/P1/P2。
9. 只输出纯 JSON 数组，每个元素含中文键：用例标题、前置条件、测试步骤、预期结果、优先级、备注、模块。"""

_TP_RE = re.compile(r"TP-\d+")
_STEP_RE = re.compile(r"(?:^|\n)\s*(?:\d+[、.．)]|[（(]\d+[)）])\s*\S")
_ECHO_RE = re.compile(r"(验证关键词|确认包含|核对关键词|必须包含.{0,20}(关键词|字样)|写明可观察|关键词)")
_ROLE_RE = re.compile(r"(账号|角色|权限|以.{0,10}身份)")
_CASE_FIELDS = "用例标题 前置条件 测试步骤 预期结果 优先级 备注 模块".split()
_TEXT_FIELDS = "用例标题 前置条件 测试步骤 预期结果 备注".split()
_WRITE_FIELDS = "ok count file 自查 未展开测试点 丢弃".split()
_SPLIT_STEP = re.compile(r"^\s*(?:\d+[、.．)]|[（(]\d+[)）])\s*", re.M)


def _count_items(text: str) -> int:
    return len([x for x in str(text or "").splitlines() if _SPLIT_STEP.sub("", x.strip())])


def validate_case(case: dict) -> list[str]:
    """渲染结果句式校验：角色级前置 + 编号步骤 + 可观测预期 + 无回声。"""
    from core.generator import rule_ledger
    errs: list[str] = []
    pre = str(case.get("前置条件") or "")
    if not _ROLE_RE.search(pre):
        errs.append("前置条件未写角色级账号/权限")
    steps = str(case.get("测试步骤") or "")
    exp = str(case.get("预期结果") or "")
    if not _STEP_RE.search(steps):
        errs.append("测试步骤未编号")
    if _ECHO_RE.search(steps + "\n" + exp):
        errs.append("步骤/预期出现自指或关键词回声句")
    ok, why = rule_ledger.observable_expected(exp, None)
    if not ok:
        errs.append(why)
    if steps and exp and _count_items(steps) != _count_items(exp):
        errs.append("步骤与预期条数不对齐")
    title = re.sub(r"^【[^】]*】", "", str(case.get("用例标题") or "")).strip()
    if not title:
        errs.append("缺少用例标题")
    elif len(title) > 40:
        errs.append("标题超 40 字")
    return errs


def contract_points(point: dict) -> list[str]:
    """契约要点清单：按标点拆出该点预期/动作中必须逐条断言的要点。"""
    raw = "，".join([str(point.get("expected") or ""), str(point.get("action") or "")])
    out: list[str] = []
    for part in re.split(r"[；;。.\n，,]+", raw):
        t = part.strip()
        if len(t) >= 2 and t not in out:
            out.append(t)
    return out


def _prompt(points: list[dict], requirement_text: str) -> tuple[str, str]:
    lines = []
    for p in points:
        clauses = contract_points(p)
        lines.append(
            f"- {p.get('id')} [{p.get('dim','')}] 角色：{p.get('role','')}；"
            f"前置：{p.get('precondition','')}；动作：{p.get('action','')}；"
            f"预期要点：{p.get('expected','')}；出处：{p.get('source','')}")
        if clauses:
            lines.append(
                "  契约预期要点清单（必须逐条断言，不得自行增删断言范围）："
                + "；".join(f"{i + 1}) {c}" for i, c in enumerate(clauses)))
    user = ("需求原文（只读，不得编造原文没有的值）：\n"
            + str(requirement_text or "")[:16000]
            + "\n\n本批冻结测试点（逐点至少 1 条用例，备注写对应 TP 编号）：\n"
            + "\n".join(lines)
            + "\n\n硬约束：每个测试点的契约预期要点清单必须逐条写进「预期结果」，"
              "不得自行增删断言范围；定向补渲染同样必须逐条覆盖该清单。"
            + "\n\n输出纯 JSON 数组。")
    return _SYSTEM, user


def _coerce(obj, fallback_dim: str = "") -> dict:
    if not isinstance(obj, dict):
        return {}
    c = {k: obj.get(k) for k in _CASE_FIELDS}
    if not c.get("模块"):
        c["模块"] = fallback_dim or "review"
    if not c.get("优先级"):
        c["优先级"] = "P1"
    for k in _TEXT_FIELDS:
        c[k] = str(c.get(k) or "")
    return c


def render_points(points: list[dict], requirement_text: str = "",
                  batch_size: int = 4, max_attempts: int = 2,
                  generate_func=None, repair_attempts: int = 1) -> dict:
    """逐点渲染：批渲染 + 缺失/无效点单点重试，最终点名缺口。"""
    from core.generator import case_generator
    from core.generator.review_build import is_placeholder_point
    call = generate_func or (lambda prompt: case_generator.generate(prompt))
    pts = [p for p in (points or []) if not is_placeholder_point(p)]
    pending = list(pts)
    by_id = {str(p.get("id")): p for p in pending}
    accepted: list[dict] = []
    covered: set[str] = set()
    invalid: list[dict] = []
    invalid_repaired = 0
    errors: list[str] = []
    calls = 0
    model = ""
    batches = [pending[i:i + batch_size] for i in range(0, len(pending), batch_size)]
    for attempt in range(max_attempts):
        if not pending:
            break
        queue = batches if attempt == 0 else [[p] for p in pending]
        for batch in queue:
            calls += 1
            res = call(_prompt(batch, requirement_text))
            if not isinstance(res, dict) or not res.get("ok"):
                errors.append(str((res or {}).get("errors") or (res or {}).get("error") or "调用失败")[:160])
                continue
            model = str(res.get("model") or model)
            raws = res.get("cases") or []
            if isinstance(raws, dict):
                raws = raws.get("cases") or [raws]
            batch_invalid: list[tuple[dict, list[str], list[str]]] = []
            for raw in raws:
                c = _coerce(raw, str(batch[0].get("dim") if batch else ""))
                if not c.get("用例标题"):
                    continue
                tps = [t for t in _TP_RE.findall(c.get("备注", "")) if t in by_id]
                if not tps:
                    invalid.append({"case": c.get("用例标题"), "why": ["备注未指向本批测试点"]})
                    continue
                errs = validate_case(c)
                if errs:
                    batch_invalid.append((c, tps, errs))
                    continue
                accepted.append(c)
                covered.update(tps)
            # 校验失败但点已被同批兄弟用例覆盖：把错误原因回喂模型做单例重试，
            # 仍失败才丢弃并点名。未覆盖的点仍走下一轮 missing 单点重试。
            for c, tps, errs in batch_invalid:
                repaired = False
                for tp in [t for t in tps if t in covered]:
                    p = by_id[tp]
                    for _ in range(max(0, int(repair_attempts))):
                        calls += 1
                        r2 = call(_repair_prompt(p, requirement_text, c, errs))
                        if not isinstance(r2, dict) or not r2.get("ok"):
                            errors.append(str((r2 or {}).get("errors") or (r2 or {}).get("error") or "修复调用失败")[:160])
                            continue
                        model = str(r2.get("model") or model)
                        raws2 = r2.get("cases") or []
                        if isinstance(raws2, dict):
                            raws2 = raws2.get("cases") or [raws2]
                        for raw2 in raws2:
                            c2 = _coerce(raw2, str(p.get("dim") or ""))
                            if not c2.get("用例标题"):
                                continue
                            tps2 = [t for t in _TP_RE.findall(c2.get("备注", "")) if t in by_id]
                            if tp not in tps2:
                                continue
                            if validate_case(c2):
                                continue
                            accepted.append(c2)
                            covered.update(tps2)
                            invalid_repaired += 1
                            repaired = True
                            break
                        if repaired:
                            break
                    if repaired:
                        break
                if not repaired:
                    invalid.append({"case": c.get("用例标题"), "points": tps, "why": errs})
        pending = [p for p in pts if str(p.get("id")) not in covered]
    missing = [str(p.get("id")) for p in pts if str(p.get("id")) not in covered]
    return {"cases": accepted, "missing_points": missing, "invalid": invalid,
            "invalid_repaired": invalid_repaired,
            "calls": calls, "model": model, "errors": errors[-10:]}


def _repair_prompt(point: dict, requirement_text: str, case: dict,
                   errs: list[str]) -> tuple[str, str]:
    """单例修复 prompt：回喂失败用例与 validate_case 错误原因。"""
    system, _ = _prompt([point], requirement_text)
    clauses = contract_points(point)
    user = ("只重写这一个测试点的 1 条用例，严格修复下列校验错误：\n"
            + "；".join(str(x) for x in errs)
            + "\n必须逐条断言契约预期要点清单，不得增删断言范围："
            + ("；".join(clauses) if clauses else str(point.get("expected") or ""))
            + "\n上一次用例：\n"
            + json.dumps(case, ensure_ascii=False)
            + "\n参考测试点：\n"
            + json.dumps(point, ensure_ascii=False)
            + "\n\n需求原文片段（不得编造原文没有的值）：\n"
            + str(requirement_text or "")[:8000]
            + "\n\n只输出纯 JSON 数组。")
    return system, user


def render_and_write(project: str, points: list[dict], requirement_text: str = "",
                     doc: str = "", scope_keys: list[str] | None = None,
                     batch_size: int = 4, max_attempts: int = 2,
                     generate_func=None, repair_attempts: int = 1) -> dict:
    """渲染后统一走 write_cases 漏斗，返回落库信息与落库后缺口。"""
    rendered = render_points(points, requirement_text, batch_size, max_attempts,
                             generate_func, repair_attempts=repair_attempts)
    cases = rendered["cases"]
    out = dict(rendered)
    out.update({"ok": False, "count": 0, "file": "", "kept": []})
    if not cases:
        return out
    from core.agents.case_agent import tools as agent_tools
    from core.generator.review_build import is_placeholder_point
    effective = [p for p in (points or []) if not is_placeholder_point(p)]
    agent_tools.set_context(project=project, kind="ui", doc=doc, requirement=requirement_text,
                            fact_source=requirement_text, scope_keys=list(scope_keys or []))
    try:
        raw = agent_tools.write_cases.invoke({
            "cases_json": json.dumps(cases, ensure_ascii=False),
            "mode": "generate", "project": project, "kind": "ui"})
        info = json.loads(raw)
    except Exception as e:  # noqa: BLE001 落库异常保留已渲染结果，由调用方点名
        out["errors"].append(f"write_cases 异常：{type(e).__name__}: {e}")
        return out
    out["ok"] = bool(info.get("ok"))
    out["count"] = int(info.get("count") or 0)
    out["file"] = str(info.get("file") or "")
    out["write_info"] = {k: info.get(k) for k in _WRITE_FIELDS}
    kept = agent_tools.current_cases() or []
    out["kept"] = kept
    kept_tps = set()
    for c in kept:
        kept_tps.update(t for t in _TP_RE.findall(str(c.get("备注") or "")) if t in {str(p.get("id")) for p in effective})
    out["missing_points"] = [str(p.get("id")) for p in effective if str(p.get("id")) not in kept_tps]
    return out
