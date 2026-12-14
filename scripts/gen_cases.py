#!/usr/bin/env python3
"""从需求文本直接跑用例生成，落库到项目 cases 目录（命令行版「用例生成」）。

为什么复用 `web.case_jobs` 而不是直接调 `case_agent.graph.run`：那条路是「整份
需求一次性喂模型」，实测会撞上游网关的 ~190s 单请求窗口——1.2 万字需求第 2 轮
直接 504，降级模型抢产出，条数掉一半。`case_jobs` 才是平台的正规链路：按小标题
切成 ~1000 字符的块并发生成、合并重写、剔除缺标题条目、跑 P0 体检。CLI 没有理由
再实现一遍，也没理由绕开它。

    # 整份需求
    python scripts/gen_cases.py --prd data/tmp/req.md --project <项目名> [--ver 1022]
    # 只跑勾选的章节（与 web 端勾章节同一套规则，省钱）：先看有哪些章再跑
    python scripts/gen_cases.py --project <项目名> --list-chapters
    python scripts/gen_cases.py --project <项目名> --chapters 3.1.1.4.1,3.1.1.4.2 --dry-run
    python scripts/gen_cases.py --project <项目名> --chapters 3.1.1.4.1,3.1.1.4.2

产出：`data/projects/<项目>/cases/ui/<项目>-UI测试用例-<时间戳>.xlsx`
"""

from __future__ import annotations

import argparse
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# .env 加载：venv 没装 python-dotenv，与 start.py / eval_universality 同一套手写兜底。
# 命令行入口不做这一步，模型调用会以「key_env 未设置」直接抛。
_env_file = os.path.join(ROOT, ".env")
if os.path.exists(_env_file):
    for _ln in open(_env_file, encoding="utf-8", errors="replace"):
        _ln = _ln.strip()
        if _ln and not _ln.startswith("#") and "=" in _ln:
            _k, _v = _ln.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())


