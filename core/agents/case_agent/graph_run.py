"""用例生成 Agent 的一次运行编排（入口实现在这里，`graph.run` 只做转发）。

拆出来的原因：`run()` 里混着「意图门 → 建图 → 首轮指令 → invoke/stream 累积 →
质量检查 → 组装返回值」六件事，90 多行；和图的节点、路由放在同一个文件会顶破
单文件 300 行红线。拆开后 `graph.py` 只保留图本身（节点/路由/编译），
「怎么跑一次」在这里。

与 graph.py 的关系是单向的：本模块 import graph，graph **不在模块级** import 本模块
（`graph.run` 在函数体内转发），所以两边都不会踩到半初始化模块。
"""

from __future__ import annotations

from core.agents.case_agent import tools as agent_tools
from core.agents.case_agent.graph import (DEFAULT_MAX_ITERATIONS, build_agent,
                                          testcase_generator_agent)


def _instruction(requirement: str, project: str, kind: str,
                 lesson: str = "", facts: str = "", diff: str = "",
                 env_facts: str = "", library: str = "",
                 align: str = "", chain: str = "") -> str:
    """首轮 user 消息：把归档位置一起交给模型，省得它猜。

    lesson 是本项目历史打回口径（`core.generator.lesson_inject`）。放这一层而不是
    system：它按章节相关，进 system 会让缓存整片失效，还挤占 8400 字符的体积闸。
    facts 同理（`core.generator.page_facts_ctx`）：环境侦察事实只在首轮 user 给，
    零侦察项目是空串、提示词逐字不变。
    diff 同理（`core.generator.diff_surface`）：代码变更面事实（需求侧 AB CD
    双文档之外的实现侧输入），空 diff 空串。
    env_facts 同理（`core.generator.env_profile`）：账号角色/可用数据/外部依赖——
    侦察拿不到的三类环境事实，未配置时是空串。
    library 同理（`core.generator.case_library`）：同场景的全绿历史用例，只做
    写法参考；库里没有相关条目时是空串。
    align 同理（`core.generator.align`）：生成前人确认过的范围/核心/通过标准，
    没对齐时是空串。
    chain 同理（`core.generator.chain_matrix`）：从本项目章节库确定性抽出的
    跨模块/跨角色链路骨架，让模型看到全局接力关系而非只有检索片段；无信号时
    是空串、提示词逐字不变。
    """
    head = (f"请为下面的需求生成测试用例。归档要求：project=「{project}」，"
            f"kind=「{kind}」。\n\n")
    if lesson:
        head += lesson + "\n"
    if library:
        head += library + "\n"
    if facts:
        head += facts + "\n"
    if env_facts:
        head += env_facts + "\n"
    if diff:
        head += diff + "\n"
    if align:
        head += align + "\n"
    if chain:
        head += chain + "\n"
    return head + f"需求原文：\n{requirement}"


def _diff_facts(diff_text: str) -> str:
    """diff 文本 → 变更面注入段（空 diff 返回空串，提示词逐字不变）。"""
    if not str(diff_text or "").strip():
        return ""
    from core.generator import diff_surface as _ds
    return _ds.facts_for_prompt(_ds.parse(diff_text))


