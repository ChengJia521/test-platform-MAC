# -*- coding: utf-8 -*-
"""V3.2 交付必填页 + 检查点编号注册（§1 / §2 / §7）。

依据 `data/standards/v32_export/references/delivery_standard.md`：
- §1 文档信息六项 + 知识库检索摘要
- §2 编号 `{前缀}-{两位序号}`，「在检查点标题或评审表中出现」
- §7 待澄清清单文末汇总

**编号池互斥（2026-11-06 整改）**：F-xx 归核心流程、T-xx 归待澄清清单，
两者都不给用例用。否则 `F-01` 既是流程又是用例、`T-01` 既是问题又是用例，
评审按号反查会指错地方。用例只用 L/D/C/U/X/V/P/N，按标题语言形态分类，
不含业务词；F-xx 由「核心流程配置里的流程标题 ↔ 同名用例」一一钉死。
"""
from __future__ import annotations

import re
from collections import defaultdict

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

_HEADER_FILL = "4472C4"

# §2 前缀表（含义 → 识别用的通用语言形态）。顺序即优先级。
_PREFIX_RULES = (
    ("V", ("边界", "上限", "下限", "越界", "临界", "位数", "留空", "超长", "临界值")),
    ("P", ("未登录", "越权", "权限", "会话过期", "鉴权", "登录页")),
    ("N", ("性能", "并发", "响应时间", "吞吐", "压测")),
    ("X", ("删除", "作废", "移除")),
    ("U", ("编辑", "修改", "更新")),
    ("C", ("新增", "创建", "上传", "导入")),
    ("D", ("详情", "单条", "查看结果", "明细")),
    ("L", ("查询", "列表", "筛选", "搜索", "展示", "加载")),
)
_DEFAULT_PREFIX = "L"


def v32_id_of(case: dict) -> str:
    """定一条用例的前缀字符；F/T 保留给流程与待澄清清单，永不返回。"""
    blob = f"{case.get('用例标题') or ''} {case.get('备注') or ''}"
    for prefix, kws in _PREFIX_RULES:
        if any(k in blob for k in kws):
            return prefix
    return _DEFAULT_PREFIX


def flow_list(project: str) -> list[dict]:
    """核心流程配置 → [{title, module, steps}]；读不到配置返回空列表。"""
    try:
        from core.generator import flow_matrix as _fm
        cfg = _fm.load(project) or {}
    except Exception:  # noqa: BLE001  配置缺失不该让写盘失败
        return []
    out: list[dict] = []
    for mod in (cfg.get("modules") or []):
        keys = mod.get("match") or []
        module = keys[-1] if keys else ""
        for fl in (mod.get("flows") or []):
            out.append({"title": str(fl.get("title") or "").strip(),
                        "module": str(module).strip(),
                        "steps": fl.get("steps") or []})
    return out


def _flow_match(cases: list[dict], flows: list[dict]) -> list[int | None]:
    """与 flows 等长：每条流程对应的用例下标（None = 无同名检查点）。

    按「流程标题精确同名 + 模块一致」认领，不按行序猜；认领过的用例不重复领。
    """
    used: set[int] = set()
    out: list[int | None] = []
    for f in flows:
        t, m = f.get("title") or "", f.get("module") or ""
        hit = None
        if t:
            for j, c in enumerate(cases):
                if j in used or str(c.get("用例标题") or "").strip() != t:
                    continue
                if m and str(c.get("模块") or "").strip() != m:
                    continue
                hit = j
                break
        out.append(hit)
        if hit is not None:
            used.add(hit)
    return out


def flow_case_ids(cases: list[dict], flows: list[dict]) -> list[str]:
    """每条流程的 F-xx（取被认领用例的 V32_ID）；没认领到返回空串。"""
    return ["" if j is None else str(cases[j].get("V32_ID") or "")
            for j in _flow_match(cases, flows)]


def assign_v32_ids(cases: list[dict], project: str = "",
                   flows: list[dict] | None = None) -> dict[str, str]:
    """平台编号 → V3.2 编号；同时在每条用例上写 `V32_ID`。

    F-xx 先按流程顺序钉给同名用例，其余按前缀各自两位连编，全表唯一。
    """
    fl = flow_list(project) if flows is None else flows
    fmap = {j: f"F-{i:02d}" for i, j in enumerate(_flow_match(cases, fl), 1)
            if j is not None}
    seq: dict[str, int] = defaultdict(int)
    out: dict[str, str] = {}
    for j, c in enumerate(cases):
        if j in fmap:
            vid = fmap[j]
        else:
            p = v32_id_of(c)
            seq[p] += 1
            vid = f"{p}-{seq[p]:02d}"
        platform_id = str(c.get("用例编号") or "")
        if platform_id:
            out[platform_id] = vid
        c["V32_ID"] = vid
    return out


