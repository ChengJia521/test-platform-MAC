"""用例工作簿的附加 Sheet：说明与覆盖自检（2026-10-31；2026-11-04 调整）。

待澄清清单**不再随用例文件输出**（2026-11-04 用户定）：追问走独立「追问文档」
（导出 → 产品填答复 → 导回平台增强用例），用例文件保持干净的交付形态。
pending 数据仍照常收集（编号回写用例标题/备注的机制不变），由 write_extra_sheets
返回给调用方，调用方落项目级追问台账（web/question_store）。

模板结构固定、内容全部按本次生成结果动态填充——不写死项目名、模块名、
章节号。生产方在 spec.write_workbook 末尾调 write_extra_sheets；消费方
（read_workbook / _count_cases / ui extract / api cases）按 EXTRA_SHEETS 跳过，
防止这两个 sheet 被当成用例统计（「待澄清清单」保留在白名单里是兼容存量文件）。

sheet 的列名刻意不含「用例标题」四字：那是「是不是用例表」的唯一判据，
带上就会被读成用例，统计口径立刻错。
"""

from __future__ import annotations

import re

from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from core.agents.case_agent import sheets_pending
# 覆盖矩阵与自检行内容已拆到 sheets_selfcheck（本文件只留写盘）；
# 转发保证 `sheets.selfcheck_rows` / `sheets.DIM_ROWS` 这些老名字照旧可用。
from core.agents.case_agent.sheets_selfcheck import (  # noqa: F401
    DIM_ROWS,
    FORMAT_NOTE,
    PRIORITY_NOTE,
    selfcheck_rows,
)

# 附加 sheet 名（读取侧跳过用；也是「不是用例表」的白名单）。
# 「结构映射」（2026-11-06，V3.2 Step 3）：需求章节树 → 模块/用例编号的对应页，
# 需求原文没登记（meta 无 requirement）时不产出。
# 后 5 个为 V3.2 交付骨架补全（2026-11-06）：核心流程 / 通用覆盖矩阵 A~I /
# 用例评审表 / 需求追溯表 / 页面菜单层级——全是结构/交付页，读取侧一律跳过，
# 不会被当成用例统计。
EXTRA_SHEETS = ("待澄清清单", "说明与覆盖自检", "结构映射",
                "核心流程", "通用覆盖矩阵", "用例评审表",
                "需求追溯表", "页面菜单层级")

PENDING_COLS = ("编号", "待确认问题", "关联用例")
SELFCHECK_COLS = ("条目", "内容")

_HEADER_FILL = "4472C4"
_WIDTHS = {"编号": 10, "待确认问题": 60, "关联用例": 46, "条目": 34, "内容": 92,
           "层级": 8, "章节标题（原文）": 54, "对应模块": 26, "用例编号": 34,
           "条数": 8}

_T_ID = re.compile(r"T-\d+")
_PLACEHOLDER = re.compile(r"T-xx")


# ---------------------------------------------------------------- 待澄清清单
def _is_pending(case: dict) -> bool:
    """这条用例有没有「要问产品」的成分（决定它进不进待澄清清单）。

    【待确认】是模型最常用的写法（预期里就地标），不比「需产品确认」少见；
    只认后者会让大批待确认用例落在清单外，清单看着干净其实是漏的。
    """
    title = str(case.get("用例标题") or "")
    note = str(case.get("备注") or "")
    expect = str(case.get("预期结果") or "")
    blob = note + expect
    from core import pending_mark as _pm
    return (("待澄清" in title and "T-" in title)
            or "T-xx" in title or "T-xx" in note
            # 待确认有四种写法（模型两种位置都会用，且有带描述的变体），
            # 统一交给 pending_mark：只认完整 `【待确认】` 会让大批用例漏出清单，
            # 清单看着干净其实是漏的（2026-11-01 实测变体 68 处）。
            or "待产品确认" in blob or "需产品确认" in blob or _pm.has_mark(blob))


# 「口径待澄清」：预期本身可判定（页面不报错/只显示命中的记录…），只有**业务
# 口径**（多条件是「与」还是「或」、全空查询查全部还是要求必填）PRD 没写。
# 与「待确认」的区别是**用例能直接执行**，不该计入待确认率；但产品仍要给口径，
# 所以进清单，问题前加「【口径】」让产品分清「定规则」和「补一句文案」。
# 这类项不回写用例备注——回写了 T-xx，用例下次就又被算成待确认，自相矛盾。
_SCOPE_MARK = "口径待澄清"


def _scope_of(case: dict) -> str:
    """备注里那句口径缺口；没有返回空串。"""
    for line in str(case.get("备注") or "").splitlines():
        if _SCOPE_MARK in line:
            return line.split(_SCOPE_MARK, 1)[1].strip(" 　：:，,")
    return ""


