# -*- coding: utf-8 -*-
"""附加 sheet 的 meta 组装（从 tools_io 拆出，2026-11-03）。

为什么拆：tools_io 顶到 303 行，超过平台 300 行红线。meta 组装只做一件事
（把本次生成的上下文拼成写盘用的 meta），与工具实现无关，单独成文件刚好。

meta 里三个字段各有用途：
- source_doc / version：写进「说明与覆盖自检」的「依据文档」行；
- requirement：设计方法核对与事实核对都要拿它当输入（需求原文）；
- project：事实核对靠它加载侦察快照，判断控件是否真在页面上。
"""

from __future__ import annotations

from core.agents.case_agent.tools_context import DEFAULT_PROJECT, ctx_box

__all__ = ["meta", "fact_text"]


def fact_text(fallback: str = "") -> str:
    """核对类判据要用的**完整需求原文**：fact_source 优先、片段兜底。

    双文档/分批模式下 ctx.requirement 只是切给模型的那一片。拿它当「出处」
    核对事实，片段外的真实内容（基线里写明的阈值、提示文案）会被判成
    「PRD 未定义」，凭空多出产品答不上来的追问（2026-11-13 同一批 197 条
    用例实测：片段 75 条追问 → 全集 34 条）。补全用例仍用片段（作用域=
    变更段），本函数只管核对，不进提示词、不改补全范围。
    """
    box = ctx_box()
    return str(box.get("fact_source") or "").strip() or str(fallback or "")


def rag_status(project: str, requirement: str = "") -> str:
    """本次生成的真实检索状态（供所有会重写工作簿的写盘点复用）。

    补全矩阵（web/case_supplement.py）会整本重写交付 sheet，它自带一份 meta；
    只在原来那处算检索，后写的那次就把「命中 N 篇」覆盖回「未执行」
    （2026-12-14 评审 C 三次定位的实际原因）。
    """
    try:
        from core import rag as _rag
        p = str(project or "").strip()
        q = str(requirement or "").replace("\n", " ")[:120].strip()
        if not (p and q):
            return "KB 命中 0 条（原因：本次生成无可检索的需求正文）" if p else ""
        hits = _rag.search(p, q, k=3) or []
        if hits:
            return "KB 命中 %d 条：%s" % (len(hits), "、".join(
                str((h or {}).get("title") or "")[:20] for h in hits[:3]))
        return "KB 命中 0 条（原因：本次需求与知识库无交集）"
    except Exception as e:  # noqa: BLE001  检索只是留痕，不该影响落库
        return f"KB 命中 0 条（原因：检索失败 {type(e).__name__}）"


def meta() -> dict:
    """附加 sheet 的 meta：文档名拿到才写（避免填成空串）；requirement 供核对。

    requirement **优先用完整需求原文**（fact_source）：分批/双文档模式下 ctx 里的
    requirement 只是切给模型的那一片，拿它当「出处」核对事实，片段外的真实内容
    全被判成臆造。fact_source 只用于核对，不进提示词。没传则退回片段，行为不变。
    """
    box = ctx_box()
    meta = {"source_doc": box.get("doc") or "", "version": box.get("ver") or ""}
    req = fact_text(str(box.get("requirement") or ""))
    meta.update({"requirement": req} if req else {})
    # project：事实核对维要靠它加载侦察快照（控件是否真在页面上）。
    # 没有它，控件核对只能查需求原文，看不到环境事实。
    # scope_keys：本次勾选的章节号。自检页的「需求点账本/规则台账」要靠它把
    # 分母限定在同一次生成范围，否则台账按全量原文抽点、缺口统计按章节抽点，
    # 同一页两个分母（2026-12-14 实测 151 vs 90，产物被误判 reject）。
    keys = [str(k) for k in (box.get("scope_keys") or []) if str(k).strip()]
    if keys:
        meta["scope_keys"] = keys
    # RAG 检索状态：生成路径此前从没真调过检索，文档信息页永远写「未执行」，
    # 库修好了也没进闭环（2026-12-14 评审指出）。这里按本次生成需求做一次实测
    # 检索，命中/未命中都如实落到文档信息页；异常不外抛，不让检索坏了挡写盘。
    try:
        from core import rag as _rag
        _p = str(box.get("project") or "").strip()
        # 查询词取「核对用完整原文」优先；分批/后台线程里 box 可能没登记 requirement，
        # 再退回勾选章节正文——无论哪条路，都要给出一个真查询词，
        # 否则文档信息页又会退回「未执行」这种含糊话（2026-12-14 评审 C）。
        _q = fact_text(str(box.get("requirement") or "")).replace("\n", " ")[:120].strip()
        if not _q and _p:
            try:
                from core.generator.chapter_scope import scoped_requirement
                _q = scoped_requirement(
                    _p, [str(k) for k in (box.get("scope_keys") or [])]
                ).replace("\n", " ")[:120].strip()
            except Exception:  # noqa: BLE001  取不到章节正文就退到「未命中」
                _q = ""
        if _q and _p:
            _hits = _rag.search(_p, _q, k=3) or []
            meta["rag"] = (f"KB 命中 {len(_hits)} 条：" + "、".join(
                str((h or {}).get("title") or "")[:20] for h in _hits[:3])
                if _hits else "KB 命中 0 条（原因：本次需求与知识库无交集）")
        elif _p:
            meta["rag"] = "KB 命中 0 条（原因：本次生成无可检索的需求正文）"
    except Exception as e:  # noqa: BLE001  检索只是留痕，不该影响落库
        meta["rag"] = f"KB 命中 0 条（原因：检索失败 {type(e).__name__}）"
    if box.get("outline_missing"):
        meta["outline_missing"] = list(box.get("outline_missing") or [])
    # 大纲是否登记过：没登记就是「没出大纲」，不能写成「全覆盖」（空真）。
    # 大纲登记要走跨线程兜底：read_chapter 在工具线程写，这里在写盘线程读
    # （2026-12-14 实测：read_chapter 算得出 6 个 TP，自检页仍写「大纲未登记」）。
    from core.agents.case_agent.write_recover import read_outline
    if read_outline(box):
        meta["outline_registered"] = True
    if box.get("dropped_cases"):
        meta["dropped_cases"] = list(box.get("dropped_cases") or [])
    proj = str(box.get("project") or "").strip()
    if proj and proj != DEFAULT_PROJECT:
        meta["project"] = proj
    return meta if (meta["source_doc"] or req or meta.get("project")) else {}