def apply_ids_to_workbook(wb, ids: dict[str, str]) -> int:
    """V3.2 交付稿：把模块 sheet 第 1 列换成 V3.2 号，备注留平台号反查。

    平台 10 列模板的 `UI-xxx` 是执行端引用；V3.2 §2 要求检查点用前缀号。
    两者在同一行并存（编号列=V3.2、备注列=平台号、评审表标签列=平台号），
    换号不丢追溯。返回改写行数。
    """
    n = 0
    for ws in wb.worksheets:
        if str(ws.cell(1, 1).value or "").strip() != "用例编号":
            continue
        head = [str(ws.cell(1, c).value or "").strip()
                for c in range(1, ws.max_column + 1)]
        note_col = head.index("备注") + 1 if "备注" in head else 0
        for r in range(2, ws.max_row + 1):
            old = str(ws.cell(r, 1).value or "").strip()
            vid = ids.get(old)
            if not vid:
                continue
            ws.cell(r, 1).value = vid
            if note_col:
                note = str(ws.cell(r, note_col).value or "")
                tag = f"平台编号：{old}"
                # 输入稿的 UI 平台编号已在中间稿写出时挂过；再挂 V32 码尾缀
                # 只会重复污染备注，反查锚点以 UI 编号为准
                if (tag not in note
                        and not re.search(r"平台编号：UI-\d{3}", note)):
                    ws.cell(r, note_col).value = (note + "；" if note else "") + tag
            n += 1
    return n


def new_pending(pending: list[dict], question: str, ref: str) -> str:
    """按现有最大编号续编：清单合并过、编号跳号时也不能撞上已有的 T-xx。"""
    nums = [int(m.group(1)) for it in pending
            if (m := re.match(r"T-(\d+)", str(it.get("id") or "")))]
    tid = f"T-{(max(nums) + 1 if nums else 1):02d}"
    pending.append({"id": tid, "question": question, "ref": ref})
    return tid


def menu_tids(cases: list[dict], pending: list[dict],
              project: str = "", product: str = "") -> dict[str, str]:
    """页面菜单查不到出处的模块：先清洗脏值、回填真机菜单树，再登记 T-xx。

    菜单树是 BSK/ego 采集的真实侧栏（`data/kb/selectors/<项目>/*_menu_tree.json`）：
    真机有这页就不该再问产品要路径。没采集过的项目行为与改造前一致（全登记）。
    """
    from core.ui import menu_tree
    return menu_tree.pending_for_missing(
        cases, project, pending,
        lambda q, r: new_pending(pending, q, r), product)


def _style(ws, cols: tuple[str, ...], widths: dict[str, int] | None = None) -> None:
    """§3.6 样式：微软雅黑 / 表头 4472C4 白字加粗 / 列宽 / 冻结首行。"""
    head_font = Font(name="微软雅黑", size=11, bold=True, color="FFFFFF")
    head_fill = PatternFill(fill_type="solid", fgColor=_HEADER_FILL)
    body_font = Font(name="微软雅黑", size=10, color="000000")
    for i, col in enumerate(cols, 1):
        cell = ws.cell(1, i, col)
        cell.font, cell.fill = head_font, head_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = (widths or {}).get(col, 24)
    for row in ws.iter_rows(min_row=2, max_col=len(cols)):
        for cell in row:
            cell.font = body_font
            cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    ws.freeze_panes = "A2"


def _sheet_doc_info(wb, meta: dict, pending_count: int) -> None:
    """§1 六项全填；值来自生成上下文，缺的写「未登记」不编造。"""
    project = str(meta.get("project") or "未登记")
    doc = str(meta.get("source_doc") or meta.get("doc") or "未登记")
    ver = str(meta.get("version") or meta.get("ver") or "未标注")
    model = str(meta.get("model") or "未登记")
    # 优先用生成时真实检索结果（tools_meta.meta 写入的 meta["rag"] 是人读的一句话）；
    # 没有这行才退回计数口径，两者都没有就写未执行——不拿固定话术冒充检索结论。
    rag = meta.get("rag_hits")
    rag_text = str(meta.get("rag") or "").strip()
    if not rag_text:
        rag_text = (f"有命中 {int(rag)} 条" if isinstance(rag, int) and rag > 0
                    else "未执行检索（本次生成未调用知识库）")
    scope = str(meta.get("test_scope") or "").strip()
    if not scope:
        change = int(meta.get("change_modules") or 0)
        base = int(meta.get("baseline_modules") or 0)
        scope = (f"变更段 {change} 个模块全量设计；基线 {base} 个模块仅作背景、不为它全量设计"
                 if change or base else "按需求变更段设计用例，基线章节仅作背景")
    rows = [
        ("依据需求", f"{doc}（版本：{ver}；项目：{project}）"),
        ("生成版本", f"skills V3.2 · {model} · 平台 10 列 xlsx 载体"),
        ("RAG 检索", rag_text),
        ("测试范围", scope),
        ("结构说明", str(meta.get("structure_note") or "按需求章节树逐级映射（结构映射页），2~4 级层级不合并、不拆分、不重命名")),
        ("待澄清汇总", f"{pending_count} 问（逐条见「待澄清清单」页 T-xx，正文对应位置引用同一编号）"),
    ]
    ws = wb.create_sheet("文档信息")
    cols = ("项目", "内容")
    for r, (k, v) in enumerate(rows, 2):
        ws.cell(r, 1, k)
        ws.cell(r, 2, v)
    _style(ws, cols, {"项目": 20, "内容": 96})


