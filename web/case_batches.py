"""分批并发生成：切块结果跑 N 路，合并 / 跨块去重 / 落盘重写。

从 `case_jobs` 拆出来（那个文件 400 行上限，2026-12-03 被判红）。拆的边界是
「不碰调度与任务表」：这里只做「一堆块怎么并成一份稿」，任务状态仍由
`case_jobs._work` 写。

并发为什么安全：每块的落库结果与上下文都放在线程局部（`tools_io`），各块写
自己的临时 xlsx，互不覆盖；合并只在所有块返回后进行。
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

from web.job_store import _append_steps


def run_batches(jid: str, chunks: list[dict], project: str, kind: str,
                 doc: str, ver: str, diff: str = "",
                 fact_source: str = "", scope_keys: list | None = None) -> dict:
    """分批并发生成，全部完成后按原逻辑合并重写。

    并发为什么安全：每块的落库结果与上下文都放在线程局部（`tools_io`），
    各块写自己的临时 xlsx，互不覆盖；合并只在所有块返回后进行。
    合并口径与串行版完全一致：按块序拼 cases → 统一 normalize → 重写最后一份，
    其余临时文件删掉，避免归档目录留一堆半成品。

    diff 每块都给：变更面属于整份需求的实现侧上下文，不按章节切分；
    文本预算仅 ~700 字符，N 块的重复注入成本可接受。
    """
    from core.agents.case_agent import graph, spec

    # 并发度与切块提示语仍在 case_jobs（页面可调），函数内导入避免循环引用。
    from web.case_jobs import _batch_hint, batch_workers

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
                             scope_keys=scope_keys,
                             on_step=lambda entries, w=where: _append_steps(
                                 jid, [f"{w} {e}" for e in entries]))
        except Exception as e:  # noqa: BLE001  单块失败不拖垮其他块
            _append_steps(jid, [f"{where} 失败：{type(e).__name__}: {e}"])
            # 失败前可能已经把一部分写进草稿（write_cases 成功后才炸的轮次）：
            # 那时 block 里有该单元的真实条数，却因为异常把 cases 清空，
            # 自检页一边写「2of2 未产出」一边文件里有这些用例（第一轮遗留）。
            # 有草稿就按「部分产出」交出去，条数与文件才对得上。
            try:
                from core.agents.case_agent import tools_io as _tio
                got = _tio.current_cases()
                got_file = str((_tio.pending_box() or {}).get("file") or "")
            except Exception:  # noqa: BLE001  取不到就当真空
                got, got_file = [], ""
            if got:
                _append_steps(jid, [f"{where} 失败前已落库 {len(got)} 条，按部分产出合并"])
                return {"chunk": i, "cases": got, "file": got_file, "timings": [],
                        "llm_elapsed": 0.0, "end_reason": "partial", "quality": None,
                        "unit": u["unit"], "part": u["part"], "parts": u["parts"],
                        "force_used": False}
            return {"chunk": i, "cases": [], "file": "", "timings": [],
                    "llm_elapsed": 0.0, "end_reason": "error", "quality": None,
                    "unit": u["unit"], "part": u["part"], "parts": u["parts"],
                    "force_used": False}
        _append_steps(jid, [f"{where} 完成 {part.get('count', 0)} 条"
                            f"（模型 {float(part.get('llm_elapsed') or 0):.1f}s）"])
        return {"chunk": i, "cases": part.get("cases") or [],
                "file": part.get("file") or "", "timings": part.get("timings") or [],
                "llm_elapsed": float(part.get("llm_elapsed") or 0),
                "end_reason": part.get("end_reason") or "", "quality": part.get("quality"),
                "unit": u["unit"], "part": u["part"], "parts": u["parts"],
                "force_used": bool(part.get("force_used"))}

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        parts = list(ex.map(_one, range(1, total + 1)))
    wall = time.time() - t0
    forced = sum(1 for p in parts if p.get("force_used"))
    if forced:
        _append_steps(jid, [f"[兜底轮] {forced}/{total} 块是「轮次用尽仍未落库、"
                            "叫停检索后重写」才产出的——兜底率高说明模型一直在读不写，"
                            "需回到工作流程指令看"])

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
    # 部分失败：异常块与「成功但 0 条」块都算没产出（2026-12-03 评审）。此前只留一行
    # 日志，用户不看日志就拿到少模块的稿子、页面还报「生成完成」。全部块失败才走
    # 上面的 end_reason=error，其余交给调用方判 status=partial。
    missing = [{"unit": p.get("unit") or "", "part": p.get("part"),
                "parts": p.get("parts"), "why": "失败" if p["end_reason"] == "error"
                else "未产出 0 条"}
               for p in parts if p["end_reason"] == "error" or not p["cases"]]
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
                                      c["text"] for c in chunks),
                                  # 兜底轮记账进自检页：模型空转不是用例问题，
                                  # 但要让人打开文件就看得到（评审/维护者）。
                                  "blocks": total, "forced_blocks": forced,
                                  # 未生成单元要随文件一起落，自检页与判定都读这一份：
                                  # 以前只在 web 层返回体里带，文件里没有该行，
                                  # 于是判定说 conditional、页面看不到缺哪个单元。
                                  "missing_units": missing,
                                  "scope_keys": scope_keys or []})
        # 逐批 os.remove 会触发平台批量删除保护（实测 49 批挂起），改走归档。
        # 排除 path 本身：各块落库共用自动名时 files 里全是同一路径，
        # 若把它也归档，第一个 move 就把刚写好的合并文件搬走（2026-11-22）。
        from core.agents.case_agent import batch_archive
        batch_archive.archive([f for f in files[:-1] if f != path])
    return {"cases": cases, "count": len(cases), "quality": quality,
            "end_reason": "error" if errors == total else end_reason,
            "timings": timings, "llm_elapsed": llm_elapsed, "file": path,
            "batch_wall": round(wall, 1), "batch_workers": workers,
            "missing_units": missing, "forced_blocks": forced,
            "blocks": total}
