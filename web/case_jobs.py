"""后台任务（job）的创建与进度查询，供长耗时操作异步执行。

本模块负责**用例生成**这一条长耗时链路（Agent 一次生成要跑 4~8 轮模型调用，
实测 1~3 分钟）。同步等会把 HTTP 请求挂死——浏览器一直转圈，用户以为卡住而
重复提交，进而重复烧 token。所以提交后立刻返回进度页，由页面轮询拿实时日志。

任务表与进度快照在 `web/job_store`，Web 测试 Agent 的任务在 `web/ui_agent_jobs`
（本模块按老名字转出 `get` / `progress` / `create_ui_agent`，web 层调用不用改）。
"""

from __future__ import annotations

import os
import re
import time
from concurrent.futures import ThreadPoolExecutor

# 门面转发：web 层与既有测试仍按 case_jobs.<名字> 取用，行为不变。
# `_JOBS` / `_LOCK` 是**同一个对象**（不是副本），原地增删改对两边都生效。
from web.job_store import (  # noqa: F401
    _JOBS, _LOCK, _MAX_KEEP, _append_steps, _finish, _jid, _new_job, _spawn,
    get, progress,
)
from web.ui_agent_jobs import _AGENT_LOCK, _AGENT_WAIT, create_ui_agent  # noqa: F401
# 确定性补充层拆在 case_supplement（只算规则不碰调度），按老名字转出。
from web.case_supplement import supplement_matrix as _supplement_matrix  # noqa: F401
from web.case_batches import run_batches
from web.case_job_archive import (  # noqa: F401  按老名字转出，测试取用不变
    backup_same_day_draft as _backup_same_day_draft,
    prune_archives as _prune_archives,
    scoped_name as _scoped_name,
)
from web.delivery_hook import maybe as _maybe_deliver_v32  # 可选交付模式，默认关闭
from web.chain_hook import maybe as _maybe_chain  # 全链路用例独立 sheet，默认开启
from web.quality_repair_hook import maybe as _maybe_repair_quality  # 预期结果返修，默认开启

# 分批生成并发度：块彼此独立（各落临时文件），并发把总时长压到「最慢那块」附近。
# 默认 3；实测 4 并发稳定（全量 74 块 2.92×），5 以上 429 概率明显上升；
# 被限流时下调：set CASE_BATCH_WORKERS=2
_BATCH_WORKERS = 4


def batch_workers() -> int:
    """并发块数（环境变量可调，夹在 1~4 之间：1 = 退回逐块串行）。"""
    try:
        n = int(os.environ.get("CASE_BATCH_WORKERS") or _BATCH_WORKERS)
    except (TypeError, ValueError):
        n = _BATCH_WORKERS
    return max(1, min(4, n))


