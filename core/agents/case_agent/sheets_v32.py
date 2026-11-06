# -*- coding: utf-8 -*-
"""V3.2 交付骨架补全：5 个结构性 sheet（2026-11-06）。

mac 复审 -14 时指出的「V3.2 七项检查」里，平台缺的 5 个结构页：
① 核心流程（F-xx 树，Step 2）② 通用覆盖矩阵 A~I ③ 用例评审表（类型/标签列）
④ 需求追溯表（段落 → 编号）⑤ 页面菜单层级（模块 > 页面）。

全部按本次生成结果**动态填充**，不写死项目名/模块名/章节号；列名刻意不含
「用例标题」四字（那是「是不是用例表」的唯一判据，带上会被读成用例、污染统计）。
读取侧（read_workbook / _count_cases / ui extract / api cases）按 EXTRA_SHEETS 跳过，
不会把这些页算进用例数。

数据来源（全部真实，不臆造用例）：
- 核心流程：项目 flows.json（与 flow_matrix 同源）。
- 覆盖矩阵 / 追溯表 / 菜单层级 / 评审表：落盘用例集 + 需求原文 + 落盘编号。
"""

from __future__ import annotations

from collections import defaultdict

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

_HEADER_FILL = "4472C4"

# 覆盖矩阵维度（与 sheets_selfcheck.DIM_ROWS 同口径，但展开成 V3.2 矩阵表形态）。
# 维度 → (标题, 触发/覆盖关键词)。判定只看用例实际内容，不采信声明。
_MATRIX_DIMS = (
    ("A", "数据输入与校验", ("必填", "唯一", "重复", "枚举", "越界", "负数",
                          "非数字", "长度", "超长", "字符", "格式", "日期", "数值", "为空")),
    ("B", "列表与查询", ("查询", "列表", "筛选", "重置", "分页", "排序", "搜索", "默认加载")),
    ("C", "鉴权与角色", ("未登录", "登录", "权限", "角色", "会话", "越权", "鉴权")),
    ("D", "资源标识", ("详情", "查看", "编辑", "回显", "删除", "引用")),
    ("E", "时间与状态", ("启用", "停用", "有效期", "生效", "失效", "状态")),
    ("F", "重复与一致性", ("连续点击", "重复提交", "幂等", "二次提交", "重复行", "连续两次")),
    ("G", "错误与可用性", ("提示", "错误", "导入失败", "空结果", "无数据", "报错", "拦截")),
)
_NFR_KWS = ("性能", "并发", "响应时间", "sla", "吞吐", "压测")


def _style(ws, cols: tuple[str, ...], widths: dict[str, int] | None = None) -> None:
    """§3.6 样式：微软雅黑、表头 4472C4 白字加粗、列宽、冻结首行。"""
    head_font = Font(name="微软雅黑", size=11, bold=True, color="FFFFFF")
    head_fill = PatternFill(fill_type="solid", fgColor=_HEADER_FILL)
    body_font = Font(name="微软雅黑", size=10, color="000000")
    for i, col in enumerate(cols, 1):
        cell = ws.cell(1, i, col)
        cell.font, cell.fill = head_font, head_fill
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = (widths or {}).get(col, 22)
    for row in ws.iter_rows(min_row=2, max_col=len(cols)):
        for cell in row:
            cell.font = body_font
            cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    ws.freeze_panes = "A2"


def _blob(case: dict) -> str:
    return " ".join(str(case.get(k) or "") for k in
                   ("用例标题", "测试步骤", "预期结果", "备注")).lower()


def _hit(text: str, kws: tuple[str, ...]) -> bool:
    t = (text or "").lower()
    return any(k.lower() in t for k in kws)


