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
    proj = str(box.get("project") or "").strip()
    if proj and proj != DEFAULT_PROJECT:
        meta["project"] = proj
    return meta if (meta["source_doc"] or req or meta.get("project")) else {}
