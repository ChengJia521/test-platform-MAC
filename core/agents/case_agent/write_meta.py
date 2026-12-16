"""写盘 meta 的唯一装配点（2026-12-14 第四轮评审返工 1）。

为什么单独一处：生成链路有 5 处会重写工作簿（落库/交付管线/补全矩阵/分批合并/
自检页重拍），每处都自己拼一份 meta，于是 project/scope_keys/requirement/rag
各写各的——补好的前置被后写的覆盖、RAG 状态被冲回「未执行」、分母来回变
（第三轮实测：同一份稿子 r4f 达标、r4g/r4h 退回）。现在只留一个装配函数：
调用方给什么就用什么，缺的从本次生成上下文（含跨线程兜底）补齐。
"""

from __future__ import annotations

import logging
import re
import threading

from core.agents.case_agent.tools_context import ctx_box

__all__ = ["assemble", "prepare", "context_meta", "save_delivery"]

log = logging.getLogger("case_agent_tools")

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


# 章节标题前缀里的章节号（「4.2.8 （8）权限矩阵」→ 4.2.8）。
_CHAPTER = re.compile(r"^\s*(?:【\s*)?(\d+(?:\.\d+)+)")
_HEAD_NUM = re.compile(r"(?<![\d.])(\d+(?:\.\d+)+)(?![\d.])")


def _scoped(requirement: str, keys: list[str]) -> str:
    """按本次勾选章节裁剪需求，只留范围内章节（含子章节）贡献专项场景。

    不裁剪时 scope_keys 形同虚设：只勾 4.2.8 也会把 5.1 的依赖场景补进来
    （2026-12-15 复现）。章节号从章节标题前缀里取，取不到标题的段落直接丢，
    不再用关键词把范围外章节重新带回。
    """
    from core.generator import sections as _sec

    raw = str(requirement or "")
    found = _sec.marks(raw)
    if not found:
        return ""
    deepest = max(d for _p, d, _t, _e in found)
    cut = [m for m in found if m[1] == deepest]
    if len(cut) < 2:
        cut = found
    out: list[str] = []
    for mark, (title, body) in zip(cut, _sec.split(raw)):
        # 平台 compose / 编号标题的标题文本不含章节号，必须从原始标题行取。
        header = raw[mark[0]:mark[3]].strip()
        m = _HEAD_NUM.search(header) or _CHAPTER.match(title)
        num = m.group(1) if m else ""
        if num and any(num == str(k) or num.startswith(str(k) + ".") for k in keys):
            out.append(f"{header}\n{body}")
    return "\n\n".join(out)


def prepare(cases: list[dict], meta: dict | None) -> dict:
    """写盘前一步到位：装配 meta + 补前置要素。返回同一个 meta 对象。"""
    out = assemble(meta)
    try:
        from core.agents.case_agent.write_recover import read_outline
        _ids = read_outline(ctx_box() or {})
        if _ids:
            out["outline_registered"] = True
            out.setdefault("outline_total", len(_ids))
            try:
                from core.agents.case_agent.tools_io import coverage_missing
                out.setdefault("outline_missing", coverage_missing(cases))
            except Exception:  # noqa: BLE001  取不到缺项就只报总数
                pass
    except Exception:  # noqa: BLE001  大纲标记只是自检页用，取不到不影响写盘
        pass
    try:
        # 本次章节生成时补权限/依赖/幂等专项场景：模型没写就由确定性层补齐，
        # 自检场景行才能同时反映 PRD 要求与实际条数（全量基线不补，避免跨章虚增）。
        from core.generator import special_matrix as _sm
        _req = str(out.get("requirement") or "")
        _keys = [str(k) for k in (out.get("scope_keys") or []) if str(k).strip()]
        if _keys and _req.strip():
            _extra, _ = _sm.supplement(_scoped(_req, _keys), cases)
            if _extra:
                from core.generator.special_source import ensure_tags
                cases.extend(ensure_tags(_extra))
    except Exception as e:  # noqa: BLE001  专项补全是增强，失败不该挡写盘
        out.setdefault("prepare_errors", []).append(
            f"special_matrix.supplement: {type(e).__name__}: {e}")
        log.warning("专项补全失败：%s: %s", type(e).__name__, e)
    try:
        from core.generator.pre_fill import fill_for_meta
        fill_for_meta(cases, out)
    except Exception:  # noqa: BLE001  补全是增强，失败不该挡写盘
        pass
    try:
        from core.generator import exec_blocked as _eb
        _eb.strip_legacy(cases)
        out["readiness"] = _eb.readiness(
            cases, str(out.get("project") or ""),
            str(out.get("requirement") or ""))
    except Exception:  # noqa: BLE001  执行就绪标注是增强，失败不该挡写盘
        pass
    try:
        _req_map(cases, out)
    except Exception:  # noqa: BLE001  溯源映射是增强，失败不该挡写盘
        pass
    return out


def _req_map(cases: list[dict], meta: dict) -> None:
    """写盘前把每条用例的 req_id 对齐 PRD 需求点，并记下需求点原文给追溯页。

    PRD 原子点（REQ-x）在生成时不一定随模型带出来，落盘 10 列又不放 req_id 列，
    核查「这条规则有没有用例」只能靠关键词猜。这里按本次范围的需求文本现算需求点，
    缺/非法 req_id 用 traceability.ensure_req_ids 按正文相似度回填（模型给的合法 id 保留），
    映射写入 xlsx 的「需求追溯映射」页（用例号↔REQ），台账自动核验直接消费它。
    """
    from core.generator import traceability

    proj = str(meta.get("project") or "").strip()
    req = str(meta.get("requirement") or "").strip()
    if not req and proj:
        from core.generator import chapter_scope
        keys = [str(k) for k in (meta.get("scope_keys") or []) if str(k).strip()]
        if keys:
            req = chapter_scope.scoped_requirement(proj, keys)
    if not req or not cases:
        return
    pts = traceability.extract_points(req, tag_chapters=True)
    if not pts:
        return
    stats = traceability.ensure_req_ids(cases, pts)
    meta["req_points"] = {str(p["id"]): str(p.get("text") or "")[:120] for p in pts}
    meta["req_fill"] = stats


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


def save_delivery(wb, path: str, cases: list[dict], meta: dict | None = None) -> dict:
    """交付稿就地写盘唯一出口：存盘前必过 prepare（补全/大纲/判重口径）。

    以前各脚本直接 `wb.save(path)`，写盘前那一步被整条跳过，交付稿退回
    无补全、无大纲状态（第四轮实测：生成器自报 27 条、文件 33 行、补全 0 条）。
    """
    meta = prepare(cases, meta)
    wb.save(path)
    return meta