# ---------------------------------------------------------------- ① 核心流程
def _sheet_flow(wb, meta: dict) -> None:
    project = str(meta.get("project") or "")
    try:
        from core.generator import flow_matrix as _fm
        cfg = _fm.load(project)
    except Exception:  # noqa: BLE001  读不到配置不该让写盘失败
        cfg = {}
    rows: list[list] = []
    fid = 0
    for mod in (cfg.get("modules") or []):
        keys = mod.get("match") or []
        module_name = keys[-1] if keys else ""
        for fl in (mod.get("flows") or []):
            fid += 1
            title = str(fl.get("title") or "")
            steps = fl.get("steps") or []
            tree = "\n".join(
                f"{i}. {str(s.get('do') or '').strip()} → {str(s.get('expect') or '').strip()}"
                for i, s in enumerate(steps, 1))
            rows.append([f"F-{fid:02d}", title, module_name, tree])
    if not rows:
        rows = [["—", "本项目未配置 flows.json，未产出核心流程", "—", "—"]]
    ws = wb.create_sheet("核心流程")
    cols = ("流程编号", "名称", "所属模块", "步骤树（操作 → 预期）")
    for r, row in enumerate(rows, 2):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
    _style(ws, cols, {"流程编号": 12, "名称": 40, "所属模块": 26, "步骤树（操作 → 预期）": 70})


# ---------------------------------------------------------------- ② 覆盖矩阵
def _sheet_matrix(wb, cases: list[dict], meta: dict) -> None:
    req = str(meta.get("requirement") or "")
    rows: list[list] = []
    for code, name, kws in _MATRIX_DIMS:
        trig = _hit(req, kws)
        cov = sum(1 for c in cases if _hit(_blob(c), kws))
        if cov:
            if trig:
                note = f"PRD 提及，命中 {cov} 条用例（命中数≠覆盖数，以事实核对为准）"
            else:
                note = f"PRD 未明写该维度，但产出 {cov} 条相关用例（命中数≠覆盖数）"
            status = "已覆盖"
        elif trig:
            status, note = "待澄清", "PRD 提及该维度，但未产出对应用例，需补充或确认是否忽略"
        else:
            status, note = "未触发", "PRD 未提及相关场景，按 V3.2 跳过"
        rows.append([f"{code} {name}", "是" if trig else "否", status, note])
    openapi = str(meta.get("openapi") or "").strip()
    if openapi:
        rows.append(["H 接口契约", "是", "已覆盖", f"OpenAPI：{openapi}"])
    else:
        rows.append(["H 接口契约", "否", "未触发", "未提供 OpenAPI 定义"])
    nfr = sum(1 for c in cases if _hit(_blob(c), _NFR_KWS))
    if nfr:
        rows.append(["I 非功能", "是", "已覆盖", f"命中 {nfr} 条（性能/并发/SLA 类）"])
    else:
        rows.append(["I 非功能", "否", "未触发", "PRD 未提 SLA/性能指标"])
    ws = wb.create_sheet("通用覆盖矩阵")
    cols = ("维度", "本技能是否触发", "已覆盖/待澄清", "备注")
    for r, row in enumerate(rows, 2):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
    _style(ws, cols, {"维度": 24, "本技能是否触发": 14, "已覆盖/待澄清": 14, "备注": 64})


# ---------------------------------------------------------------- ③ 用例评审表
def _classify(case: dict) -> str:
    """按用例实际内容归类（不臆造）：返回 V3.2 类型枚举之一。"""
    blob = _blob(case)
    title = str(case.get("用例标题") or "")
    note = str(case.get("备注") or "")
    if "待确认" in title or "【口径】" in note or "【待确认】" in note:
        return "pending_clarification"
    if _hit(blob, ("边界", "上限", "下限", "越界", "最多", "最少", "超长", "负数", "临界")):
        return "boundary"
    if _hit(blob, ("登录", "权限", "越权", "鉴权", "未登录", "会话")):
        return "security"
    return "functional"


