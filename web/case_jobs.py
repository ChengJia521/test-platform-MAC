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
# 确定性补充层拆在 case_supplement（那里只算规则，不碰任务调度）；
# 按老名字转出，测试与既有调用 `case_jobs._supplement_matrix` 不变。
from web.case_supplement import supplement_matrix as _supplement_matrix  # noqa: F401
from web.delivery_hook import maybe as _maybe_deliver_v32  # 可选交付模式，默认关闭
from web.chain_hook import maybe as _maybe_chain  # 全链路用例独立 sheet，默认开启
from web.quality_repair_hook import maybe as _maybe_repair_quality  # 预期结果返修，默认开启

# 分批生成并发度：块之间彼此独立（各自落自己的临时文件），并发跑能把总时长从
# 「各块之和」压到「最慢那块附近」。默认 3 —— 再高容易触发中转端点限流（实测
# 4 并发实测稳定（全量 74 块，2.92× 加速比），5 以上 429 概率明显上升）；
# 被限流时用环境变量下调：
#   set CASE_BATCH_WORKERS=2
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
    _new_job(jid, project=project, kind=kind, keys=list(keys or []),
             unit_titles=dict(unit_titles or {}),
             type="regen" if ctx else "full", regen_ctx=ctx,
             regen_round=int((ctx or {}).get("round") or 0),
             doc=str(doc or "").strip(), ver=str(ver or "").strip(),
             diff=str(diff or "").strip(),
             base_file=str(base_file or "").strip(),
             cases=[], quality=None)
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
                                       "units": len({c["unit"] for c in chunks})})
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
        # 预期结果返修：就地改写 V3(无落点)/V9(照抄) 的预期为可判定断言。
        # 失败只记日志不改主结构；注意它就地改了 out["cases"] 与交付文件的预期列。
        _maybe_repair_quality(jid, out, requirement, project)
        _finish(jid, status="done", cases=out.get("cases") or [],
                count=out.get("count", 0), quality=quality,
                end_reason=out.get("end_reason", ""),
                elapsed=llm_elapsed, timings=timings,
                draft_file=out.get("file", ""))
    except Exception as e:  # noqa: BLE001
        _finish(jid, status="error", error=f"{type(e).__name__}: {e}")


def _running_same(project: str, kind: str) -> list[str]:
    from web.job_store import _JOBS
    return [j for j, job in _JOBS.items()
            if job.get("status") == "running"
            and str(job.get("project") or "") == project
            and str(job.get("kind") or "") == kind]


def _scoped_name(path: str, job: dict) -> str:
    """章节子集生成的文件名带上章节名，别和全量稿同名。

    自动名只有「项目-类型-日期」，单章实验稿和全量稿长得一模一样，
    用户根本分不出哪份是哪个（2026-12-02 覆盖事故的根因之一）。
    """
    if not path or not os.path.exists(path):
        return path
    keys = [str(k) for k in (job.get("keys") or []) if str(k).strip()]
    if not keys:
        return path
    titles = {str(k): str(v) for k, v in (job.get("unit_titles") or {}).items()}
    names: list[str] = []
    for k in keys:
        unit = ".".join(k.split(".")[:-1]) if "." in k else k
        name = titles.get(unit) or titles.get(k) or unit
        if name and name not in names:
            names.append(name)
    if not names:
        return path
    tag = "、".join(names[:2]) + (f"等{len(names)}章" if len(names) > 2 else "")
    tag = re.sub(r'[\\/:*?"<>|]', "", tag)[:40]
    base, ext = os.path.splitext(path)
    dest = f"{base}-{tag}{ext}"
    i = 2
    while os.path.exists(dest):
        dest = f"{base}-{tag}-{i}{ext}"
        i += 1
    try:
        os.replace(path, dest)
        for side in (".postprocess.json", ".sixdims.json"):
            if os.path.exists(path + side):
                os.replace(path + side, dest.replace(".xlsx", "") + side)
        return dest
    except OSError:
        return path


