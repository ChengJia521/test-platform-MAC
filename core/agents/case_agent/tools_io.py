"""case_agent 的上下文层 + 写盘层（从 tools.py 拆出来，逻辑一行没改）。

拆的理由只有一个：tools.py 超了单文件 300 行的约定，而这两块本身是自洽的——
上下文（本轮落库结果 + 本次生成的项目名/来源文档）和写盘（转调 spec.py 落库 /
导出），跟「解析 PRD / 检索知识库 / 质量门」这些纯读工具没有耦合。

两处注意（改这里必须一起改）：
- `log` 的 logger 名字保持 `case_agent_tools`：页面日志与单测的 caplog 都按这个名字取，
  换个名字 warn 就静默丢了。
- `tools.py` 用 `from .tools_io import ...` 把这里的名字再暴露出去，所以
  `graph.TOOLS`、页面、单测的既有引用路径都不用改。

铁律：模型没传 project 时的兜底（模型传的 > 本次生成上下文 > 「未命名项目」+ warn）
是上一轮补的通用能力，拆文件不许动它一个字符。
"""

from __future__ import annotations

import contextvars
import json
import logging
import os
import re
import threading

from langchain_core.tools import tool

import core.store as store
from core.agents.case_agent import repair as _repair
from core.agents.case_agent import spec
from core.agents.case_agent.tools_context import (  # noqa: F401
    DEFAULT_PROJECT, ctx_box as _ctx_box, pending_box as _pending, state as _state,
)
from core.agents.case_agent.tools_meta import meta as _meta  # noqa: F401

# 工具返回摘要的截断长度（本文件自己的常量，与上下文无关）。
_SNIPPET = 160

log = logging.getLogger("case_agent_tools")

# 每个「生成会话」一份状态（本块落库结果 + 本次生成上下文）。
#
# 为什么用 ContextVar 而不是 threading.local：工具不是在图线程里跑的——
# LangGraph 的 ToolNode 用 `ContextThreadPoolExecutor`（内部 `copy_context().run`）
# 把工具丢到线程池执行。threading.local 的写在池线程里，图线程读不到，
# 表现就是「write_cases 明明返回 count=15，最后合并却是 0 条」（2026-10-31 真实端到端踩到）。
# ContextVar 会被 copy_context 带进池线程，而且这里存的是**同一个可变 dict**（只改内容、
# 不重新赋值），所以「工具线程写 → 图线程读」才通。
# 并发隔离仍然成立：分批用的是普通 ThreadPoolExecutor（不复制上下文），
# 每个块线程首次访问时各自建一份，互不覆盖。
_SESSION: contextvars.ContextVar = contextvars.ContextVar("case_agent_state",
                                                          default=None)
_LOCAL = threading.local()


def current_cases() -> list[dict]:
    """最近一次 write_cases 落库的用例（不清除，供后续工具回读）。"""
    return list(_pending().get("cases", []))


def last_archive() -> str:
    """最近一次落库的文件路径。

    页面审核通过后要覆盖这个文件，否则同一次生成会留下「草稿 + 终版」两个文件，
    用户分不清该用哪个。
    """
    return str(_pending().get("file", "") or "")


def reset_pending() -> None:
    """开始新一轮会话前清掉上一轮的草稿。"""
    box = _pending()
    box.pop("cases", None)
    box.pop("file", None)
    box.pop("kind", None)