# 每块的生成指令：要求「一次写全」而不是「一次最多 N 条」——后者会让模型
# 一轮只写几条、反复检索试探，把轮次耗在拆着写上（实测 8 轮里 3 轮这么没的）。
# 条数上限压到 10~13：单请求耗时 ≈ 输出体积，15~19 条时会贴到上游网关的
# ~190s 窗口上直接 504（实测 194.4s / 189.5s 撞线）。步骤与预期也一句话封顶，
# 长篇步骤既拉长耗时又不进自动化（step_guard 只认一句一动作）。
def _batch_hint(quota: int, unit: str, part: int, parts: int) -> str:
    """单块生成指令：带上**本单元条数配额**，不再笼统要「10~13 条」。

    为什么带配额：同一份需求按小标题切块时，每块都"一次写全 10~13 条"，块数
    就是小节数，于是一个功能被切成十块就产出十倍条数（2026-11-16 实测：一个
    功能 10 小节 → 243 条，基准稿 44 个功能才 1011 条）。配额来自
    core/generator/quota（项目可覆盖），这里只负责说给模型听。
    """
    where = f"「{unit}」" if unit else "本功能"
    # 单元名可能是章节号（勾选章节模式只带叶子标题，只能按编号前缀归组）：
    # 那就不能让它写进模块列，否则交付表里全是「4.1」这种名字。
    numeric = bool(unit) and all(p.isdigit() for p in unit.split("."))
    if numeric:
        mod = ("\n「模块」列写这个功能的中文名（需求里给这个功能起的名字，去掉章节号），"
               "不要填章节号或子小节名；页面差异写进「页面菜单」列。")
    elif unit:
        mod = ("\n「模块」列一律写 " + where + "（去掉章节号），不要把章节标题、"
               "子小节名、页面名填进模块列；页面差异写进「页面菜单」列。")
    else:
        mod = ""
    of = f"（第 {part}/{parts} 块）" if parts > 1 else ""
    return ("\n\n注意：以上只是需求的一个片段，请只针对它生成用例，不要涉及片段之外"
            f"的内容。本片段属于{where}{of}，该功能整批上限 {quota} 条用例。"
            "优先顺序：1 条主流程（正向，走通即止）；文档明确写出的每个分支/异常流"
            "1 条；同一个校验规则覆盖多个字段/入口时**合并成一条**，字段名用「/」"
            "分隔、单条最多 5 个字段、阈值写进标题、预期写「各字段分别提示…」或"
            "「全部阻止提交」。文档没写状态机/权限矩阵/导出导入，就不要补这几类。"
            "单条步骤 3~6 句、预期一句话（一句一动作、带具体文案或数值）。"
            "预期只写**执行人在页面上看得见的结果**（某列显示什么、提示什么、"
            "跳到哪里），不写后台怎么做。"
            "预期每句都要能判 PASS/FAIL：「页面提示/页面显示」后面必须接上看到了"
            "什么（文档写了原话就写原话；没写就写「提示了哪类反馈」，例："
            "「页面提示『请上传行驶证主页』」或「页面提示必填校验未通过，提交按钮"
            "不可点」）。不要把「页面无报错提示」当成一句预期。"
            "步骤只写页面上做得到的动作：点击/输入/选择/上传/查看；禁止「抓包」"
            "「修改请求」「重放」「调用接口」「查看返回数据」这类操作，这一类场景"
            "不要生成。主流程写一条、走通即止、3~6 步；后面再做「查询/新增/修改/"
            "启停/删除」的每个子场景单独一条，标题写「（接主流程）」。"
            "不要分多次少量试探，也不要对同一章节重复检索；信息够用就直接 "
            "write_cases 落库。" + mod)

# 双文档输入专用：基线正文不随块下发（它 1 万字，塞进每块必撞网关窗口），
# 改为「已入库、按需检索」。缺字段规格时让模型去查，比让它猜更可靠——
# 2026-11-03 实测：不给这条提示时，模型会把基线里的枚举/范围凭印象补，
# 臆造检测能拦一部分，但拦不住「看起来合理」的取值。
_DUAL_BG_HINT = ("\n\n注意：完整需求已作为背景基线入库。上面片段里的改动点如果要用到"
                 "字段规格、枚举取值、错误文案、边界范围，而片段里没写全，"
                 "用 search_prd(keyword=..., source=\"baseline\") 或 read_chapter "
                 "按章节号检索，不要凭印象编。**只为上面的改动点设计用例**——"
                 "基线里本次没改到的功能不要全量出用例，最多补直接影响到的回归点。")

# ---------------------------------------------------------------- 用例生成
def _recon_warning(project: str) -> str:
    """项目名下没有任何侦察资产时返回告警，否则空串。

    为什么（2026-12-12 利用率验证复盘）：那次生成用项目名「利用率验证」，而
    需求、菜单树、页面快照全挂在「冷链物流综合平台」名下。工具调用一律返回
    `ok:false 本项目没有页面侦察数据`，`menu_tree.paths()` 与 `_real_entries()`
    都是空集，于是**每个**页面名/菜单名/字段名都判「查无实据」，成片降级成
    「（页面名待确认）」和【待确认】备注（实测 45 条降级、13 条文案改写）。
    真实节点失效不是模型编造，静默降级只会让人在用例里追查根本不存在的编造。
    """
    from core.ui import selector_map
    kb = os.path.dirname(selector_map.MAP_ROOT)
    proj = selector_map.safe_project(project)
    missing = [sub for sub in ("selectors", "states")
               if not os.path.isdir(os.path.join(kb, sub, proj))]
    if not os.path.isdir(os.path.join(os.path.dirname(kb), "projects", proj)):
        missing.append("projects")
    if len(missing) < 3:               # 缺一层还算有据，只报全空
        return ""
    return (f"「{proj}」名下没有侦察资产（selectors / states / projects 均不存在）："
            "本次生成的页面名、菜单名、字段名会全部判无据，成片降级为【待确认】。"
            "先按该项目名跑一次侦察采集，或确认项目名是否写成了真实有数据的那个。")