def _prune_archives(dest: str, keep_days: int = 7, floor: int = 5) -> None:
    """归档无限增长：只删 7 天前、且同名前缀还剩至少 floor 份的那些。"""
    base, ext = os.path.splitext(dest)
    pat = re.compile(re.escape(os.path.basename(base)) + r"-备份-\d{8}-\d{6}"
                     + re.escape(ext) + "$")
    folder = os.path.dirname(dest) or "."
    try:
        olds = sorted((os.path.getmtime(os.path.join(folder, f)), f)
                      for f in os.listdir(folder) if pat.match(f))
    except OSError:
        return
    cutoff = time.time() - keep_days * 86400
    for mtime, f in olds:
        if len(olds) <= floor:
            break
        if mtime < cutoff:
            try:
                os.remove(os.path.join(folder, f))
                olds.pop(0)
            except OSError:
                pass


def _backup_same_day_draft(jid: str, project: str, kind: str) -> None:
    """单章/子集重跑前，把同名的全日稿挪到 -备份-<ts>.xlsx。

    自动名只有「项目-类型-日期」，子集重跑会整份覆盖当天的全量稿
    （2026-12-02 实测：--units 4.7 覆盖了 1084 条的全量实验稿）。原文
    已挪走就不再动，失败只记日志——备份是增益，不许拖垮生成。
    """
    from core import store
    dest = os.path.join(store.sub_dir(project, f"cases/{kind}"),
                        store.case_filename(project, store.today(), kind) + ".xlsx")
    if not os.path.exists(dest):
        return
    ts = time.strftime("%Y%m%d-%H%M%S")
    archived = dest.replace(".xlsx", f"-备份-{ts}.xlsx")
    try:
        os.replace(dest, archived)
        # 记账文件跟着稿走：只剩主稿、记账描述的是另一份内容时，
        # 比没有记账更容易骗人（2026-12-02 覆盖事故后留下了假账）。
        for side in (".postprocess.json", ".sixdims.json"):
            if os.path.exists(dest + side):
                os.replace(dest + side, archived.replace(".xlsx", "") + side)
        _append_steps(jid, [f"[备份] 重跑前，已把同日稿挪到 -备份-{ts}.xlsx"])
    except OSError as e:
        _append_steps(jid, [f"[备份] 跳过：{e}"])
    _prune_archives(dest)