# 「问题怎么抽」已拆到 sheets_pending（形态过滤规则独立成模块），
# 这里转发保证 `sheets._question` 这个老名字照旧可用。
_question = sheets_pending.question


# ---------------------------------------------------------------- 同类问题收敛
# 问题归类词表：全部是**通用技术口径**（什么样的信息缺了要问人），不是业务名词，
# 换项目不变。作用：模型会在每个模块把同一件事各问一遍（实测 85 条里
# 「空值拦截提示」×14），产品只想回答一次，所以同类合并成一行。
_CLUSTERS = (
    ("边界取值", ("边界", "上限", "下限", "最多", "长度", "超长")),
    ("空值与必填", ("为空", "空值", "必填")),
    ("重复与唯一", ("重复", "唯一", "改重")),
    ("特殊字符", ("特殊字符",)),
    ("提示文案", ("提示", "文案")),
    ("交互形态", ("下拉", "单选", "多选", "上传", "控件")),
)
_MERGE_NOTE = "（同类待确认，已合并为一次提问）"


def cluster_of(question: str) -> str:
    """这条待确认属于哪一类；归不进任何类返回空串（照旧单独一行）。"""
    q = str(question or "")
    for name, kws in _CLUSTERS:
        if any(k in q for k in kws):
            return name
    return ""


def _merge_clusters(items: list[dict]) -> list[dict]:
    """同类合并：组内成员共用一个 T-xx，按成员数降序（问得最多的排最前）。

    只对**模型自标**的条目合并；extra_items（平台确定性追问）不参与——
    它们要各自独立编号并保持在清单末尾，这是测试锁定的契约。
    合并不丢信息：每个成员的原始问题保留在它自己的用例备注里，
    清单行只显示代表问题 + 关联用例列。
    """
    groups: dict[str, list[dict]] = {}
    singles: list[tuple[int, dict]] = []
    for idx, it in enumerate(items):
        c = "" if it.get("scope") else cluster_of(it["question"])
        if c:
            groups.setdefault(c, []).append(it)
        else:
            singles.append((idx, it))
    out: list[dict] = []
    for members in sorted(groups.values(), key=len, reverse=True):
        if len(members) == 1:
            singles.append((items.index(members[0]), members[0]))
            continue
        out.append({"members": members,
                    "question": members[0]["question"] + _MERGE_NOTE})
    singles.sort(key=lambda pair: pair[0])
    return out + [{"members": [it], "question": it["question"]}
                  for _idx, it in singles]


def collect_pending(cases: list[dict],
                    extra_items: list[dict] | None = None) -> list[dict]:
    """扫出待确认条目、同类收敛后统一编号；同时回写用例的标题与备注。

    extra_items：pending_confirm 产的缺文案/缺边界/缺类型检测项，一并合并
    （按问题文本去重），编号仍从 T-01 连续、全文件不重复。
    占位标题里的 T-xx 与旧编号都会替换成最终号，保证清单编号和用例引用同号。
    """
    items: list[dict] = []
    for case in cases:
        title = str(case.get("用例标题") or "")
        module = str(case.get("模块") or "").strip()
        # 待确认优先于口径：两者都有时，缺的是实打实的信息（更严重），
        # 口径项只是「规则没写死」，不能把它当成唯一问题把缺信息那条盖掉。
        if _is_pending(case):
            items.append({"case": case, "title": title, "module": module,
                          "question": _question(case)})
        else:
            scope = _scope_of(case)
            if scope:
                items.append({"case": case, "title": title, "module": module,
                              "question": f"【口径】{scope}", "scope": True})
    grouped = _merge_clusters(items)
    for i, it in enumerate(grouped, 1):
        tid = f"T-{i:02d}"
        it["id"] = tid
        refs: list[str] = []
        for m in it["members"]:
            case = m["case"]
            title = str(case.get("用例标题") or "")
            if m.get("scope"):
                now = title
                refs.append(f"{m['module']}-{now}" if m["module"] else now)
                continue
            if "T-" in title:
                case["用例标题"] = _PLACEHOLDER.sub(tid, _T_ID.sub(tid, title))
            note = str(case.get("备注") or "")
            if _T_ID.search(note) or "T-xx" in note:
                case["备注"] = _PLACEHOLDER.sub(tid, _T_ID.sub(tid, note))
            else:
                # 组内每条用自己的原始问题（不是代表句），但引用同一个 T-xx：
                # 产品回答一次，断言层按编号判死时一次覆盖全部关联用例。
                case["备注"] = f"{tid}：{m['question']}"
            # 关联用例用「模块-测试点」，编号回写后再取，避免显示成 T-xx。
            now = str(case.get("用例标题") or "")
            refs.append(f"{m['module']}-{now}" if m["module"] else now)
        it["ref"] = refs[0] if len(refs) == 1 else (
            "、".join(refs[:3]) + (f" 等 {len(refs)} 条" if len(refs) > 3 else ""))
    items_out = grouped
    seen = {re.sub(r"\s+", "", it["question"]) for it in items_out}
    for raw in (extra_items or []):
        q = str(raw.get("question") or "").strip()
        if not q or re.sub(r"\s+", "", q) in seen:
            continue
        seen.add(re.sub(r"\s+", "", q))
        items_out.append({"case": None, "question": q,
                          "ref": str(raw.get("ref") or "-"),
                          "id": f"T-{len(items_out) + 1:02d}"})
    return items_out