def set_context(project: str = "", kind: str = "", doc: str = "",
                ver: str = "", chunk: int = 0, requirement: str = "",
                fact_source: str = "", scope_keys: list | None = None) -> None:
    """登记本次生成的上下文（由 graph.run 在开跑前调用）。

    project/kind 给工具参数兜底；doc/ver 写进附加 sheet 的「依据文档」列（不传
    就是「未记录」，不猜文档名）；chunk 只让各块临时文件名不撞；requirement 供
    自检表核对设计方法，只读不落盘。

    fact_source：**完整需求原文**（双文档 = 基线 + 改动全集）。requirement 在
    分批/双文档模式下是**切给模型看的片段**，拿片段当「出处」核对事实，会把
    片段外的真实内容判成臆造（2026-11-03：改动文档里的「默认填充近24H」被报
    「需求原文没有」）。传空则退回 requirement，行为不变。
    """
    box = _ctx_box()
    box.clear()
    box.update(project=str(project or "").strip(),
               kind=str(kind or "").strip(),
               doc=str(doc or "").strip(), ver=str(ver or "").strip(),
               chunk=int(chunk or 0), requirement=str(requirement or ""),
               fact_source=str(fact_source or "").strip(),
               scope_keys=[str(k) for k in (scope_keys or [])])
    # 分批的块线程不继承 context，靠这份进程级兜底种子才能读到同一份上下文。
    from core.agents.case_agent.tools_context import set_fallback
    set_fallback(box)


def get_context() -> dict:
    return dict(_ctx_box())


_TP_REF = re.compile(r"TP-(?:\d{1,3}|R\d{1,2})")


def coverage_missing(cases: list[dict]) -> list[str]:
    """大纲里没有被任何用例备注点到名的测试点（按原顺序，最多 10 条）。"""
    want = get_outline()
    if not want:
        return []
    hit: set[str] = set()
    for c in cases or []:
        blob = "%s %s" % (c.get("备注") or "", c.get("用例标题") or "")
        hit.update(_TP_REF.findall(blob))
    return [x for x in want if x not in hit]


def set_outline(points: list | None) -> None:
    """登记最近一次 read_chapter 的测试点（TP-xx）。落库时据此点名漏点。

    分工：大纲在 read_chapter 现算（随章节变），这里只暂存最近一份——
    生成是一条章节一条章节读的，模型落库时对照的就是它刚读完那一章的点。
    """
    ids = [str((p or {}).get("id") or "") for p in (points or [])]
    _ctx_box()["outline"] = ids
    # LangGraph 的 ToolNode 在线程池里跑工具，read_chapter 登记的 ContextVar
    # 到 write_cases 那个线程就看不见了（2026-12-14 实测：大纲算得出 6 个 TP，
    # 落库时却报「大纲未登记」）。进程级兜底再存一份，跨线程也能读到。
    # shortcut: 进程内单次生成，两份并发跑不同项目时后者会覆盖前者；
    # 要支持并发多项目，改成按 project 分键。
    from core.agents.case_agent import write_recover
    write_recover.note_outline(ids)


def get_outline() -> list[str]:
    from core.agents.case_agent import write_recover
    return write_recover.read_outline(_ctx_box())


def _resolve_project(given: str, tool_name: str) -> str:
    """写盘用的项目名：模型传的 > 本次生成上下文 > 「未命名项目」。

    模型经常不传 project（工具参数是它自由生成的），不兜底就会全部落到
    「未命名项目」目录里，用户按项目名找不到产物；兜到默认值时留 warn 痕迹。
    """
    name = str(given or "").strip()
    if name and name != DEFAULT_PROJECT:
        return name
    ctx = str(_ctx_box().get("project") or "").strip()
    if ctx and ctx != DEFAULT_PROJECT:
        if name == DEFAULT_PROJECT:
            log.info("%s 收到默认 project=%s，改用本次生成的项目「%s」",
                     tool_name, name, ctx)
        return ctx
    log.warning("%s 未拿到项目名（模型未传：%r，上下文：%r），"
                "已落默认目录「%s」，产物按项目名可能找不到",
                tool_name, given, _ctx_box().get("project"), DEFAULT_PROJECT)
    return DEFAULT_PROJECT


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _short(text, limit: int = _SNIPPET) -> str:
    flat = re.sub(r"\s+", " ", str(text)).strip()
    return flat if len(flat) <= limit else flat[:limit] + "…"


