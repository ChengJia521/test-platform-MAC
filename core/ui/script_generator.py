"""Generate runnable Playwright pytest scripts from reviewed UI test cases.

Cases that mention UI actions (click/enter/select/verify text) are turned into
pytest functions; cases that are pure back-end assertions are skipped with a
reason, so the generated suite stays honest about what it covers.

单步翻译（上传/下载/断言/选择/设置/点击/导航…）在 core/ui/step_patterns.py，
本文件只保留：脚本模板、步骤切分、可自动化判定与 generate() 组装。

上传数据文件（2026-10-26）：不再写死映射，generate() 按项目 data/ 的真实 xlsx
给「主流程上传用例」加 @pytest.mark.parametrize，每个文件一个参数组；
其余上传用例绑定同场景的单个文件，匹配不到就留 DATA_PATH + TODO。
"""

from __future__ import annotations

import re

from core.ui import data_files as _df
from core.pending_mark import has_mark as _has_mark
from core.ui import nav_prelude as _navp
from core.ui import nav_steps as _nav
from core.ui import script_steps as _steps
from core.ui import selectors as _sel
from core.ui import step_guard as _guard
from core.ui.assert_stats import assert_stats as _assert_stats
from core.ui.assertion_types import ASSERT_TYPE_HELPERS
from core.ui.assertion_helpers_nav import NAV_HELPERS
# 「能不能自动化」的判定与步骤切分在 core/ui/automatable.py（is_automatable /
# split_steps 仍从这里导出，老调用方 import 路径不变）。
from core.ui.automatable import (  # noqa: F401
    is_automatable, manual_reason, split_steps as _split_steps,
)
from core.ui.gen_inject import _resolve_block, _selector_block  # noqa: F401
from core.ui.headed_fixtures import ARTIFACT_BLOCK, HEADED_BLOCK, SHARED_BLOCK
from core.ui.locator_blocks import LOCATOR_HELPERS
from core.ui.locator_label import LABEL_HELPERS
from core.ui.login_template import LOGIN_HELPERS
from core.ui.script_templates import FUNC, HEADER, _doc, to_func_name  # noqa: F401
from core.ui import skip_rules as _skip_rules
from core.ui.step_patterns import _translate_single  # noqa: F401  （selftest 仍在这里取）
from core.ui.syntax_guard import cmt, enforce_body, one_line, validate_script

def _translate_steps(steps: list, module: str = "") -> list[str]:
    """整条用例的平铺语句（老的调用方/自测仍用它，内部按步骤翻译后压平）。"""
    units = _steps.translate_units(steps, module)
    out: list[str] = []
    for u in units:
        out += list(u.get("lines") or [])
    if not out:
        out.append("    pass  # TODO: 无可用步骤，请人工补充")
    return out