def create(project: str, kind: str, requirement: str,
           keys: list[str] | None = None,
           unit_titles: dict[str, str] | None = None,
           regen_ctx: dict | None = None,
           doc: str = "", ver: str = "", diff: str = "",
           base_file: str = "") -> str:
    """启动后台生成任务，返回 job id。

    keys 保留选中章节，供反馈归类。
    regen_ctx 非空表示这是「单条补生成」任务：只重写被打回的那一条，
    结果只进 job.cases，**不在这里合并文件**——并入与否由补充审核区确认后处理。
    doc / ver：来源文档名与版本，写进归档文件附加 sheet 的「依据文档」列。
    diff：本次代码变更（unified diff）。非空时生成链路会解析出变更面并注入
    首轮指令，让用例聚焦改动过的路由/函数；空串则提示词逐字不变。
    base_file：追问答复增强流程的主用例文件。非空时审核保存页会把生成结果
    **并入这份文件**（老用例 + 新用例合并重排编号，产出全新 xlsx 不覆盖旧稿），
    而不是按普通流程另存新文件。
    """
    jid = _jid()
    # 同一项目同一类型的全量生成不允许并行：两轮都会写同一个自动名
    # （项目-类型-日期），后到的整份覆盖先到的，且两边都以为自己成功了
    # （2026-12-02 实际踩到，只能靠归档兜底，兜不住用户在页面上看到的条数）。
    if not keys and not (regen_ctx or None):
        for other in _running_same(project, kind):
            _new_job(jid, project=project, kind=kind, keys=[], unit_titles={},
                     type="full", cases=[], quality=None)
            _finish(jid, status="error",
                    error=f"「{project}」已有一轮 {kind} 生成在进行中（{other}），"
                          f"同时跑会互相覆盖交付文件，等它结束再点生成。")
            return jid
    ctx = regen_ctx or None
    dropped: list[dict] = []
    chapters: dict = {}
    if keys:
        # 非功能章节（修订记录/发布计划/验收标准…）当生成单元会产出测「PRD 文档本身」
        # 的用例，在生成前就排掉并留痕；判据见 core/generator/chapter_kind.py
        from core.generator import chapter_kind, chapter_scope
        chapters = chapter_scope.load_chapters(project)
        if chapters:
            keys, dropped = chapter_kind.filter_keys(list(keys), chapters)
    _new_job(jid, project=project, kind=kind, keys=list(keys or []),
             unit_titles=dict(unit_titles or {}),
             type="regen" if ctx else "full", regen_ctx=ctx,
             regen_round=int((ctx or {}).get("round") or 0),
             doc=str(doc or "").strip(), ver=str(ver or "").strip(),
             diff=str(diff or "").strip(),
             base_file=str(base_file or "").strip(),
             cases=[], quality=None)
    _warn = _recon_warning(project)
    if _warn:
        _append_steps(jid, ["[事实源] " + _warn])
    from core.generator import chapter_kind as _ck
    if dropped:
        _append_steps(jid, ["[单元] " + _ck.describe(dropped)])
    _summary = _ck.summarize_kept(list(keys or []), chapters)
    if _summary:
        _append_steps(jid, ["[单元] " + _summary])
    _spawn(jid, _work, requirement, project, kind)
    return jid