# ---------------------------------------------------------------- 写出
def _style(ws, cols: tuple[str, ...]) -> None:
    head_font = Font(name="微软雅黑", size=11, bold=True, color="FFFFFF")
    head_fill = PatternFill(fill_type="solid", fgColor=_HEADER_FILL)
    body_font = Font(name="微软雅黑", size=10, color="000000")
    for i, col in enumerate(cols, 1):
        cell = ws.cell(1, i, col)
        cell.font, cell.fill = head_font, head_fill
        cell.alignment = Alignment(horizontal="center", vertical="center",
                                   wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = _WIDTHS.get(col, 20)
    for row in ws.iter_rows(min_row=2, max_col=len(cols)):
        for cell in row:
            cell.font = body_font
            cell.alignment = Alignment(horizontal="left", vertical="center",
                                       wrap_text=True)
    ws.freeze_panes = "A2"


def write_extra_sheets(wb, groups: dict[str, list[dict]], cases: list[dict],
                       meta: dict | None = None, pending: list[dict] | None = None) -> dict:
    """在工作簿末尾追加「说明与覆盖自检」sheet，返回 {"pending": N}。

    pending 由调用方先算好再传：编号会回写用例的标题与备注，必须在用例行
    落盘之前完成，否则打印出来的是旧编号（调用方顺序：collect → 写用例 → 本函数）。
    2026-11-04 起**不再写「待澄清清单」sheet**（用户定：追问走独立追问文档），
    自检页只留一行汇总指向追问文档；返回的 pending 数量供调用方落追问台账。
    """
    pending = (collect_pending(cases, (meta or {}).get("pending_items"))
               if pending is None else pending)
    # 自检页的「待澄清收敛」行要报同一个数（否则上面说「无需产品确认」、下面的
    # 追问汇总说「共 23 条」，同一张表两套结论）。这里只传数，不再调 collect_pending。
    meta = dict(meta or {})
    meta.setdefault("pending_count", len(pending))

    ws2 = wb.create_sheet(EXTRA_SHEETS[1])
    for r, (k, v) in enumerate(selfcheck_rows(groups, cases, meta), 2):
        ws2.cell(r, 1, k)
        ws2.cell(r, 2, v)
    # 追问汇总行：用例文件里看不到问题详情了，得告诉读者去哪拿。
    n = len(pending)
    ws2.cell(ws2.max_row + 1, 1, "追问与澄清")
    ws2.cell(ws2.max_row, 2,
             f"共 {n} 条待澄清/口径问题，不随用例文件输出——"
             "已随「追问文档」单独导出，产品答复后从用例生成页导回以补充用例。"
             if n else "本次生成未发现需要产品确认的缺输入信息。")
    _style(ws2, SELFCHECK_COLS)
    # 结构映射页（V3.2 Step 3）：章节树 → 模块/编号。编号与章节都来自落盘
    # 现场（meta["module_ids"] 是 write_workbook 编号时记下的），不是重算。
    req = str((meta or {}).get("requirement") or "")
    mod_ids = (meta or {}).get("module_ids") or {}
    if req.strip() and mod_ids:
        from core.agents.case_agent import structure_map
        ws3 = wb.create_sheet(EXTRA_SHEETS[2])
        for i, col in enumerate(structure_map.COLS, 1):
            ws3.cell(1, i, col)
        for r, row in enumerate(structure_map.build_rows(req, mod_ids), 2):
            for i, v in enumerate(row, 1):
                ws3.cell(r, i, v)
        _style(ws3, structure_map.COLS)
    # V3.2 交付骨架补全（2026-11-06）：在末尾追加 5 个结构性 sheet
    # （核心流程 / 通用覆盖矩阵 A~I / 用例评审表 / 需求追溯表 / 页面菜单层级）。
    # 全部按本次生成结果动态填充，读取侧按 EXTRA_SHEETS 跳过，不污染用例统计。
    try:
        from core.agents.case_agent import sheets_v32
        sheets_v32.build_all(wb, groups, cases, meta)
    except Exception as e:  # noqa: BLE001  结构页不应阻断用例文件写出
        import sys as _sys
        print(f"[sheets_v32] 结构页生成跳过：{type(e).__name__}: {e}",
              file=_sys.stderr)
    return {"pending": n}