def _build_items(cases: list[dict], project: str = "") -> tuple[list[dict], list[dict]]:
    """逐用例翻译：返回 (可生成的用例项, 跳过的用例)。

    翻译期间由 `generate()` 挂着该项目的 selector 映射表（contextvar），
    因此点击会走真实 role、字段会消掉「请确认定位器」的 TODO。
    """
    items, skipped = [], []
    for case_no, case in enumerate(cases, 1):
        ok, reason = is_automatable(case)
        title = str(case.get("用例标题", "")) or f"case{case_no}"
        # 纯数据校验 / 人工观察的用例不占可执行数，单列「人工执行」清单。
        manual = manual_reason(case)
        if manual:
            skipped.append({"title": title, "reason": manual, "manual": True})
            continue
        if not ok:
            manual = any(k in reason for k in ("数据校验", "后端", "人工核对", "人工观察"))
            skipped.append({"title": title, "reason": reason, "manual": manual})
            continue
        # 与 is_automatable 共用切分函数：整段「1、…；2、…」也要拆开，否则只译出第一个动作。
        steps = _split_steps(case.get("测试步骤", []))
        module = one_line(str(case.get("页面菜单", "") or case.get("模块", "")))
        _sel.begin_case(case_no, title)
        # 按步骤翻译成 units（每步=等待+动作+断言）；重复的 page.goto 统一剔掉。
        units = _steps.translate_units(steps, module)
        for u in units:
            u["lines"] = [ln for ln in u.get("lines") or []
                          if ln.strip() != "page.goto(BASE_URL)"]
        # 前置导航（core/ui/nav_prelude.py）：首步就在「详情页/结果列表页」上操作、
        # 用例又没写怎么到这里时，把「切页签 + 填车牌 + 点查询」补在最前面。
        # 不补的话 #87/#88 从首页直接点【导出数据】，断在第 1 步（2026-10-29）。
        pre = _navp.lines(case, (units[0].get("raw") or "") if units else "",
                          project)
        if pre and units:
            units[0]["lines"] = list(pre) + list(units[0]["lines"])
        a_stat = _steps.attach_asserts(units, case.get("预期结果", ""), module=module,
                                       remark=case.get("备注", ""))
        body = "\n".join(ln for u in units for ln in u.get("lines") or [])
        if not body.strip():
            body = "    pass  # TODO: 无可用步骤，请人工补充"
        # 生成后自检（nav_steps.missing_tab_click）：操作了某页签专属字段却没先切
        # tab，或切换排在字段操作之后 → 当场标「未实现」。只标不改：真插点击会掩盖漏译。
        gap = _nav.missing_tab_click("；".join(str(x) for x in steps), body)
        if gap:
            body = cmt(f"未实现：{gap}") + "\n" + body
        records = _sel.case_records(case_no)
        # low-conf 只是「多 role 兜底」的点击，执行页可配跳过；todo / cross-page
        # 没有任何兜底，必须整条标记未实现（生成时跳过，不计入可执行数）。
        blockers = [r for r in records if r.get("handling") in ("todo", "cross-page")]
        reasons = ([gap] if gap else []) + [
            f'「{r["element"]}」（步骤 {r["step_no"]}）：{r.get("reason") or "需人工补"}'
            for r in blockers]
        # 预期【待确认】→ 零硬断言，跑绿不代表跑对（2026-10-28 test_59）；变体标记也要认。
        if not _steps.has_real_assert(units) and _has_mark(case.get("预期结果", "")):
            reasons.append("预期标注【待确认】，真值未定，需人工确认后再生成断言")
        # 纯呈现层用例跑绿没有语义（2026-11-02 门禁审计 zero-assert）→ 未实现。
        cwhy = _steps.canvas_only_reason(units, records)
        if cwhy:
            reasons.append(cwhy)
        items.append({
            "case_no": case_no,
            "title": title,
            "module": module,
            "exp": str(case.get("预期结果", "")),
            "body": body,
            "units": units,            # 步骤模块化：step_NN 定义 + 断言
            "assert_stats": a_stat,
            "has_assert": _steps.has_real_assert(units),
            "gap": gap,
            "unimplemented": bool(reasons),
            "reasons": reasons,
            "low_conf": any(r.get("handling") == "low-conf" for r in records),
            "miss_items": records,
            # 是否要上传，以「翻译结果里有没有上传占位符」为准：另写一套关键词
            # 判断必然和翻译器错位（如「上传10辆车的实时位置模板」超 8 字不中正则）。
            "upload": _df.UPLOAD_TOKEN in body,
        })
    return items, skipped