def _work(jid: str, requirement: str, project: str, kind: str) -> None:
    try:
        from core.agents.case_agent import graph
        from core.agents.case_agent import spec
        from core.agents.case_agent.prompt import needs_dual_doc
        from core.generator.batch_split import scope_for_generation, split_units

        _backup_same_day_draft(jid, project, kind)
        job = get(jid) or {}
        doc, ver = str(job.get("doc") or ""), str(job.get("ver") or "")
        diff = str(job.get("diff") or "")
        # 双文档只切「本次变更」段：基线是背景，不是待覆盖需求（见 batch_split 注释）。
        # 切块单位是**功能单元**（父级标题），不是最深小标题——按小标题切会让
        # 条数随小节数线性膨胀（见 _batch_hint）。
        # 勾选章节时把「选了哪几个功能」告诉切块器（4.2.1… → 功能 4.2），
        # 否则章节内的小标题会让它误判单元层级，配额被摊薄。
        _keys = [str(k) for k in (job.get("keys") or []) if str(k).strip()]
        _want = sorted({".".join(k.split(".")[:-1]) for k in _keys if "." in k})
        chunks = split_units(scope_for_generation(requirement), units_wanted=_want,
                             unit_titles=job.get("unit_titles") or {})
        if needs_dual_doc(requirement):
            # 基线正文不随块下发，改为「已入库、按需检索」，否则每块都背上 1 万字。
            for c in chunks:
                c["text"] = c["text"] + _DUAL_BG_HINT
        if len(chunks) <= 1:
            out = graph.run(chunks[0]["text"] if chunks else requirement,
                            project=project, kind=kind,
                            doc=doc, ver=ver, diff_text=diff,
                            fact_source=requirement,
                            on_step=lambda entries: _append_steps(jid, entries))
        else:
            out = _run_batches(jid, chunks, project, kind, doc, ver, diff,
                               fact_source=requirement)
        # 入口分流（core/intent_router）：需求写的是「跑 UI 用例」这类
        # UI 自动化诉求时 Agent 不会启动模型，直接把话挂进日志等人换入口。
        if out.get("end_reason") == "redirect":
            r = out.get("redirect") or {}
            _append_steps(jid, ["[分流] " + str(r.get("message") or "")])
            _finish(jid, status="done", cases=[], count=0, quality=None,
                    end_reason="redirect", draft_file="", redirect=r)
            return
        # 缺标题的条目不进交付文件，也不计入条数：它既执行不了也追溯不了。
        # 这里统一剔除并留痕（单批/分批两条路都经过这里），避免「页面显示 88 条、
        # 下载文件只有 58 条」这种对不上的情况（2026-10-31 真实端到端踩到）。
        _raw = out.get("cases") or []
        _kept = [c for c in _raw if not spec.is_blank(c)]
        if len(_kept) != len(_raw):
            lost = [c for c in _raw if spec.is_blank(c)]
            # 带上原始键名：否则只知道「丢了 14 条」，不知道模型到底写了什么键，
            # 没法判断是别名表缺项还是它压根没给标题。
            keys = next((", ".join(list(c.keys())[:8]) for c in lost if c), "（空对象）")
            _append_steps(jid, [f"[告警] {len(lost)} 条用例缺「用例标题」，"
                                f"未写入交付文件（已从条数中扣除）；"
                                f"首个缺失条目的原始键：{keys}"])
            out["cases"], out["count"] = _kept, len(_kept)
        out = _supplement_matrix(jid, requirement, out, kind,
                                 meta={"source_doc": doc, "version": ver,
                                       "project": project,
                                       # 配额闸要知道本次跑了几个功能单元，
                                       # 才能把「单单元上限 × 单元数」当总预算。
                                       # 单元数按**功能**算，不按块数算：
                                       # 一个功能切成 4 块也只是 1 个功能的预算
                                       "units": len({c["unit"] for c in chunks}),
                                       # 部分失败要落进「说明与覆盖自检」，评审打开
                                       # 文件就能看到哪几个单元没产出
                                       "missing_units": out.get("missing_units") or []})
        # R4（2026-12-03，当日下调）：audit8 D/I 缺口**只检测不改盘**。正常链路的四要素
        # 由 spec_io.write_workbook 里的 pre_cond.enrich 在落盘时补齐，回灌拿到的内存
        # 副本还是模型原文，改了也只会让内存与文件不一致、并和 pre_cond 抢同一列。
        # 所以传 apply=False：cases 原样不动，只留 stat 供人看旁路（boundary_fill 等）
        # 有没有真出缺口。
        try:
            from core.generator import audit_backfill
            _bf_cases, _bf = audit_backfill.backfill(
                out.get("cases") or [], project=project,
                requirement=requirement, apply=False)
            _append_steps(jid, [f"[审计回灌·检测] {audit_backfill.summary(_bf)}"])
        except Exception as e:  # noqa: BLE001  检测失败不该拖垮已成功的生成
            _append_steps(jid, [f"[审计回灌·检测] 跳过：{type(e).__name__}: {e}"])
        timings = out.get("timings") or []
        llm_elapsed = float(out.get("llm_elapsed") or 0)
        # 耗时留痕：一行汇总（模型名取最后一次调用的），供和网关单请求超时窗口比对。
        model = next((str(t.get("model") or "") for t in reversed(timings)
                      if t.get("model")), "")
        if llm_elapsed:
            _append_steps(jid, [f"[耗时] 模型调用合计 {llm_elapsed:.1f}s（共 "
                                f"{len(timings)} 次）",
                                f"[generate] elapsed={llm_elapsed:.1f}s "
                                f"model={model or 'unknown'} "
                                f"count={out.get('count', 0)}"])
        _append_steps(jid, _p0_lines(out.get("cases") or [], project))
        # 章节子集生成：文件名带上章节名，别和全量稿同名互相覆盖。
        _scoped = _scoped_name(str(out.get("file") or ""), get(jid) or {})
        if _scoped != str(out.get("file") or ""):
            _append_steps(jid, [f"[文件] 子集产物已按章节命名：{os.path.basename(_scoped)}"])
            out["file"] = _scoped
        # **0 条产出不算成功**（2026-11-03 实测）：主模型偶尔只回一段说明、
        # 一个工具都不调就收尾，草稿 0 条。此时报 status=done 会让用户拿到
        # 空文件却看到"生成成功"——比报错更难查。判成 error 并说清原因。
        if not out.get("cases"):
            reason = str(out.get("end_reason") or "")
            _append_steps(jid, [
                "[失败] 本次未产出任何用例（模型未调用工具即结束）。"
                + (f"结束原因：{reason}。" if reason else "")
                + "请重跑，或检查模型服务是否可用。"])
            _finish(jid, status="error",
                    error="模型未产出任何用例（无工具调用即结束）"
                          + (f"，结束原因 {reason}" if reason else ""),
                    count=0, elapsed=llm_elapsed, timings=timings)
            return
        # 图里带回来的 quality 是**最后一次 write_cases** 的自查（模型往往分几批写），
        # 直接展示会报「16/16 条合规」而交付文件有 106 条。合并后按整批重算一遍。
        quality = out.get("quality")
        try:
            from core.generator.quality_check import check_batch
            quality = check_batch(out.get("cases") or []) or quality
        except Exception:  # noqa: BLE001  自检是附加信息，不该拖垮生成
            pass
        # 交付模式是**可选开关**：默认不打开时，上面所有行为一字不变。
        # 打开后只多产一份 V3.2 七页稿，不回写原始用例稿、不改返回结构。
        _maybe_deliver_v32(jid, out, project, requirement, doc, ver, model)
        _maybe_chain(jid, out, project)  # 增益产物：失败只记日志，不改主用例/返回结构
        # 预期结果返修：就地改写 V3/V9 的预期列（也改了 out["cases"]），失败只记日志。
        _maybe_repair_quality(jid, out, requirement, project)
        # 语义修正 + 语义自检 + 自检页重拍：顺序与理由见模块 docstring。
        from web.case_quality_pipeline import run as _quality_pipeline
        # 覆盖分母要按「这次勾了哪些章节」算，不能拿整库需求——否则覆盖率
        # 永远低得没有参考价值；scope 从生成输入透传，禁止从产物反推。
        out["scope_keys"] = _keys
        _quality_pipeline(jid, out, project, requirement)
        # 上面那次 quality 是返修前算的，必须回炉；这里的数描述「用户最终拿到的用例」。
        missing = out.get("missing_units") or []
        try:
            from core.generator.quality_check import check_batch
            quality = check_batch(out.get("cases") or []) or quality
        except Exception:  # noqa: BLE001  自检是附加信息，不该拖垮生成
            pass
        if missing:
            _append_steps(jid, ["[部分失败] 下列功能单元本次未产出用例："
                                + _missing_text(missing)
                                + "。其余模块可交付，请补齐或重跑这些单元"])
        _finish(jid, status="partial" if missing else "done",
                cases=out.get("cases") or [],
                count=out.get("count", 0), quality=quality,
                end_reason=out.get("end_reason", ""),
                elapsed=llm_elapsed, timings=timings,
                draft_file=out.get("file", ""),
                missing_units=missing,
                audit=_audit_line(out.get("cases") or [], requirement, project),
                coverage=_coverage_line(out.get("cases") or [], requirement, project))
    except Exception as e:  # noqa: BLE001
        _finish(jid, status="error", error=f"{type(e).__name__}: {e}")



