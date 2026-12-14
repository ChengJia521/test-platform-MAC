"""写盘 meta 的唯一装配点（2026-12-14 第四轮评审返工 1）。

为什么单独一处：生成链路有 5 处会重写工作簿（落库/交付管线/补全矩阵/分批合并/
自检页重拍），每处都自己拼一份 meta，于是 project/scope_keys/requirement/rag
各写各的——补好的前置被后写的覆盖、RAG 状态被冲回「未执行」、分母来回变
（第三轮实测：同一份稿子 r4f 达标、r4g/r4h 退回）。现在只留一个装配函数：
调用方给什么就用什么，缺的从本次生成上下文（含跨线程兜底）补齐。
"""

from __future__ import annotations

import threading

from core.agents.case_agent.tools_context import ctx_box

__all__ = ["assemble", "prepare", "context_meta"]

# 同一进程里同 (项目, 需求前缀) 只检索一次：5 个写盘点各查一遍会把检索开销翻 5 倍。
_RAG_CACHE: dict[tuple[str, str], str] = {}
_LOCK = threading.Lock()


def _rag(project: str, requirement: str) -> str:
    key = (project, requirement[:60])
    with _LOCK:
        if key in _RAG_CACHE:
            return _RAG_CACHE[key]
    try:
        from core.agents.case_agent.tools_meta import rag_status
        val = rag_status(project, requirement)
    except Exception:  # noqa: BLE001  检索留痕失败不该挡写盘
        val = ""
    with _LOCK:
        _RAG_CACHE.setdefault(key, val)
    return val


def assemble(meta: dict | None) -> dict:
    """把调用方给的 meta 原地补完整（保持同一对象：调用方用它回填 pending_out）。"""
    out = meta if isinstance(meta, dict) else {}
    if not out:
        # 没带 meta 的写盘（导出/测试/临时文件）不沾生成上下文：
        # 上下文是进程级兜底，盲目注入会把上一个任务的项目写进无关文件。
        return out
    box = ctx_box() or {}
    for k, src in (("project", "project"), ("requirement", "requirement"),
                   ("scope_keys", "scope_keys"), ("source_doc", "doc"),
                   ("version", "ver")):
        if not out.get(k) and box.get(src):
            out[k] = box.get(src)
    proj = str(out.get("project") or "").strip()
    if proj:
        out["project"] = proj
        if not out.get("rag"):
            got = _rag(proj, str(out.get("requirement") or ""))
            if got:
                out["rag"] = got
    return out


def prepare(cases: list[dict], meta: dict | None) -> dict:
    """写盘前一步到位：装配 meta + 补前置要素。返回同一个 meta 对象。"""
    out = assemble(meta)
    try:
        from core.agents.case_agent.write_recover import read_outline
        if read_outline(ctx_box() or {}):
            out["outline_registered"] = True
    except Exception:  # noqa: BLE001  大纲标记只是自检页用，取不到不影响写盘
        pass
    try:
        from core.generator.pre_fill import fill_for_meta
        _st = fill_for_meta(cases, out)
        import os
        if os.environ.get("SP_DEBUG_FILL"):
            with open("/tmp/sp_fill3.log", "a", encoding="utf-8") as f:
                f.write("n=%d proj=%r fill=%s req=%r\n" % (
                    len(cases), out.get("project"), _st.get("补全条数"),
                    str(out.get("requirement") or "")[:20]))
    except Exception as e:  # noqa: BLE001  补全是增强，失败不该挡写盘
        import os
        if os.environ.get("SP_DEBUG_FILL"):
            with open("/tmp/sp_fill3.log", "a", encoding="utf-8") as f:
                f.write("EXC %r\n" % (e,))
    return out


def context_meta() -> dict:
    """给不带 meta 的旁路写盘点（augmented 保存/合并补录）用的上下文副本。

    这些点在 web 层，拿不到 graph 的 meta；不传 meta 就等于告诉写盘层
    「这不是生成产物」，前置补全与检索状态全跳过——交付文件被覆盖回无补全版本
    （2026-12-14 第四轮实测：最后一次写盘 fill=4，交付稿里 0 条）。
    """
    from core.agents.case_agent.write_recover import read_outline
    box = ctx_box() or {}
    out: dict = {}
    for k, src in (("project", "project"), ("requirement", "requirement"),
                   ("scope_keys", "scope_keys"), ("source_doc", "doc")):
        if box.get(src):
            out[k] = box.get(src)
    if read_outline(box):
        out["outline_registered"] = True
    return out