# ---------------------------------------------------------------- 工具 6
@tool
def write_cases(cases_json: str, mode: str = "generate", target_run_id: str = "",
                project: str = "", kind: str = "ui") -> str:
    """把用例落库到平台归档目录，返回文件编号、路径与各 sheet 条数。

    cases_json: JSON 数组字符串。每条须含固定 9 列（用例标题/前置条件/测试步骤/
        预期结果/优先级/备注/页面菜单/测试结果/截图），另加「模块」字段用于分
        sheet（不作为列输出）。第 1 列「用例编号」不需要给——写出时由系统按
        kind 前缀 + 全表行序自动生成（UI-001 / API-001，跨 sheet 连编全表唯一）。
    mode: generate=全新一批；update=与现有草稿合并（按「用例标题」去重，新的覆盖旧的）。
    target_run_id: update 模式下标注要并入的批次，留空则并进当前草稿。
    project / kind: 归档到 data/projects/<project>/cases/<kind>/。project 留空则
        用本次生成的项目名（页面提交时填的那个）。
    """
    try:
        try:
            cases = json.loads(cases_json)
        except json.JSONDecodeError as e:
            return (f"[write_cases 失败] cases_json 不是合法 JSON：{e}。"
                    f"请只输出纯 JSON 数组，不要带 ``` 围栏或额外说明。")
        if isinstance(cases, dict):
            cases = [cases]
        if not cases or not all(isinstance(c, dict) for c in cases):
            return _dump({"ok": False, "error": "cases_json 必须是非空的 JSON 对象数组"})
        if mode not in ("generate", "update"):
            return _dump({"ok": False,
                          "error": f"mode 只支持 generate/update，收到 {mode!r}"})
        # kind 先按上下文兜底再校验：调用方（如降级链）显式传空串表示「沿用本次
        # 生成类型」，先校验会把这种合法调用判成非法。
        kind = kind or _ctx_box().get("kind") or "ui"
        if kind not in store.CASE_KINDS:
            return _dump({"ok": False,
                          "error": f"kind 只支持 {sorted(store.CASE_KINDS)}，收到 {kind!r}"})

        if mode == "update":
            merged = {str(c.get("用例标题", "")): c for c in current_cases()}
            merged.update({str(c.get("用例标题", "")): c for c in cases})
            cases = list(merged.values())

        project = _resolve_project(project, "write_cases")
        normalized = spec.normalize(cases)
        # 落库前先做格式自愈：编号统一（1./1)/（1）→ 1、）、空行剔除、预期能按句
        # 对齐就对齐。自查门禁与写盘都看修好的这份——纯格式问题让模型返修要整批
        # 重写（单轮 30~160s），而这是确定性变换，不该消耗轮次。
        cases = _repair.repair(normalized)
        # 没登记账号的权限类用例标「执行受阻」并让出 P0：跑不了的用例不该占最高档。
        try:
            from core.generator import exec_blocked as _eb
            _eb.mark(cases, project, str(_ctx_box().get("requirement") or ""))
        except Exception:  # noqa: BLE001  标记是增强，失败不该挡落库
            pass
        # 大纲覆盖校验：read_chapter 给了 TP-xx 清单，这里点名没被任何用例覆盖的点。
        # 只报不拦——漏点该让模型自己补（它会拿这条结果再调一次 update），
        # 平台替它编一条用例才是真丢覆盖。
        try:
            unexpanded = coverage_missing(cases)
            _ctx_box()["outline_missing"] = list(unexpanded)
        except Exception:  # noqa: BLE001  校验失败不该挡落库
            unexpanded = []
        fixed = _repair.stats(normalized, cases)
        # 标题为空的行写不进表（也就执行不了）。丢弃数必须回到模型和调用方：
        # 静默丢弃会让「提交 15 条、文件里只有 9 条」这种事故查不出来
        # （2026-10-31 真实端到端丢了 30 条，用户拿到的文件少了三分之一）。
        blank = sum(1 for c in cases if spec.is_blank(c))
        # V3.2 检查点三问硬闸：空壳用例（名词短语标题 / 无可判定预期 / 步骤预期
        # 不齐）落盘前拦下并给清单。update 模式只校验本次提交，不让历史草稿拖住。
        from core.generator.checkpoint_lint import gate as _checkpoint_gate
        blocked = _checkpoint_gate(cases)
        dropped: list[dict] = []
        if blocked:
            # 整批被拦时不许静默丢：能过的先落盘，不过的单条留档并报出来。
            # 以前这里直接 return，一个批次的用例就随 graph 递归上限一起消失，
            # 报告里只剩「条数变少」查不出原因（2026-12-14 评审返工 1）。
            from core.agents.case_agent.write_recover import split_by_gate
            keep, dropped = split_by_gate(cases)
            if not keep:
                _ctx_box()["dropped_cases"] = dropped
                return _dump(blocked)
            cases = keep
            _ctx_box()["dropped_cases"] = dropped
        rec = _archive(cases, project, kind)
        box = _pending()
        box["kind"] = kind
        box["cases"] = cases
        box["file"] = rec.get("file", "")
        res = {"ok": True, "mode": mode, "count": len(cases) - blank,
               "project": project,
               "run_id": rec["name"], "file": rec["file"],
               "sheets": rec["sheets"],
               "target_run_id": target_run_id or None}
        if unexpanded:
            res["未展开测试点"] = (
                f"{len(unexpanded)} 个测试点还没有任何用例覆盖："
                + "、".join(unexpanded[:10])
                + ("…" if len(unexpanded) > 10 else "")
                + "。请为这些点补用例（备注带 TP 编号）后用 mode=\"update\" 重新提交。")
        if fixed.get("修复"):
            res["格式修复"] = (f"{fixed['修复']} 条的步骤/预期已自动对齐"
                              f"（{fixed['对齐前']} → {fixed['对齐后']}/{fixed['总数']}），"
                              f"无需为此返修")
        if blank:
            res["丢弃"] = (f"{blank} 条因缺「用例标题」未落盘。请给这些条目补上"
                           f"「用例标题」（格式「【正向/异常/边界】…」）后用 mode=\"update\" 重新提交；"
                           f"列名必须是中文列名，不要用 title/steps/expected 这类英文键")
        if dropped:
            res["未落盘用例"] = (
                f"{len(dropped)} 条未通过检查点三问，已单条留档不落盘："
                + "、".join(str(d.get("id")) for d in dropped[:8])
                + ("…" if len(dropped) > 8 else "")
                + "。其余已落盘；这些条目改完标题/预期后单独 update 提交即可。")
        res["自查"] = _quick_check(cases, kind)
        return _dump(res)
    except Exception as e:  # noqa: BLE001
        return f"[write_cases 失败] {type(e).__name__}: {e}"