def _running_same(project: str, kind: str) -> list[str]:
    from web.job_store import _JOBS
    return [j for j, job in _JOBS.items()
            if job.get("status") == "running"
            and str(job.get("project") or "") == project
            and str(job.get("kind") or "") == kind]


# 分批并发生成拆在 case_batches（合并/去重/落盘），按老名字转出。
_run_batches = run_batches


def _unit_label(m: dict) -> str:
    """功能单元名（分块时带上 1of4 之类的块序，否则同单元多块看不出漏了哪块）。"""
    unit = str(m.get("unit") or "未命名单元")
    parts = int(m.get("parts") or 1)
    return unit if parts <= 1 else f"{unit}（{m.get('part')}of{parts}）"


def _missing_text(missing: list[dict], limit: int = 10) -> str:
    names = "、".join(_unit_label(m) for m in missing[:limit])
    return names + (f" 等 {len(missing)} 块" if len(missing) > limit else "")


def _audit_line(cases: list[dict], requirement: str, project: str) -> dict:
    """交付结论（audit8 十维，纯正则，毫秒级）：给页面和日志一个可复核的数。

    页面必须标「参考分，非交付依据」——门槛 19 是自造指标（见 SESSION_STATE
    2026-11-22），不能拿它当交付判据。
    """
    try:
        from core.generator import audit8
        res = audit8.audit(cases, requirement or "", project or "")
        return {"summary": res["summary"], "score": res["score"],
                "verdict": res["verdict"]}
    except Exception as e:  # noqa: BLE001  审计是附加信息，不该拖垮生成
        return {"summary": f"未审计（{type(e).__name__}: {e}）"}