def generate(cases: list[dict], base_url: str = "http://127.0.0.1:8081",
             project: str = "", headed: bool = False,
             report: dict | None = None) -> tuple[str, list[dict]]:
    """Return (script_text, skipped_cases) for the reviewed case list.

    project 用于定位 `data/projects/<项目名>/data/` 下的真实上传数据，
    以及 `data/kb/selectors/<项目>/` 下的环境侦察映射表（没有表就按旧逻辑猜）；
    为空（或该目录没有 xlsx）时降级为旧写死映射，不报错。
    headed=True 时脚本里写 HEADLESS=False（真开 Chromium 窗口），默认 headless。
    report 传入一个 dict 时，会填上映射表命中统计（命中/未命中/命中率），
    供页面显示「使用映射表 N 条」「未命中：…」——不传则行为与旧版一致。
    """
    # 映射表与 LLM 断言缓存都只在本次生成期间挂载：并发的两次生成（不同项目）
    # 互不影响，生成结束即卸载，不留全局状态。
    from core.ui import assertion_cache as _acache
    from core.ui import vocab as _vocab
    _vocab.apply(project)                  # 词表叠加（无配置=内置默认，零变化）
    with _sel.use(project) as tracker, _acache.use(project):
        items, skipped = _build_items(cases, project)
    stats = tracker.summary()
    unimplemented = [{"title": it["title"], "case_no": it["case_no"],
                      "reason": "；".join(it["reasons"]),
                      "reasons": it["reasons"]}
                     for it in items if it.get("unimplemented")]
    if report is not None:
        report.update(stats)
        report["unimplemented"] = unimplemented
        report["executable"] = len(items) - len(unimplemented)
        report["manual"] = [s for s in skipped if s.get("manual")]
        report["skipped"] = [s for s in skipped if not s.get("manual")]
        _sel.save_misses(project, report)

    plan = _df.plan([it["module"] for it in items], project)
    param = _param_targets(items, plan)

    funcs, has_upload, need_ph = [], False, False
    for idx, it in enumerate(items, 1):
        module, info = it["module"], plan.get(it["module"]) or {}
        files = list(info.get("files") or [])
        # 深拷贝一份 units：上传占位符替换只影响本条用例。
        units = [dict(u, lines=list(u.get("lines") or []),
                      asserts=list(u.get("asserts") or []))
                 for u in (it.get("units") or [])]
        deco = extra = expr = note = ""
        skip_reason = ""          # 缺数据文件：skip 而不是让 FileNotFoundError 冒充失败
        param_case = param.get(module) == idx - 1
        if it["upload"]:
            if param_case:
                pf = [f for f in files if _df.scenario(f, (info.get("rows") or {}).get(f, 0)) not in ("empty", "overflow")]  # empty 在【开始查询】前短路；overflow 需 101 块互不重复的真实车牌（环境仅 8 块，实测「共校验101、通过8、未通过0」，截断提示复现不了）→ 都不作正向全流程载体
                # 【正向】用例的载体只放正向数据：异常族文件（全部校验不过/结果全异常）
                # 走不到结果列表，整条会在中途必挂，等于用坏数据冒充功能缺陷
                # （2026-10-29 收官 test_10/#58：「各数据异常」参数组断在第 5 步）。
                if "正向" in it["title"]:
                    pf = [f for f in pf if _df.scenario(
                        f, (info.get("rows") or {}).get(f, 0)) in ("normal", "unknown")]
                deco = ('@pytest.mark.parametrize("batch_file", ['
                        + ", ".join(_df._quote(f) for f in pf) + "])\n")
                extra, expr = ", batch_file: str", _df.PARAM_EXPR
            elif info.get("source") == "project" and files:
                # step=用例步骤原文：上传发生在「批量查询-历史轨迹」页签时，
                # 模块内只有实时模板要跨模块借历史模板（2026-10-29 test_57 实测：
                # 实时双列表传给历史页签 → 校验链断裂，「查询结果反馈」永不出现）。
                hit = _df.pick(files, it["title"], info.get("rows"), module,
                               step=it.get("body") or "",
                               extra=_df.scan_files(project))
                expr = _df.upload_expr(hit) if hit else "DATA_PATH"
                if not hit:
                    note = ("  # TODO: 模块内无该场景的数据文件，请补 "
                            f"data/{module or '模块'}-<场景>.xlsx 后替换 DATA_PATH")
                    need_ph = True
                    skip_reason = (f"缺场景数据文件：模块「{module}」下没有与该用例场景匹配的 "
                                   f"xlsx（补 data/{module}-<场景>.xlsx 后即可执行）")
            elif files:  # 旧映射降级：项目 data/ 里没有可用的 xlsx
                expr = _df.upload_expr(files[0])
                note = "  # TODO: 项目 data/ 暂无数据文件，暂用旧映射，请放入真实 xlsx"
            else:
                expr = "DATA_PATH"
                note = (f"  # TODO: 模块「{module or '未知模块'}」的上传数据文件未映射，"
                        "请准备数据文件并替换 DATA_PATH")
                need_ph = True
                skip_reason = (f"上传数据文件未映射：模块「{module or '未知模块'}」"
                               "没有可用的 xlsx，请先放入 data/ 再执行")
            for u in units:
                u["lines"] = _apply_upload("\n".join(u["lines"]), expr,
                                           note).splitlines()
            has_upload = True
        # 未实现：pytest 直接 skip（不计入可执行数，也不混进失败率）；
        # 低置信：执行页勾「低置信跳过」时由 LOWCONF_SKIP 控制，默认仍会跑。
        if it.get("unimplemented"):
            reason = "未实现：" + "；".join(it.get("reasons") or [])[:240]
            deco = f"@pytest.mark.skip(reason={_df._quote(reason)})\n" + deco
        elif _skip_rules.reason_for(it["title"], project):
            # 项目声明跳过（如「本项目不测第三方接口」）：声明式规则，重生不丢
            deco = ("@pytest.mark.skip(reason="
                    + _df._quote(_skip_rules.reason_for(it["title"], project))
                    + ")\n") + deco
        elif skip_reason:
            deco = f"@pytest.mark.skip(reason={_df._quote(skip_reason)})\n" + deco
        elif it.get("low_conf"):
            deco = ('@pytest.mark.skipif(os.environ.get("LOWCONF_SKIP") == "1", '
                    'reason="低置信步骤，已按执行页配置跳过")\n' + deco)
        # step 函数放模块级：测试函数只剩「goto + 逐步调用」，天然 ≤30 行
        fname = to_func_name(it["title"], idx)
        step_defs, calls = _steps.body_from_units(
            units, fname, project=project, module=it.get("module") or "")
        body = "\n".join(calls)
        if it.get("gap"):
            body = cmt(f"未实现：{it['gap']}") + "\n" + body
        # 预期一条都没转成可判定断言时：① 保留原文注释 ② 留一条可见性兜底断言，
        # 「整条用例零断言」是不允许出现的（跑绿等于什么都没验证）。
        stats = it.get("assert_stats") or {}
        if it["exp"] and not stats.get("assert_total"):
            block = cmt(f"预期: {it['exp']}")
            if block:
                body += "\n" + block
        if not it.get("has_assert"):
            # 带 zero-assert-fallback 标记：审计会把这条当「占位」而不是「验证」，
            # 所以整条用例零断言仍会被 step_guard 拦下（不能让兜底架空硬拦）。
            body += ("\n    # 该用例预期均无法确定性转断言：仅做页面可见兜底，真值待补"
                     "（web_agent.expected_to_assertion）"
                     f"  # {_guard.WEAK_MARK}\n"
                     '    expect(page.locator("body")).to_be_visible()'
                     f"  # {_guard.WEAK_MARK}")
        if param_case:
            # 数据文件名要在模块级 step 函数里可见：先绑到模块级变量再跑步骤。
            body = _df.PARAM_BIND + "\n" + body
            body = _steps.with_scenario_block(body, _df.scenario_asserts())
        # 硬规则兜底：函数体里只允许合法语句和 # 注释。正常路径都走 cmt，
        # 这里再编一次，万一有漏网的裸文本行，就地注释掉而不是产出坏脚本。
        body = enforce_body(body)
        if step_defs:
            funcs.append("\n".join(step_defs))
        funcs.append(FUNC.format(
            deco=deco, fname=fname, doc=_doc(it["title"]),
            extra=extra, body=body))

    header = (HEADER.replace("{base_url}", base_url)
                    .replace("{name}", "test_ui_generated.py")
                    .replace("{login_helpers}", LOGIN_HELPERS)
                    .replace("{locator_helpers}",
                             _selector_block(tracker.used_table())
                             + _resolve_block(project)
                             + LOCATOR_HELPERS + LABEL_HELPERS
                             + ASSERT_TYPE_HELPERS + NAV_HELPERS)
                    .replace("{head_block}",
                             SHARED_BLOCK + ARTIFACT_BLOCK
                             + (HEADED_BLOCK if headed else "")))
    # import os 现在无条件带（登录辅助与 _data_dir 都要用），不再按 has_upload 条件化。
    # 前置流程（nav_prelude.batch_lines）也会调 `_upload(..., os.path.join(_data_dir(), …))`，
    # 这类用例本身没有上传步骤 → has_upload 为 False，但 helper 必须发出来，
    # 否则 NameError: _data_dir（生成物过得去 ast、跑起来才炸）。
    consts = _df.data_consts(has_upload or "_data_dir()" in "\n".join(funcs), need_ph)
    script = header.replace("{functions}", consts + "\n".join(funcs))
    # 生成后审计（只统计不改脚本）：裸动作 / 单函数超 30 行。结果进 report，
    # tests/test_ui_step_guard.py 断言这批 0 违规，防规则被后续改动悄悄放宽。
    if report is not None:
        report["audit"] = _guard.audit(script)
        report["assert_stats"] = _assert_stats(script, items)
    # 最后一道闸：ast.parse 不过就抛错并指出行号，坏脚本绝不进 pytest。
    return validate_script(script, "script.py"), skipped


# 上传数据绑定（参数化载体选择 / UPLOAD_TOKEN 替换）拆到 param_plan.py
# （单文件 ≤300 行）。这里保留同名再导出：tests/test_ui_step_fixes 与历史脚本
# 一直是 `from core.ui.script_generator import _param_targets` 的。
from core.ui.param_plan import apply_upload as _apply_upload      # noqa: E402,F401
from core.ui.param_plan import param_targets as _param_targets    # noqa: E402,F401