def _sheet_kb(wb, meta: dict) -> None:
    """§1 知识库检索摘要：Step 0a 输出；无命中也明写，不留空。"""
    raw = meta.get("kb_summary") or []
    rows = []
    if isinstance(raw, (list, tuple)):
        for item in raw:
            if isinstance(item, dict):
                rows.append([str(item.get("kind") or "知识库"),
                             str(item.get("title") or ""),
                             str(item.get("source") or "未登记")])
            else:
                rows.append(["知识库", str(item), "未登记"])
    if not rows:
        rows = [["无命中", "本次检索未命中可复用条目；用例全部按需求原文与页面证据生成",
                 "需求原文 / 页面侦察快照"]]
    ws = wb.create_sheet("知识库检索摘要")
    cols = ("类型", "摘要", "来源")
    for r, row in enumerate(rows, 2):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
    _style(ws, cols, {"类型": 18, "摘要": 84, "来源": 34})


def _sheet_pending(wb, pending: list[dict]) -> None:
    """§7 文末汇总：清单已编好 T-xx，这里只落盘，不重新编号。"""
    ws = wb.create_sheet("待澄清清单")
    cols = ("编号", "待确认问题", "关联用例")
    if not pending:
        ws.cell(2, 1, "—")
        ws.cell(2, 2, "本次生成未发现需要产品确认的缺输入信息")
        ws.cell(2, 3, "—")
    else:
        for r, it in enumerate(pending, 2):
            ws.cell(r, 1, str(it.get("id") or ""))
            ws.cell(r, 2, str(it.get("question") or ""))
            ws.cell(r, 3, str(it.get("ref") or ""))
    _style(ws, cols, {"编号": 10, "待确认问题": 72, "关联用例": 60})


def patch_selfcheck(ws, v32: bool) -> None:
    """V3.2 交付稿的自检页改口径：编号体系、清单出处两处与默认稿不同。"""
    if not v32:
        return
    for r in range(2, ws.max_row + 1):
        k = str(ws.cell(r, 1).value or "")
        if k == "格式说明":
            ws.cell(r, 2,
                    "10 列固定（列序不变）；用例编号按 V3.2 §2 前缀体系"
                    "（F/L/D/C/U/X/V/P/N/T/R + 两位序号）全局唯一连编；"
                    "F-xx 专供核心流程检查点（与「核心流程」页同号），"
                    "T-xx 专供待澄清清单，两类号不与普通检查点混编；"
                    "备注列保留平台编号供执行端反查。优先级 P0/P1/P2；"
                    "步骤以「1、」编号；预期与步骤一一对应。")
        elif k == "待澄清收敛":
            txt = str(ws.cell(r, 2).value or "")
            ws.cell(r, 2, txt.replace("明细见追问文档",
                                      "逐条见本文件「待澄清清单」页 T-xx"))


def build_delivery(wb, cases: list[dict], meta: dict,
                   pending: list[dict], ids: dict[str, str] | None = None) -> dict[str, str]:
    """追加 §1/§7 三个必填页；ids 由 build_all 传入，避免二次编号。"""
    if ids is None:
        ids = assign_v32_ids(cases, str((meta or {}).get("project") or ""))
    _sheet_doc_info(wb, meta or {}, len(pending))
    _sheet_kb(wb, meta or {})
    _sheet_pending(wb, pending)
    return ids


__all__ = ["assign_v32_ids", "v32_id_of", "flow_list", "flow_case_ids",
           "apply_ids_to_workbook", "new_pending", "menu_tids",
           "patch_selfcheck", "style", "build_delivery"]


# 给结构页复用同一个样式实现（放在 __all__ 之后是不改名字的转发）。
style = _style