def _quick_check(cases: list[dict], kind: str) -> dict:
    """内联自查（延迟 import：tools_gate 反向依赖本模块，模块级 import 会成环）。"""
    try:
        from core.agents.case_agent.tools_gate import quick_check
        return quick_check(cases, kind)
    except Exception as e:  # noqa: BLE001  自查失败不许影响落库
        return {"pass": None, "error": f"{type(e).__name__}: {e}"}



def _archive(cases: list[dict], project: str, kind: str) -> dict:
    """按标准格式写出 xlsx 后交给 store 归档（目录结构与存量数据不变）。"""
    exports = os.path.join(store.DATA, "exports")
    os.makedirs(exports, exist_ok=True)
    tmp = os.path.join(exports, f"_tmp_{store.new_run_id('case')}.xlsx")
    # save_case_file 会把 exports 里的临时文件复制进归档目录，并删掉临时文件。
    # meta 带来源文档名/版本，附加 sheet 的「依据文档」才不会永远写「未记录」。
    # project 单独塞：P0 阈值这类质量配置是按项目配的，能不能读到全看这条。
    # 前置里的「未登记」要用项目环境档案口径补上：以前只有 delivery_pipeline
    # 那条路会补，CLI/Agent 直写这条路一直是「未登记」，审计 D 永远 0/2
    # （2026-12-14 评审 B 的可见症状）。
    try:
        from core.generator import pre_fill as _pf
        _pf.fill(cases, project, str(_ctx_box().get("requirement") or ""))   # 缺哪项补哪项（账号/数据/环境/入口），档案没写的不编
    except Exception:  # noqa: BLE001  补全是增强，失败不该挡落库
        pass
    try:
        from core.agents.case_agent.delivery_fixes import fix_preconditions
        from core.agents.case_agent.delivery_pipeline import (
            DEFAULT_ENV, _env_note_from_profile)
        fix_preconditions(cases, _env_note_from_profile(project) or DEFAULT_ENV)
    except Exception:  # noqa: BLE001  补不上就用原文，不挡落库
        pass
    from core.agents.case_agent.write_recover import ensure_outline
    ensure_outline(project, list((_ctx_box().get("scope_keys") or [])))
    meta = _meta()
    meta["project"] = project
    # 后台/写盘线程里 box 可能没登记 project，_meta() 就不会算检索，文档信息页
    # 退回「未执行」。这里用已知 project 兜一次，状态永远出自同一次实测检索。
    if not meta.get("rag"):
        try:
            from core.agents.case_agent.tools_meta import rag_status
            _r = rag_status(project, str(meta.get("requirement") or ""))
            if _r:
                meta["rag"] = _r
        except Exception:  # noqa: BLE001  检索留痕失败不该挡落库
            pass
    sheets = spec.write_workbook(cases, tmp, kind, meta=meta)
    rec = store.save_case_file(project, tmp, kind,
                               dest_path=str(_pending().get("file") or ""))
    rec["sheets"] = sheets
    return rec