def run_impl(requirement: str, max_iterations: int = DEFAULT_MAX_ITERATIONS,
             existing_cases: list[dict] | None = None,
             project: str = "未命名项目", kind: str = "ui",
             doc: str = "", ver: str = "", on_step=None, chunk: int = 0,
             diff_text: str = "", fact_source: str = "",
             scope_keys: list | None = None) -> dict:
    """跑一次用例生成。

    返回 {cases, count, quality, end_reason, steps, iteration}。
    steps 是 Agent 走过的每一轮（model 决策 + 工具结果）的可读日志。

    on_step：给回调（收到本轮新增的 log 列表）时用 stream 逐步产出，
    调用方能实时拿到进度；不给则一次性 invoke，行为与原来一致。

    doc / ver：来源文档名与版本，写进附加 sheet 的「依据文档」列；
    不传就是「未记录」，不从路径反推。

    chunk：第几块（并发分批时由 web/case_jobs 传入，>0 表示这一块是并发生成的一路）。
    只用于日志与上下文留痕——落库路径由 tools_io 的线程局部状态各自分配，
    互不覆盖。

    入口先过意图门（core/intent_router）：需求里写的是「跑 UI 用例」这类
    UI 自动化诉求时直接 redirect，不启动模型（end_reason=redirect）。

    fact_source：**完整需求原文**（双文档模式下的基线+改动全集）。requirement
    是切给模型看的片段，拿它当「出处」核对事实会把片段外的真实内容判成臆造
    （2026-11-03 实测：改动文档写的「默认填充近24H」，用基线片段核对就成了
    「需求里没有」）。它只进自检表核对，**不进提示词**，所以不占模型上下文。
    """
    from core import intent_router as _ir
    redirect = _ir.gate("case_agent", requirement,
                        "" if project == "未命名项目" else project)
    if redirect:
        return {"cases": [], "count": 0, "quality": None, "end_reason": "redirect",
                "steps": [], "iteration": 0, "file": "", "redirect": redirect}
    from core.generator.quality_check import check_batch

    app = (testcase_generator_agent if max_iterations == DEFAULT_MAX_ITERATIONS
           else build_agent(max_iterations))
    agent_tools.reset_pending()
    # 项目名/类型/来源文档交给工具层兜底：模型常常不传 project（参数是它自由
    # 生成的），不注入就会一律落「未命名项目」目录。
    agent_tools.set_context(project=project, kind=kind, doc=doc, ver=ver,
                            chunk=chunk, requirement=requirement,
                            fact_source=fact_source, scope_keys=scope_keys)
    # 打回反哺：把本项目历史口径带进首轮指令（没有可用历史就是一串空字符串，
    # 提示词逐字不变）。取不到不该让生成起不来——它是增益不是依赖。
    from core.generator import lesson_inject as _li
    lesson = _li.lessons(requirement, project)
    kb_block, kb_log = _li.kb_recall(requirement, project)
    if kb_block:
        lesson = (lesson + "\n\n" + kb_block).strip() if lesson else kb_block
    from core.generator import rule_ledger as _rl
    cmode = _rl.contract_mode()
    rc = _rl.contract_block(project, full=(cmode == "full")) if cmode != "off" else ""
    if rc:
        lesson = (lesson + "\n\n" + rc).strip() if lesson else rc
    log_lines = [f"[打回反哺] {_li.summary(lesson)}"] if lesson else []
    if rc:
        log_lines.append(f"[规则契约] 模式={cmode} 必测规则 "
                         f"{len(_rl.forced_rules(project))} 条已注入")
    elif cmode == "off":
        log_lines.append("[规则契约] 开关关闭，未注入")
    log_lines.append(kb_log)
    # 页面事实注入（方案 1）：环境侦察数据存在才注入，零侦察提示词逐字不变。
    from core.generator import page_facts_ctx as _pf
    facts = _pf.facts(project)
    if facts:
        n_enum = len(_pf.load_enum_fields(project))
        log_lines.append(f"[页面事实] 已注入环境侦察事实（{n_enum} 个枚举字段），"
                         "生成时可直接引用，不再标待确认")
    # 用例库召回：同场景的全绿历史用例当写法参考（零命中 → 空串，提示词逐字不变）。
    from core.generator import case_library as _cl
    hits = _cl.retrieve(requirement, project)
    library = _cl.block(requirement, project) if hits else ""
    if library:
        log_lines.append(f"[用例库] {_cl.summary(hits)}")
    # 环境档案注入：账号/数据/依赖是侦察与 PRD 都给不出的第三类事实。
    from core.generator import env_profile as _ep
    env_facts = _ep.facts(project)
    if env_facts:
        log_lines.append(f"[环境档案] 已注入 {_ep.summary(project)}，"
                         "前置条件与权限场景可直接引用")
    # 需求对齐结论（生成前人确认的范围/核心/通过标准，core.generator.align）：
    # 没填就是空串，提示词逐字不变——与 lesson/facts 同一条缓存纪律。
    from core.generator import align as _al
    align = _al.facts(project)
    if align:
        log_lines.append(f"[需求对齐] {_al.summary(project)}")
    # 跨模块/跨角色链路骨架（core.generator.chain_matrix）：从本项目章节库
    # 确定性抽出的紧凑链路片段，让模型看到全局接力关系而非只有检索片段。
    # 取不到不该让生成起不来——与 lesson 同为增益不是依赖，空则提示词逐字不变。
    chain = ""
    try:
        from core.generator import chain_matrix as _cm
        from core.generator import chapter_scope as _cs
        chain = _cm.build_prompt_block(_cs.load_chapters(project))
    except Exception:  # noqa: BLE001
        chain = ""
    if chain:
        log_lines.append("[链路骨架] 已注入跨模块/跨角色链路片段")
    state = {
        "messages": [("user", _instruction(
            requirement, project, kind, lesson, facts,
            _diff_facts(diff_text), env_facts, library, align, chain))],
        "project": project,
        "requirement": requirement,
        "existing_cases": list(existing_cases or []),
        "draft_cases": [],
        "iteration": 0,
        "log": log_lines,
        "timings": [],
        "end_reason": "",
        "write_failures": 0,
    }
    config = {"recursion_limit": max_iterations * 2 + 8}
    # 兜底轮（轮次用尽后"只许写"）要分两段：tools→force→model，固定多给几圈
    if on_step is None:
        out = app.invoke(state, config)
    else:
        # log 在 CaseState 上是 operator.add，每个 chunk 只带本轮新增，
        # 所以要自己累积成完整日志，否则只能拿到最后一轮。
        out = {"draft_cases": [], "log": [], "timings": [],
               "iteration": 0, "end_reason": "", "force_used": False,
               "write_failures": 0}
        # 开局注入行（打回反哺/页面事实/环境档案/用例库/需求对齐）挂在 state 上，
        # 不会出现在任何 stream chunk 里——此前这批行在页面与 CLI 日志上**从不显示**，
        # 「注入了什么」只剩模型行为一个间接证据。先原样吐出，注入可观测。
        if log_lines:
            out["log"].extend(log_lines)
            on_step(list(log_lines))
        for chunk in app.stream(state, config):
            for val in chunk.values():
                if not isinstance(val, dict):
                    continue
                for key in ("draft_cases", "iteration", "end_reason", "force_used",
                            "write_failures"):
                    if key in val:
                        out[key] = val[key]
                out["timings"].extend(val.get("timings") or [])
                entries = val.get("log") or []
                if entries:
                    out["log"].extend(entries)
                    on_step(list(entries))

    cases = out.get("draft_cases") or []
    quality = check_batch(cases) if cases else None
    end_reason = out.get("end_reason") or (
        "normal" if cases else "error")
    timings = list(out.get("timings") or [])
    return {
        "cases": cases,
        "count": len(cases),
        "quality": quality,
        "end_reason": end_reason,
        "steps": out.get("log") or [],
        "iteration": out.get("iteration", 0),
        # 本次是否用过"叫停检索、只许写"的兜底轮（批次层汇总成兜底率）
        "force_used": bool(out.get("force_used")),
        # 模型调用耗时留痕（逐轮 + 合计）：判断「是否撞网关单请求超时窗口」的依据。
        "timings": timings,
        "llm_elapsed": round(sum(float(t.get("seconds") or 0)
                                 for t in timings), 1),
        # Agent 生成时就已落库，页面审核通过后覆盖同一文件，避免留下两份。
        "file": agent_tools.last_archive(),
    }