def _tail(job: dict, n: int = 12) -> list[str]:
    steps = job.get("steps") or job.get("log") or []
    out = []
    for s in steps[-n:]:
        out.append(str(s)[:240])
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="跑一次用例生成（分批并发，与 web 同链路）")
    ap.add_argument("--prd", default="", help="需求文本（md/txt）；与 --chapters 至少给一个")
    ap.add_argument("--project", required=True)
    ap.add_argument("--ver", default="", help="版本号，写进附加 sheet")
    ap.add_argument("--kind", default="ui")
    ap.add_argument("--chapters", default="",
                    help="只生成这些章节（逗号/顿号分隔章节号，如 3.1.1.4.1,3.1.1.4.2），"
                         "从项目已解析的 prd_baseline_chapters 取正文；与 --prd 二选一")
    ap.add_argument("--background", default="",
                    help="额外作为背景上下文的章节（不生成用例），可与 --chapters 合用")
    ap.add_argument("--no-auto-deps", action="store_true",
                    help="关闭自动依赖扩展（默认把选中章节正文里引用到的章节带为背景）")
    ap.add_argument("--list-chapters", action="store_true", help="列出项目已解析章节后退出")
    ap.add_argument("--from-plan", action="store_true",
                    help="按生成计划跑：覆盖 PRD 全部功能单元（含结构节的归属提示），"
                         "先打印单元数/预估块数/真机缺口，再开始")
    ap.add_argument("--units", default="",
                    help="只跑这些功能单元（逗号分隔，名字可模糊匹配），从生成计划取章节；"
                         "补漏时用它，比手写章节号省心也省钱")
    ap.add_argument("--dry-run", action="store_true",
                    help="只拼需求、打印切块与规模后退出，不调模型（省钱预览）")
    ap.add_argument("--timeout", type=int, default=2400, help="整体等待上限（秒）")
    args = ap.parse_args()

    from core.generator import chapter_scope

    keys_arg: list[str] = []
    plan: dict = {}
    if args.from_plan or args.units or args.list_chapters or args.chapters:
        chapters = chapter_scope.load_chapters(args.project)
        if not chapters:
            from core.generator import input_gaps
            gaps = input_gaps.scan(args.project)
            if args.dry_run:
                # 薄输入是常态，不是错误：dry-run 只做体检，缺什么列什么，退出 0
                print(f"[gen] 项目「{args.project}」缺需求原文，dry-run 按薄输入处理：")
                for g in gaps:
                    print(f"  - {g}")
                print("[gen] 补齐后重跑；也可用 --prd <整份需求> 直接走整份生成。")
                return 0
            print(f"[gen] 项目「{args.project}」没有已解析章节：请先在 web 端上传需求，"
                  f"或改用 --prd 走整份生成。")
            for g in gaps:
                print(f"  - {g}")
            return 2
        if args.list_chapters:
            print(f"[gen] 项目「{args.project}」已解析 {len(chapters)} 章：")
            for k, v in chapters.items():
                print(f"  {k}\t{v.get('title', '')}\t{len(v.get('text', ''))} 字")
            return 0
        if args.from_plan or args.units:
            from core.generator import gen_plan
            plan = gen_plan.build(args.project)
            if not plan.get("ok"):
                print("[gen] " + (plan.get("hint") or "无法生成计划"))
                return 2
            print(gen_plan.render(plan))
            if args.units:
                want = [w.strip() for w in args.units.replace("，", ",").split(",") if w.strip()]
                picked = gen_plan.pick_units(plan["units"], want)
                if not picked:
                    print("[gen] --units 没有匹配到任何单元（见上面计划表）")
                    return 2
                keys_arg = [k for u in picked for k in u["keys"]]
                print(f"[gen] 按单元生成：{len(picked)} 个单元 / {len(keys_arg)} 章")
            else:
                keys_arg = [k for k in chapters
                            if not (chapters.get(k) or {}).get("title_only")]
                print(f"[gen] 按计划全覆盖：{len(keys_arg)} 章（含结构节归属提示）")
        else:
            keys_arg = chapter_scope.normalize_keys(args.chapters, chapters)
            if not keys_arg:
                print("[gen] --chapters 里没有合法章节号；先 --list-chapters 看可用章节")
                return 2
        from core.generator import chapter_kind
        keys_arg, _dropped = chapter_kind.filter_keys(keys_arg, chapters)
        if _dropped:
            print(f"[gen] {chapter_kind.describe(_dropped)}", flush=True)
        _summary = chapter_kind.summarize_kept(keys_arg, chapters)
        if _summary:
            print(f"[gen] {_summary}", flush=True)
        _unjudged = chapter_kind.describe_unjudged(chapter_kind.unjudged(keys_arg, chapters))
        if _unjudged:
            print(f"[gen] {_unjudged}", flush=True)
        if not keys_arg:
            print("[gen] 选中章节全被判为非功能章节（文档管理/模板结构），没有可生成的单元")
            return 2
        bg = chapter_scope.normalize_keys(args.background, chapters) if args.background else []
        bg += chapter_scope.load_default_background(args.project)
        # 同功能兄弟子节（字段表/主流程/异常…）只作背景：章节库按子节拆分，
        # 只给「功能描述」时字段与规则全在别的子节里，缺了它们用例只能凭空写。
        _sib = chapter_scope.sibling_sections(keys_arg, chapters)
        bg += [k for k in _sib if k not in bg and k not in keys_arg]
        req = chapter_scope.compose(keys_arg, chapters, extra="", change_text="",
                                    background=bg, with_deps=not args.no_auto_deps)
        print(f"[gen] 章节模式：重点={keys_arg}"
              + (f" 背景={bg}" if bg else "") + f"，需求 {len(req)} 字", flush=True)
    else:
        if not args.prd:
            print("[gen] 需要 --prd <整份需求> 或 --chapters <章节号,...> 之一")
            return 2
        with open(args.prd, encoding="utf-8") as f:
            req = f.read()
        if len(req.strip()) < 50:
            print(f"[gen] 需求文本过短（{len(req.strip())} 字），先确认解析是否成功")
            return 2

    from core.agents.case_agent.prompt import needs_dual_doc
    from core.generator.batch_split import split_units

    # 预览必须和真正生成用同一套切块（case_jobs 走 split_units），否则打印的
    # 数字会误导——2026-12-01 曾把预估 501 当成真实 102 批。
    chunks = split_units(req)
    print(f"[gen] 项目={args.project} 输入={len(req)} 字 "
          f"双文档={needs_dual_doc(req)} 切块={len(chunks)}", flush=True)
    if args.dry_run:
        print(f"[gen] dry-run：按 {len(chunks)} 块、{len(req)} 字估算，未调用模型；"
              f"去掉 --dry-run 即真跑。")
        return 0

    from web import case_jobs, job_store

    # 依据文档名：--prd 传了就用它；走 --from-plan / --chapters 时从平台入库的
    # data/uploads 里按项目名取最新一份——自检表「依据文档」长期写「未记录」，
    # 评审没法据此回原文核对（2026-12-01）。
    doc_name = os.path.basename(args.prd) if args.prd else ""
    if not doc_name:
        try:
            _up = os.path.join(os.path.dirname(os.path.dirname(
                os.path.abspath(__file__))), "data", "uploads")
            _hits = [os.path.join(_up, f) for f in sorted(os.listdir(_up))
                     if args.project in f and f.lower().endswith((".docx", ".md", ".txt"))]
            if _hits:
                doc_name = os.path.basename(max(_hits, key=os.path.getmtime))
        except Exception:  # noqa: BLE001  取不到就不写，不影响生成
            doc_name = ""

    # 勾了章节就把「章节号前缀 → 功能名」带下去：模块列必须由平台给定，
    # 否则每块各自起名，交付稿又会碎成十几个模块。
    _titles = chapter_scope.function_map(keys_arg, chapters) if keys_arg else {}
    # 计划里的 43 个单元自带名字（key=4.4 → 用户个人中心-消息中心），比按章节
    # 反推更全：结构节标题推不出功能名的单元靠它兜住，模块列才不会又碎掉。
    for _u in (plan.get("units") or []):
        _k, _n = str(_u.get("key") or ""), str(_u.get("name") or "")
        if _k and _n:
            _titles[_k] = _n
    if _titles:
        print(f"[gen] 功能名映射：{_titles}", flush=True)
    jid = case_jobs.create(project=args.project, kind=args.kind, requirement=req,
                           keys=keys_arg, unit_titles=_titles,
                           doc=doc_name,
                           ver=args.ver)
    print(f"[gen] job={jid} 已启动", flush=True)

    t0 = time.time()
    seen = 0
    while time.time() - t0 < args.timeout:
        job = job_store.get(jid) or {}
        steps = job.get("steps") or []
        for s in steps[seen:]:
            print("  " + str(s)[:240], flush=True)
        seen = len(steps)
        if job.get("status") in ("done", "error"):
            break
        time.sleep(1.5)
    else:
        print(f"[gen] 等待超时（{args.timeout}s），任务仍在后台")
        return 3

    job = job_store.get(jid) or {}
    for s in (job.get("steps") or [])[seen:]:
        print("  " + str(s)[:240], flush=True)

    dt = time.time() - t0
    if job.get("status") == "error":
        print(f"[gen] 失败 {dt:.1f}s：{job.get('error')}")
        return 1
    q = job.get("quality") or {}
    print(f"[gen] 完成 {dt:.1f}s 用例={job.get('count')} "
          f"结束原因={job.get('end_reason')} 文件={job.get('draft_file')}")
    if q:
        # 生成期带的是**格式自检**（check_batch：total/clean/flagged），不是基准台
        # 的「总分/八维」——两套口径不能共用一个键名去读，否则永远打印 None。
        if "总分" in q:
            print(f"[gen] 质量分={q.get('总分')} 八维={q.get('8维覆盖')} "
                  f"可执行={q.get('可执行性')} 臆造={len(q.get('真臆造') or [])}")
        else:
            bad = q.get("by_rule") or {}
            print(f"[gen] 格式自检={q.get('clean')}/{q.get('total')} 条合规"
                  + (f"，违规规则 {bad}" if bad else "，无违规"))
    _coverage(args.project, job.get("draft_file"))
    return 0 if job.get("count") else 1


def _coverage(project: str, draft_file) -> None:
    """生成完立刻对账一次覆盖：真机功能清单里哪些还没用例。

    零 token（只读菜单树与草稿）。以前没人对账，按章节批量生成时漏掉的功能
    要到评审才被发现——真机 2026-11-11 实测：一个 240 条的批次只覆盖 24 项功能
    里的 3 项，而人工/ego 稿覆盖了 28 个模块。
    """
    if not draft_file:
        return
    try:
        from core.agents.case_agent import spec_io
        from core.ui import menu_coverage
        res = menu_coverage.check(project, spec_io.read_workbook(str(draft_file)))
        print("[gen] 覆盖对账：" + (res.get("hint") or ""))
        if res.get("missing"):
            names = "、".join(n for n, _p in res["missing"][:12])
            more = "等" if len(res["missing"]) > 12 else ""
            print(f"[gen] 未覆盖功能：{names}{more}")
    except Exception as e:                  # noqa: BLE001  对账失败不影响生成本身
        print(f"[gen] 覆盖对账跳过：{type(e).__name__}: {e}")


if __name__ == "__main__":
    raise SystemExit(main())