def _sheet_review(wb, cases: list[dict], meta: dict) -> None:
    product = str(meta.get("product") or meta.get("project") or "本项目")
    rows: list[list] = []
    for c in cases:
        no = str(c.get("用例编号") or "")
        title = str(c.get("用例标题") or "")
        pri = str(c.get("优先级") or "")
        menu = str(c.get("页面菜单") or "").strip()
        module = str(c.get("模块") or "").strip()
        typ = _classify(c)
        name = f"{product} > {menu} > {title}" if menu else f"{product} > {title}"
        tags = [t for t in (menu, module) if t and t not in name]
        # 标题里已含路径词就不重复进标签
        rows.append([no, name, pri, typ, "、".join(tags) if tags else "—"])
    if not rows:
        rows = [["—", "—", "—", "—", "—"]]
    ws = wb.create_sheet("用例评审表")
    cols = ("编号", "名称", "优先级", "类型", "标签")
    for r, row in enumerate(rows, 2):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
    _style(ws, cols, {"编号": 12, "名称": 60, "优先级": 10, "类型": 22, "标签": 24})


# ---------------------------------------------------------------- ④ 需求追溯表
def _sheet_trace(wb, meta: dict) -> None:
    req = str(meta.get("requirement") or "")
    mod_ids = (meta or {}).get("module_ids") or {}
    cols = ("需求段落/标题", "用例编号范围", "覆盖说明")
    if not (req.strip() and mod_ids):
        rows = [["—", "—", "未提供需求原文或落盘编号，无法生成追溯表"]]
    else:
        from core.agents.case_agent import structure_map as _sm
        raw = _sm.build_rows(req, mod_ids)
        rows = []
        for depth, title, module, ids, cnt in raw:
            indent = "　" * (int(depth) - 1) if isinstance(depth, int) else 0
            seg = f"{indent}{title}"
            if module != "—":
                note = f"映射到模块「{module}」，{cnt} 条用例（{ids}）"
            else:
                note = "未映射到模块（覆盖缺口，需确认是否应补用例）"
            rows.append([seg, ids, note])
    ws = wb.create_sheet("需求追溯表")
    for r, row in enumerate(rows, 2):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
    _style(ws, cols, {"需求段落/标题": 48, "用例编号范围": 40, "覆盖说明": 56})


# ---------------------------------------------------------------- ⑤ 页面菜单层级
def _sheet_menu(wb, cases: list[dict], meta: dict) -> None:
    mm: dict[str, set] = defaultdict(set)
    cnt: dict[str, int] = defaultdict(int)
    for c in cases:
        m = str(c.get("模块") or "").strip()
        p = str(c.get("页面菜单") or "").strip()
        if m:
            if p:
                mm[m].add(p)
            cnt[m] += 1
    rows: list[list] = []
    for m in sorted(cnt):
        pages = sorted(mm.get(m, ()))
        path = " > ".join(pages) if pages else "（页面菜单为空，待补）"
        rows.append([m, path, cnt[m]])
    if not rows:
        rows = [["—", "—", 0]]
    ws = wb.create_sheet("页面菜单层级")
    cols = ("模块", "页面路径（模块 > 页面）", "用例条数")
    for r, row in enumerate(rows, 2):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
    _style(ws, cols, {"模块": 30, "页面路径（模块 > 页面）": 56, "用例条数": 12})


def build_all(wb, groups: dict, cases: list[dict], meta: dict | None = None) -> None:
    """在已打开的工作簿末尾追加 5 个 V3.2 结构 sheet。

    守卫：没有 project / requirement 上下文时直接跳过——追溯表与覆盖矩阵
    依赖需求原文、核心流程依赖 flows.json（按项目），缺上下文建出来的
    是空壳；且空上下文通常是单测/最小调用，不该为它们付出构建成本。
    """
    meta = meta or {}
    if not (meta.get("project") or meta.get("requirement")):
        return
    _sheet_flow(wb, meta)
    _sheet_matrix(wb, cases, meta)
    _sheet_review(wb, cases, meta)
    _sheet_trace(wb, meta)
    _sheet_menu(wb, cases, meta)


__all__ = ["build_all"]