def _run_batches(jid: str, chunks: list[dict], project: str, kind: str,
                 doc: str, ver: str, diff: str = "",
                 fact_source: str = "") -> dict:
    """分批并发生成，全部完成后按原逻辑合并重写。

    并发为什么安全：每块的落库结果与上下文都放在线程局部（`tools_io`），
    各块写自己的临时 xlsx，互不覆盖；合并只在所有块返回后进行。
    合并口径与串行版完全一致：按块序拼 cases → 统一 normalize → 重写最后一份，
    其余临时文件删掉，避免归档目录留一堆半成品。

    diff 每块都给：变更面属于整份需求的实现侧上下文，不按章节切分；
    文本预算仅 ~700 字符，N 块的重复注入成本可接受。
    """
    from core.agents.case_agent import graph, spec

    total = len(chunks)
    workers = min(batch_workers(), total)
    _append_steps(jid, [f"[分批生成] 章节拆为 {total} 批，并发 {workers} 路生成后合并"])

    from core.generator import quota

    def _one(i: int) -> dict:
        u = chunks[i - 1]
        ch = u["text"]
        where = f"[批{i}]"
        _append_steps(jid, [f"{where} 开始（{u['unit'] or '未命名单元'}"
                            f"{'/' + str(u['part']) + 'of' + str(u['parts']) if u['parts'] > 1 else ''}"
                            f"，{len(ch)} 字符）"])
        # 配额按单元算再摊到块：整单元 cap 条，块内不许超 ceil(cap/parts)。
        cap = quota.per_unit(project)
        per = max(3, -(-cap // max(1, u["parts"])))
        # 本单元页面证据（字段/控件类型）拼在本块正文后：枚举值已由
        # page_facts_ctx 全局注入，这里补的是「这一页有哪些字段」。
        # A/B 实测（4.2/4.17 各 25 条）：待确认 17→9、15→10，无报错兜底 10→0。
        from core.generator import unit_evidence
        req = (ch + _batch_hint(per, u["unit"], u["part"], u["parts"])
               + unit_evidence.block(project, ch))
        try:
            part = graph.run(req, project=project, kind=kind, doc=doc, ver=ver,
                             chunk=i, diff_text=diff, fact_source=fact_source,
                             on_step=lambda entries, w=where: _append_steps(
                                 jid, [f"{w} {e}" for e in entries]))
        except Exception as e:  # noqa: BLE001  单块失败不拖垮其他块
            _append_steps(jid, [f"{where} 失败：{type(e).__name__}: {e}"])
            return {"chunk": i, "cases": [], "file": "", "timings": [],
                    "llm_elapsed": 0.0, "end_reason": "error", "quality": None}
        _append_steps(jid, [f"{where} 完成 {part.get('count', 0)} 条"
                            f"（模型 {float(part.get('llm_elapsed') or 0):.1f}s）"])
        return {"chunk": i, "cases": part.get("cases") or [],
                "file": part.get("file") or "", "timings": part.get("timings") or [],
                "llm_elapsed": float(part.get("llm_elapsed") or 0),
                "end_reason": part.get("end_reason") or "", "quality": part.get("quality")}

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        parts = list(ex.map(_one, range(1, total + 1)))
    wall = time.time() - t0

    cases, timings, files, llm_elapsed = [], [], [], 0.0
    end_reason, quality, errors = "", None, 0
    for p in parts:                       # ex.map 保序 = 块序，合并顺序与串行一致
        cases.extend(p["cases"])
        timings.extend(p["timings"])
        llm_elapsed += p["llm_elapsed"]
        if p["file"]:
            files.append(p["file"])
        if p["end_reason"] == "error":
            errors += 1
        elif p["end_reason"]:
            end_reason = end_reason or p["end_reason"]
        if p["quality"] is not None:      # 兜底：整批算不出来时至少有一块的数
            quality = p["quality"]
    # 各块的 quality 只能当兜底——它是**单块**的 total/clean，直接返回会让
    # 页面报「12/12 条合规」而交付文件里有 96 条。合并后用整批重算一遍，
    # 顺带把跨块的 T-xx 重号也检出来（单块内看不到）。
    if total > 1:
        try:
            from core.generator.quality_check import check_batch
            quality = check_batch(cases)
        except Exception:  # noqa: BLE001  自检是附加信息，不该拖垮生成
            pass
        # 跨块只检编号重号，挡不住整行复制（2026-11-06 实测：写盘给重名补后缀，
        # 产出「X」与「X（模块名）」一对）：合并后按「分组+归一标题」保先删后。
        # 措辞变体的合并不在这里做，取舍见 case_dedup 模块 docstring。
        try:
            from core.generator import case_dedup
            cases, removed = case_dedup.dedup(cases)
            if removed:
                _append_steps(jid, [f"[跨块去重] {case_dedup.summary(cases, removed)}："
                                    + "、".join((r["no"] or "?") + "≡" + (r["by"] or "?")
                                                for r in removed[:8])
                                    + ("…" if len(removed) > 8 else "")])
        except Exception as e:  # noqa: BLE001  去重是增益，坏了交人工审核兜底
            _append_steps(jid, [f"[跨块去重] 跳过：{type(e).__name__}: {e}"])
    _append_steps(jid, [f"[分批生成] 并发完成：墙钟 {wall:.1f}s，"
                        f"各块模型耗时合计 {llm_elapsed:.1f}s（串行下界）"
                        + (f"，{errors} 块失败" if errors else "")])

    path = files[-1] if files else ""
    if path and cases:
        spec.write_workbook(spec.normalize(cases), path, kind,
                            meta={"source_doc": doc, "version": ver,
                                  "project": project,
                                  # 分批合并后的文件也要能做核对：用**完整需求原文**
                                  # （fact_source），不是各块切片拼起来的改动段——
                                  # 双文档模式下基线正文压根不在 chunks 里，拿切片当
                                  # 「出处」会把基线里的真实内容判成臆造（2026-11-03）。
                                  "requirement": fact_source or "\n".join(
                                      c["text"] for c in chunks)})
        # 逐批 os.remove 会触发平台批量删除保护（实测 49 批挂起），改走归档。
        # 排除 path 本身：各块落库共用自动名时 files 里全是同一路径，
        # 若把它也归档，第一个 move 就把刚写好的合并文件搬走（2026-11-22）。
        from core.agents.case_agent import batch_archive
        batch_archive.archive([f for f in files[:-1] if f != path])
    return {"cases": cases, "count": len(cases), "quality": quality,
            "end_reason": "error" if errors == total else end_reason,
            "timings": timings, "llm_elapsed": llm_elapsed, "file": path,
            "batch_wall": round(wall, 1), "batch_workers": workers}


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
