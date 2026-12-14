"""标准用例工作簿的写出 / 读回 / 格式转换。

从 spec.py 拆出来的原因：样式 + 编号 + xlsx/docx/markdown 三种输出本身就有
160 行，和归一化校验放一起会顶破单文件 300 行红线。

依赖方向是单向的：`spec_def`（常量）→ `spec_normalize`（整形判定）→ 本模块（写出）。
对外统一由 `spec` 门面暴露，调用点不用改。
"""

from __future__ import annotations

import os
import re

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from core.agents.case_agent import repair, sheets
from core.agents.case_agent.spec_def import (ID_COL, KIND_PREFIX, MODULE_KEY,
                                             SINGLE_SHEET_COLS, SINGLE_SHEET_NAME,
                                             STANDARD_COLS, _COL_WIDTH,
                                             _HEADER_FILL, _HEADER_HEIGHT,
                                             _LEFT_ALIGN)
from core.agents.case_agent.spec_normalize import group_by_module, is_blank

# ------------------------------------------------------------- 写出
def style_sheet(ws, cols=STANDARD_COLS) -> None:
    """§3.6 样式：微软雅黑、表头 4472C4 白字加粗、列宽、冻结首行。"""
    head_font = Font(name="微软雅黑", size=11, bold=True, color="FFFFFF")
    head_fill = PatternFill(fill_type="solid", fgColor=_HEADER_FILL)
    body_font = Font(name="微软雅黑", size=10, color="000000")
    for i, col in enumerate(cols, 1):
        cell = ws.cell(1, i, col)
        cell.font, cell.fill = head_font, head_fill
        cell.alignment = Alignment(horizontal="center", vertical="center",
                                   wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = _COL_WIDTH.get(col, 16)
    ws.row_dimensions[1].height = _HEADER_HEIGHT
    for row in ws.iter_rows(min_row=2, max_col=len(cols)):
        for cell in row:
            col = cols[cell.column - 1]
            cell.font = body_font
            cell.alignment = Alignment(
                horizontal="left" if col in _LEFT_ALIGN else "center",
                vertical="center", wrap_text=True)
    ws.freeze_panes = "A2"


def _id_prefix(kind: str) -> str:
    """kind（ui/api）→ 编号前缀（UI/API）；未知类型退回大写原名。"""
    k = str(kind or "").strip().lower()
    return KIND_PREFIX.get(k, str(kind or "UI").strip().upper() or "UI")


def assign_ids(cases: list[dict], kind: str = "ui") -> list[dict]:
    """按模块分组后组内连号：UI-001 / API-001，每个模块都从 001 起。

    编号是系统列，不信任模型给的值（normalize 已清空，这里再盖一次）。
    返回新的 dict 列表，不改传入对象。
    """
    prefix = _id_prefix(kind)
    out: list[dict] = []
    for _name, group in group_by_module(cases).items():
        for i, case in enumerate(group, 1):
            row = dict(case)
            row[ID_COL] = f"{prefix}-{i:03d}"
            out.append(row)
    return out


def _dim_pending(cases: list[dict], requirement: str) -> list[dict]:
    """A/D/S/I 维度缺口的追问项（见 core/generator/dim_questions）。

    任何异常都退化为「不追加」：追问是附加信息，不该让用例文件写不出去。
    """
    try:
        from core.generator import dim_questions
        return dim_questions.as_pending_items(
            dim_questions.collect(group_by_module(cases), requirement))
    except Exception:  # noqa: BLE001  见上
        return []


def _fact_pending(cases: list[dict], requirement: str) -> list[dict]:
    """约束事实未覆盖的追问项（见 core/generator/fact_scan，2026-11-04）。

    表格说明列的行为约束（大小写/自动填充/唯一性…）模型不会自觉标待确认、
    八维也扫不到；这里逐条核对用例集，没测到的进追问台账。异常同样退化为
    不追加——与 _dim_pending 同一条铁律。
    """
    if not requirement:
        return []
    try:
        from core.generator import fact_scan
        return fact_scan.questions(fact_scan.coverage(
            fact_scan.extract(requirement), cases)["missing"])
    except Exception:  # noqa: BLE001  见上
        return []


from core.agents.case_agent.case_marks import (  # noqa: F401  兼容旧引用面
    _UNCLEAR, _mark_unclear, _unclear_pending)


def _method_pending(cases: list[dict], requirement: str) -> list[dict]:
    """设计方法缺口 → 追问（决策表/状态转换，见 core/generator/method_check）。

    此前 supplement 只打日志「报了没人补」；提到 write_workbook 这条共用出口，
    生成/审核保存/导出三路径的缺口都进台账。台账按问题文本去重，与 supplement
    的日志不冲突。仍不阻断——自然语言判缺口有误报空间，交产品裁决。
    """
    if not requirement:
        return []
    try:
        from core.generator import method_check as _mc
        m = _mc.analyze(requirement, cases)
        return [{"question": f"设计方法缺口：{g['detail']}",
                 "ref": f"设计方法:{g['method']}"}
                for g in (m.get("gaps") or [])[:6]]
    except Exception:  # noqa: BLE001  见上
        return []


def _menu_pending(cases: list[dict]) -> list[dict]:
    """步骤含导航动作但「页面菜单」为空 → 待澄清（V3.2 检查 7，2026-11-17）。

    生成期不依赖真机侦察，这里只检测、不回填：照着步骤做却卡在「先打开哪个页面」
    的用例不能静默出稿，转成 T-xx 追问交产品给路径。导航动词复用
    nav_prelude._NAV_WORD 单一真源，不认任何项目菜单名；检测不到就不判断。
    """
    try:
        from core.ui.nav_prelude import _NAV_WORD
        mods: list[str] = []
        n = 0
        for c in cases:
            if str(c.get("页面菜单") or "").strip():
                continue
            if _NAV_WORD.search(str(c.get("测试步骤") or "")):
                n += 1
                m = str(c.get("模块") or "").strip() or "未分类"
                if m not in mods:
                    mods.append(m)
        if not n:
            return []
        mods_text = "、".join(mods)
        return [{"question": (
            f"【待确认】{n} 条用例的步骤含打开/进入等导航动作，但「页面菜单」列为空，"
            f"照着做无法定位先打开哪个页面（涉及模块：{mods_text}）。请补充页面/菜单路径"),
            "ref": "页面菜单为空-步骤含导航"}]
    except Exception:  # noqa: BLE001  与其余 pending 收集器同律：追问不阻断落盘
        return []


def write_workbook(cases: list[dict], path: str,
                   kind: str = "ui", with_trace: bool = False,
                   meta: dict | None = None) -> dict[str, int]:
    """一个模块一个 sheet 写出标准 10 列工作簿，返回 {sheet 名: 用例条数}。
    with_trace=True 时追加 req_id 列（溯源），默认保持 10 列兼容存量。
    第 1 列「用例编号」在此生成：kind 决定前缀，**跨 sheet 全表连编**（001 起，
    全表唯一——2026-11-03 改：原先按 sheet 内行序编，两个 sheet 都从 UI-001 起，
    评审引用「UI-003」指不出是哪一条）。
    末尾固定追加「说明与覆盖自检」附加 sheet；「待澄清清单」2026-11-04 起不再
    随用例文件输出——pending 数据经 meta["pending_out"] 回传调用方，走独立追问文档。
    """
    try:   # 前置要素在写出这一层补最后一次（见 pre_fill.fill_for_meta）
        from core.generator.pre_fill import fill_for_meta as _ffm
        _ffm(cases, meta)
    except Exception:  # noqa: BLE001  补全是增强，失败不该挡写盘
        pass
    prefix = _id_prefix(kind)
    # 单 sheet 交付版式（2026-11-17 用户定稿）：meta["layout"]=="single_sheet" 时
    # 全部用例写入一个「测试用例」sheet，模块/页面菜单/优先级前置。默认路径不变。
    single = str((meta or {}).get("layout") or "") == "single_sheet"
    cols = (SINGLE_SHEET_COLS if single
            else STANDARD_COLS + (("req_id",) if with_trace else ()))
    # 标题为空的行不写：执行不了也追溯不了，写出去只会在「未分类」sheet 里留一片
    # 空白，用户还以为拿到了整批（2026-10-31 实测 88 条里有 30 行空白）。
    # 丢了多少由调用方统计并回给模型，不能在这里静默吞掉。
    cases = [c for c in cases if not is_blank(c)]
    # A/D/S/I 缺的是 PRD 口径、不是用例：每份交付文件都附上追问，评审时产品
    # 直接看到「这些口径还没定」，而不是回头质问平台为什么没覆盖。放在这里
    # 而不是各调用点，是为了让审核保存 / 导出 / 生成三条路径口径一致。
    # meta["requirement"] 可选：有它才能判「PRD 提过没有」，措辞更指向具体缺口。
    # 这里**保持变更段片段**：_dim_pending/_method_pending 的作用域是本次改动段，
    # 换全集会把基线章节的设计方法缺口（2026-11-13 实测 +6）倒进追问清单。
    # 事实核对要用全集时由调用方显式传，不与补全/方法口径混用。
    extra_items = list((meta or {}).get("pending_items") or [])
    req = str((meta or {}).get("requirement") or "")
    extra_items += _dim_pending(cases, req) + _fact_pending(cases, req) \
        + _method_pending(cases, req)
    _unclear_items, _unclear_notes = _unclear_pending(
        cases, req, str((meta or {}).get("project") or ""))
    extra_items += _unclear_items
    # V3.2 交付稿走 sheets_v32.prepare_pending → menu_tids 自己的空菜单闸，
    # 这里只对普通生成链补同一道闸，避免 v32 下重复登记两条 T-xx。
    if str((meta or {}).get("id_style") or "") != "v32":
        extra_items += _menu_pending(cases)
    # 待澄清编号会回写用例的标题/备注，必须先算再写行，否则落盘的是旧编号。
    # 且必须在 repair **之前**：collect_pending 是就地改传入的 dict，而 repair
    # 返回新对象——顺序反了会让调用方手里的用例看不到编号回写（单测会当场发现）。
    pending = sheets.collect_pending(cases, extra_items)
    # 备注列已被 collect_pending 写成「T-xx：追问」，逐条标记必须落在其后，
    # 否则会被整列覆盖（实测标记全丢，只在自检表剩个数字）。
    for _c, _note in _unclear_notes:
        _mark_unclear(_c, _note)
    # pending 同时回传给调用方：待澄清清单 sheet 已不随用例文件输出（2026-11-04），
    # 追问走独立「追问文档」，调用方拿这份数据落项目级追问台账（web/question_store）。
    # 注意必须**原地写**传入的 meta：重绑局部名调用方拿不到（meta 里其余 key
    # 的历史行为是局部副本，唯独 pending_out 是新契约，调用方要读）。
    if meta is None:
        meta = {}
    meta["pending_out"] = pending
    # 落盘前最后一次格式自愈（幂等，调用方修过也无副作用）：编号统一、空行剔除、
    # 预期能按句对齐就对齐。门禁只能报 S3/E4 不能修，这里是唯一的修复点。
    cases = repair.repair(cases)
    # 同规则合并（§5.1，2026-11-16）：必填/超长/非数字/重复 这类「一个字段一条」
    # 按同模块同模板聚合，字段名并进标题、上限 5 个。只合模板完全一致的，猜不准一律
    # 不动；幂等，重复落盘不会二次加工。已实测：对 2026-11-16 定版稿命中 0 条
    # （那批是函数级模板，不是字段级），对 V3.2 式字段级重复才生效。
    from core.agents.case_agent import merge_same_rule
    cases, _sm = merge_same_rule.merge_cases(cases)
    if _sm.get("merged"):
        meta = dict(meta or {})
        meta["rule_merged"] = _sm
    # 碎片模块并回所属页面（E 维度，2026-11-04）：模型按变更点起模块名，会把同一
    # 个页面切成三四个 sheet，每个三四条，正/异/边界永远凑不齐。
    cases, _mm = repair.merge_modules(cases)
    if _mm.get("merged"):
        meta = dict(meta or {})
        meta["module_merged"] = _mm["detail"]
    # 同名用例治理（V8 重复覆盖，2026-11-04）：同模块同名只留一条、跨模块同名
    # 补模块名区分——标题分不清测的是哪张表，执行人就判不了 PASS/FAIL。
    cases, _vd = repair.dedup_titles(cases)
    if _vd.get("dropped") or _vd.get("renamed"):
        meta = dict(meta or {})
        meta["title_dedup"] = {k: v for k, v in _vd.items() if k != "detail_rename"}
    # 前置四要素（D 维度，2026-11-04）：模型层与补全层都过这里，缺项统一补齐。
    # 放在落盘前而不是各生成器里，是为了让「审核保存 / 导出 / 生成」三条路径
    # 口径一致——只在补全层改，模型写的那 40 条仍然是「已登录并进入 X 页」。
    from core.generator import pre_cond

    pre_cond.set_project(str((meta or {}).get("project") or ""))
    pre_cond.enrich(cases)
    # 交付稿不带核对记号（2026-11-16）：「X（待确认：实测口径）」是核对期的
    # 自愈标记，写进 xlsx 会让每条读着像半成品；出处说明仍在备注，不丢信息。
    from core.generator import fact_observed
    cases, _pm = fact_observed.strip_marks(cases)
    if _pm.get("cases"):
        meta = dict(meta or {})
        meta["mark_stripped"] = _pm
    # 待澄清条目不是用例（F 维度）：从用例 sheet 剔出，只留在「待澄清清单」页。
    # 留着会白占一个用例编号、标题又没有【正向/异常/边界】前缀——评审按
    # 「45 条通过 44 条」统计时，那几条其实是问题不是用例（2026-11-04 实测 4 条）。
    keep = {id(c) for c in cases
            if str(c.get("用例标题") or "").strip().startswith("T-")}
    if keep:
        cases = [c for c in cases if id(c) not in keep]
    # 交付稿的「页面菜单」统一成 `分组 > 功能`：此前 51.5% 的行照抄 PRD 的
    # 「A-B」连字符写法，执行人找得到、核对侧却认不出（实测 408 处误判编造）。
    # 就地改值、不换 dict 身份——collect_pending 已把 T-xx 写回调用方手里的对象，
    # 换成副本会让调用方再也看不到编号（单测会当场发现）。
    # 归一 + 入口声明守卫（细节见 case_marks.normalize_menu_column）
    try:
        from core.agents.case_agent.case_marks import normalize_menu_column
        normalize_menu_column(cases, req, str((meta or {}).get("project") or ""))
    except Exception:  # noqa: BLE001  归一失败不该让写盘失败
        pass
    groups = group_by_module(cases)
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    # 编号跨 sheet 全局连编（2026-11-03）：原先按 sheet 内行序编号，两个 sheet
    # 都从 UI-001 起，于是 UI-001~UI-013 各出现两次——评审时说「UI-003 失败」
    # 根本指不出是哪一条。全局连编后全表唯一，引用无歧义。
    # sheet 内仍然连续（规范要求），只是起点由全局游标决定。
    seq = 0
    module_ids: dict[str, list[str]] = {}
    # V3.2 交付模式（meta.id_style=v32）：编号列改 §2 前缀号，平台号留在
    # case dict 与备注列，供执行端与评审表标签列反查。默认链路一行不变。
    v32 = str(meta.get("id_style") or "") == "v32"
    if v32:
        from core.agents.case_agent import sheets_v32_delivery as _dv
        _dv.assign_v32_ids(cases, str(meta.get("project") or ""))
    if single:
        # 一个「测试用例」sheet 装全部用例（定稿版式）；module_ids 仍按原模块
        # 归档，附加页的结构映射/评审表反查照旧。
        sheet_groups = [(SINGLE_SHEET_NAME, [c for g in groups.values() for c in g])]
    else:
        sheet_groups = list(groups.items())
    for name, group in sheet_groups:
        ws = wb.create_sheet(name)
        r = 1
        for case in group:
            r += 1
            seq += 1
            platform_no = f"{prefix}-{seq:03d}"
            no = str(case.get("V32_ID") or platform_no) if v32 else platform_no
            key = (case.get(MODULE_KEY) or name) if single else name
            module_ids.setdefault(key, []).append(no)
            # 回写给下游附加页：评审表标签列、追溯表反查都要拿真实编号。
            # 此前只写进 cell，case dict 里没有，评审表「编号」列整列为空
            # （mac 判 fd6ceba 的 §2 必填第 2 条）。
            case[ID_COL] = platform_no
            for i, col in enumerate(cols, 1):
                if col == ID_COL:
                    val = no
                elif col == MODULE_KEY:
                    val = case.get(MODULE_KEY) or name
                else:
                    val = case.get(col, "") or None
                if v32 and col == "备注":
                    tag = f"平台编号：{platform_no}"
                    val = (str(val) + "；" if val else "") + tag
                ws.cell(r, i, val)
        style_sheet(ws, cols)
        if single:
            ws.freeze_panes = "E2"
            ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{r}"
    # 结构映射页（V3.2 Step 3，2026-11-06）要按落盘时的真实编号反查章节，
    # 所以编号现场顺手把 模块 → 编号清单 记进 meta 传下去。
    meta["module_ids"] = module_ids
    sheets.write_extra_sheets(wb, groups, cases, meta, pending)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    wb.save(path)
    return {SINGLE_SHEET_NAME: seq} if single else {name: len(group) for name, group in groups.items()}


def read_workbook(path: str) -> list[dict]:
    """把标准用例工作簿读回 list[dict]（含「模块」），供「并入主文件」使用。

    与 write_workbook 互为逆操作：有「模块」列读列、否则 sheet 名回填；
    用例编号丢弃（它是系统列，重新写出时会按模块重编号）。
    """
    wb = openpyxl.load_workbook(path, data_only=True)
    cases: list[dict] = []
    for ws in wb.worksheets:
        if ws.title in sheets.EXTRA_SHEETS:
            continue                       # 待澄清清单/说明与覆盖自检不是用例表
        head = [str(c.value).strip() if c.value is not None else ""
                for c in ws[1]]
        if "用例标题" not in head:
            continue                       # 封面/说明页跳过
        idx = {h: i for i, h in enumerate(head) if h}
        for r in range(2, ws.max_row + 1):
            row: dict = {}
            for col in (*STANDARD_COLS, MODULE_KEY):
                j = idx.get(col)
                v = ws.cell(r, j + 1).value if j is not None else ""
                row[col] = "" if v is None else str(v)
            if not row.get("用例标题"):
                continue
            if "req_id" in idx:
                v = ws.cell(r, idx["req_id"] + 1).value
                row["req_id"] = "" if v is None else str(v)
            row[MODULE_KEY] = row.get(MODULE_KEY) or ws.title
            cases.append(row)
    return cases


def to_docx(cases: list[dict], project: str, path: str,
            kind: str = "ui") -> None:
    """用例集 → Word 表格。

    走 python-docx 自建表格，不复用 core/reporter/report_exporter.to_docx：
    那个函数收的是测试报告的 ReportData（概述/场景/缺陷/结论），装不下用例集。
    """
    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.shared import Pt

    cases = assign_ids(cases, kind)
    doc = Document()
    doc.add_heading(f"{project} 测试用例", level=1)
    table = doc.add_table(rows=1, cols=len(STANDARD_COLS))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, col in enumerate(STANDARD_COLS):
        cell = table.rows[0].cells[i]
        cell.text = col
        for run in cell.paragraphs[0].runs:
            run.font.bold = True
            run.font.size = Pt(9)
    for case in cases:
        row = table.add_row()
        for i, col in enumerate(STANDARD_COLS):
            row.cells[i].text = str(case.get(col, "") or "")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    doc.save(path)


def to_markdown(cases: list[dict], kind: str = "ui") -> str:
    """用例集 → Markdown 表格（交付用，不改动现有报告导出逻辑）。"""
    cases = assign_ids(cases, kind)
    lines = ["| " + " | ".join(STANDARD_COLS) + " |",
             "|" + "|".join("---" for _ in STANDARD_COLS) + "|"]
    for case in cases:
        cells = [re.sub(r"\s+", " ", str(case.get(col, ""))).replace("|", "\\|")
                for col in STANDARD_COLS]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)