# ---------------------------------------------------------------- 工具 7
@tool
def export_cases(fmt: str = "xlsx", project: str = "",
                 case_set_json: str = "", kind: str = "") -> str:
    """按标准 10 列导出交付文件（xlsx / docx / md）。

    仅在用户明确要文件时才调用。case_set_json 留空则用最近一次写入的用例。
    xlsx 与落库同一套格式：一模块一 sheet、标准 10 列、微软雅黑样式。
    kind 决定用例编号前缀（ui→UI、api→API）；留空沿用本次 write_cases 的类型。
    project 留空则用本次生成的项目名（与 write_cases 同一兜底规则）。
    """
    try:
        raw = case_set_json.strip() if case_set_json else ""
        cases = json.loads(raw) if raw else current_cases()
        if isinstance(cases, dict):
            cases = [cases]
        if not cases:
            return _dump({"ok": False, "error": "没有可导出的用例，请先调用 write_cases"})
        cases = spec.normalize(cases)
        project = _resolve_project(project, "export_cases")
        id_kind = kind or _pending().get("kind") or "ui"

        if fmt == "docx":
            path = os.path.join(store.DATA, "exports",
                                f"【{store.safe_name(project)}】-测试用例-{store.today()}.docx")
            spec.to_docx(cases, project, path, id_kind)
            return _dump({"ok": True, "fmt": "docx", "count": len(cases), "file": path})

        if fmt in ("md", "markdown"):
            path = os.path.join(store.DATA, "exports",
                                f"【{store.safe_name(project)}】-测试用例-{store.today()}.md")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(spec.to_markdown(cases, id_kind))
            return _dump({"ok": True, "fmt": "md", "count": len(cases), "file": path})

        path = os.path.join(store.DATA, "exports",
                            f"【{store.safe_name(project)}】-测试用例-{store.today()}.xlsx")
        sheets = spec.write_workbook(cases, path, id_kind, meta=_meta())
        return _dump({"ok": True, "fmt": "xlsx", "count": len(cases),
                      "sheets": sheets, "file": path})
    except Exception as e:  # noqa: BLE001
        return f"[export_cases 失败] {type(e).__name__}: {e}"