def _coverage_line(cases: list[dict], requirement: str, project: str) -> dict:
    """全集需求点覆盖：分母来自完整需求原文，与交付稿自检表同一口径。

    是**交付后核对**，不是 G9 门禁（门禁仍按片段判，见 tools_gate._points 的
    刷分陷阱注释）；口径必须与 sheets_selfcheck 的「需求点覆盖（账本）」一致，
    否则页面与文件里两个数。
    """
    try:
        from core.generator import traceability
        points = traceability.extract_points(requirement or "", tag_chapters=True)
        if not points:
            return {}
        res = traceability.check(points, cases, soft=0.15, project=project or "")
        denom = res["total_points"] - int(res.get("boundary_count") or 0)
        return {"covered_points": res["covered_points"],
                "denom": denom or res["total_points"],
                "total_points": res["total_points"],
                "uncovered": len(res["uncovered"]),
                "weak": len(res.get("weak_covered") or []),
                "coverage": res["coverage"]}
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}


def _p0_lines(cases: list[dict], project: str = "") -> list[str]:
    """P0 占比体检的日志行（超阈值时带警示与清单，供进度页直接看）。

    阈值按项目配置读（`config/case_quality.json` 的 `p0_ratio_limit`，
    默认 30%），不在这里写死数字。
    """
    if not cases:
        return []
    try:
        from core.generator import priority_ratio as pr
        res = pr.analyze(cases, project=project)
        return [f"[P0占比] {res['summary']}"] + pr.warning_lines(res)
    except Exception as e:  # noqa: BLE001
        return [f"[P0占比] 统计失败：{type(e).__name__}: {e}"]
