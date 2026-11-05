# -*- coding: utf-8 -*-
"""缺陷单 → 回归用例（R-）：把修过的 bug 变成永久留在用例库里的回归资产。

解决的口子：bug 修复后该场景没有用例守着，下次发版烂回去没人知道——今天靠人
脑记账，记账迟早漏。这里只做**生成**这一段：≤3 条 R- 用例进现有审核/并入流程，
之后的每轮回归执行是平台既有能力（用例在库里就会被跑）。

口径继承 V3.2 缺陷回归模式（实测最成熟的一套），三条纪律：
  · 最多 3 条，只写缺陷单点名的内容，不跑八维矩阵、不补通用场景；
  · 缺陷单里的文案/状态原样进检查点，不猜新文案、不把并列选项收成单值；
  · 结论被修订过的缺陷单，以修订后口径为准——修订说「口径待产品确认」时
    对应那条**不生成**（生成=臆测），转追问进台账，等产品答复后走常规补充。

通用性：解析只认缺陷单的**结构**（字段表 / ## 复现步骤 / ## 实际结果 /
`回归口径：` / `修订后的定性：` / 对照组行），不认任何业务词。
"""

from __future__ import annotations

import re

MAX_CASES = 3

_FIELD = re.compile(r"^\|\s*(缺陷编号|标题|所属模块|严重程度|优先级|状态|环境"
                    r"|影响用例|指纹)\s*\|\s*(.+?)\s*\|?\s*$", re.M)
_STEP = re.compile(r"^\s*(\d+)[\.、]\s*(.+?)\s*$", re.M)
_VERDICT = re.compile(r"回归口径[:：]\s*(.+?)(?:\n|$)")
_REVISED = re.compile(r"修订后的定性[:：]\s*[`#]*\s*(.+?)(?:[`」\n]|$)")
_PENDING = ("待确认", "待产品", "口径不一致")
_CONTRAST = re.compile(r"对照组?[:：]\s*(.+?)(?:\n(?![\s\-｜*])|$)", re.S)
_SECTION = re.compile(r"^## (.+)$", re.M)


def parse_bug(text: str) -> dict:
    """缺陷单 markdown → 结构化字段（缺项留空串，不报错）。"""
    s = str(text or "")
    fields = {m.group(1): m.group(2).strip().strip("`") for m in _FIELD.finditer(s)}
    sections: dict[str, str] = {}
    heads = list(_SECTION.finditer(s))
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(s)
        sections[h.group(1).strip()] = s[h.end():end]
    steps: list[str] = []
    symptom = ""
    for name, body in sections.items():
        if "复现" in name and not steps:
            steps = [m.group(2) for m in _STEP.finditer(body)]
        if name.startswith("实际结果") and not symptom:
            m = re.search(r"^\s*[-*]\s+(.+?)$", body, re.M)
            symptom = m.group(1).strip() if m else ""
    verdict = _VERDICT.search(s)
    revised = _REVISED.search(s)
    contrast = _CONTRAST.search(s)
    return {"id": fields.get("缺陷编号", ""), "title": fields.get("标题", ""),
            "module": fields.get("所属模块", ""), "prio": fields.get("优先级", ""),
            "status": fields.get("状态", ""),
            "steps": steps,
            "verdict": verdict.group(1).strip() if verdict else "",
            "revised": revised.group(1).strip() if revised else "",
            "symptom": symptom,
            "contrast": (contrast.group(1).strip().replace("\n", " ")[:80]
                         if contrast else "")}


def _steps_text(steps: list[str], base: str) -> str:
    """复现步骤的前段当前置条件（业务状态前置，环境类压成一句基线）。"""
    head = steps[:-1]
    lines = [f"{i}. {t.rstrip('；。')}" for i, t in enumerate(head, 1)]
    lines.append(f"{len(lines) + 1}. {base}")
    return "\n".join(lines)


def build_cases(bug_md: str) -> tuple[list[dict], list[dict]]:
    """缺陷单 → (R- 回归用例, 追问项)。条数 ≤3；无复现步骤/无编号返回追问。

    主案预期只认 `回归口径：`（缺陷单作者写的验收句）；没有就不造，转追问。
    """
    b = parse_bug(bug_md)
    if not b["steps"] or not b["id"]:
        return [], [{"question": f"缺陷单缺「复现步骤」或缺缺陷编号，生成不了回归"
                     f"用例（{b['id'] or '未具名单据'}），补齐后重试。",
                     "ref": "缺陷回归"}]
    mod = b["module"].strip() or "回归"
    # 标题主体用**模块末段**（被修的对象），不用单据标题——标题写的是初版症状，
    # 结论修订过的单子初版可能已被推翻（真实事故：「没有任何导出入口」实为
    # 「入口在弹窗内」），拿它当用例标题方向就是反的。
    core = mod.split("-")[-1].strip() or b["id"]
    pre = _steps_text(b["steps"], f"按缺陷单 {b['id']} 的环境准备就绪")
    last = b["steps"][-1].rstrip("；。")
    menu = mod.split("-")[0].strip() or "回归"
    prio = b["prio"] if b["prio"] in ("P0", "P1", "P2") else "P1"

    def case(kind: str, title: str, step: str, expect: str, note: str) -> dict:
        return {"用例标题": f"【{kind}】{core}｜{title}"[:40],
                "前置条件": pre, "测试步骤": f"1、{step}",
                "预期结果": f"1、{expect}", "优先级": prio,
                "备注": f"缺陷回归｜{b['id']}｜{note}",
                "页面菜单": menu, "模块": mod, "测试结果": "", "截图": ""}

    cases: list[dict] = []
    asks: list[dict] = []
    # 主案：修复后口径走通（预期=回归口径原文，一句对一步）
    if b["verdict"]:
        cases.append(case("正向", "修复后回归", last, b["verdict"], "R-主案"))
    else:
        asks.append({"question": f"缺陷 {b['id']}「{core[:20]}」没写「回归口径：」，"
                     "修复后以什么现象判定不再复现？", "ref": "缺陷回归"})
    # 症状案：结论被修订过的单子，初版症状可能已被推翻（真实事故：「页面无入口」
    # 实为「入口在弹窗内」）——此时不生成，等产品定层级。
    pending = any(w in b["status"] + b["revised"] for w in _PENDING)
    if b["symptom"] and not pending:
        cases.append(case("异常", "原症状不再复现", last,
                          f"缺陷单记录的现象不再出现：{b['symptom'].rstrip('：:')}"
                          [:100], "R-症状"))
    elif pending:
        asks.append({"question": f"缺陷 {b['id']} 口径待确认"
                     f"（{(b['revised'] or b['status'])[:60]}）：修复后判定以哪个"
                     "层级/文案为准？确认后走补充生成。", "ref": "缺陷回归"})
    # 对照案：单里点名对照组才生成（对照证明「能力存在、唯独此处缺」）
    if b["contrast"] and len(cases) < MAX_CASES:
        cases.append(case("正向", "对照路径一致",
                          f"在对照路径执行同一操作（{b['contrast'][:60]}）",
                          "对照路径行为与缺陷单记录一致", "R-对照"))
    return cases[:MAX_CASES], asks
