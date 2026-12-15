# -*- coding: utf-8 -*-
"""两段式生成的第一段：把 PRD 章节切成「测试点大纲」（每条带行号出处）。

为什么要先出大纲：一次让模型从 2 万字正文直出 40~60 条用例，模型会漏掉中间那些
「导出要带筛选项」「永久效期」「复制按钮」的规则句——不是没看见，是没排优先级。
先按原文顺序切出测试点（主流程每步 / 每个异常分支 / 每条规则），再逐点展开用例，
漏点就能按 TP 编号点出来，而不是靠生成完再 2-gram 猜覆盖率。

**这一层只做切分，不做判断**：不猜页面名、不补需求没写的行为、不认任何业务词。
测试点的原文从 PRD 直接来，出处就是 `章节号#L行号`，评审时可以逐条回原文核对。
"""

from __future__ import annotations

import re

# 行首编号：1. / 1、/ 1) / 1） / （1）
_STEP_NO = re.compile(r"^\s*(?:[（(]?(\d{1,2})[.、)）])\s*")

# 分类判据只用通用语言标记，不放业务词（换项目不改这里）。
_KIND_RULES = (
    ("异常分支", re.compile(
        r"异常|失败|不允许|不可|不能|拦截|校验|超时|超限|上限|为空|必填|重复|冲突|"
        r"越权|无权限|提示|报错")),
    ("交互规则", re.compile(
        r"必须|应当|需要|应|仅|只允许|最多|至少|不少于|不超过|有效期|永久|导出|"
        r"复制|通知|权限|排序|筛选|默认|自动")),
)

# 章节里的小标题（`4.2.6 字段与业务规则`）不单独成测试点，只用来标注后续归属。
_HEADING = re.compile(r"^\s*(\d+(?:\.\d+)+)\s*(\S.{0,30})$")
# 图片说明/注释行不当作测试点；表格行要解析（工具栏/状态反馈/字段规则大量在表里）。
_NOISE = re.compile(r"^\s*(?:图片|图\d|表\d|注[:：])")
# 表格分隔行与表头行：`|---|`、`| 字段 | 类型 |`（没有规则语义）。
_TBL_SEP = re.compile(r"^\s*\|?\s*:?-{2,}")
# 通用 UI 段落前缀：工具栏/查询区/列表区/状态与反馈/交互规则等，整段都是规则。
_SECTION_RULE = re.compile(
    r"^\s*(?:工具栏|查询区|筛选区|操作区|列表区|状态与反馈|状态反馈|交互规则|"
    r"按钮|表单规则|校验规则|提示文案|权限要求|字段规则|业务规则)[:：]")

_KIND_ORDER = ("主流程", "异常分支", "交互规则", "说明")


def _kind_of(text: str, numbered: bool) -> str:
    for kind, pat in _KIND_RULES:
        if pat.search(text):
            return kind
    return "主流程" if numbered else "说明"


def build(chapter_text: str, chapter_no: str = "") -> list[dict]:
    """切测试点。返回 [{id, kind, title, src, heading}]，顺序即 PRD 原文顺序。"""
    points: list[dict] = []
    heading = ""
    rule_section = False
    lines = str(chapter_text or "").splitlines()
    for i, raw in enumerate(lines, start=1):
        line = raw.strip()
        if not line or _NOISE.match(line):
            continue
        if chapter_no and (line == chapter_no or line.startswith(chapter_no + " ")):
            rule_section = bool(re.search(r"验收|规则|异常|权限|业务规则|字段", line))
            continue
        if line.startswith("|"):
            # 表格数据行（跳过表头与分隔行）按单元格拼成规则句抽 TP。
            if _TBL_SEP.match(line):
                continue
            nxt = lines[i].strip() if i < len(lines) else ""
            if _TBL_SEP.match(nxt):
                continue                # 下一行是分隔线 → 当前行是表头
            cells = [c.strip() for c in line.strip("|").split("|")]
            body = " / ".join(c for c in cells if c and c not in ("—", "-", "√"))
            if len(body) < 6:
                continue
            kind = _kind_of(body, True)
            points.append({"id": f"TP-{len(points) + 1:02d}", "kind": kind,
                           "title": body[:60], "heading": heading,
                           "src": f"{chapter_no}#L{i}" if chapter_no else f"#L{i}"})
            continue
        m_head = _HEADING.match(line)
        if m_head:
            heading = f"{m_head.group(1)} {m_head.group(2)}".strip()
            continue
        m_no = _STEP_NO.match(line)
        numbered = bool(m_no)
        body = _STEP_NO.sub("", line) if numbered else line.lstrip("-—*· ").strip()
        if len(body) < 6:
            continue                    # 纯标签行（"①"、单个字段名）不成测试点
        kind = _kind_of(body, numbered)
        if _SECTION_RULE.match(line):
            kind = "交互规则"          # 工具栏/状态反馈/交互规则段落整段入大纲
        in_rule = rule_section or bool(re.search(r"验收|规则|异常|权限|业务规则|字段", heading))
        if in_rule and kind == "说明":
            kind = "交互规则"          # 验收/规则/异常章节的自然段整段都是规则
        if kind == "说明" and not numbered and not in_rule:
            continue                    # 没编号也不是规则句：不进大纲，避免噪音
        points.append({"id": f"TP-{len(points) + 1:02d}", "kind": kind,
                       "title": body[:60], "heading": heading,
                       "src": f"{chapter_no}#L{i}" if chapter_no else f"#L{i}"})
    return points


def render(points: list[dict], limit: int = 80) -> str:
    """渲染成喂给模型的清单块（system 里不放这个，user/工具返回才放，保缓存）。"""
    if not points:
        return ""
    lines = ["## 测试点大纲（逐点展开用例，禁止漏点；括号内是 PRD 出处）",
             "落库时每条用例的备注写清覆盖的 TP 编号（如 TP-03；一条用例可覆盖多个），"
             "没被任何用例覆盖的点会在 write_cases 结果里被逐条点名。"]
    # 默认关：2026-12-14 D0 两轮只是「软覆盖缺口数」下降（17/12 → 10/8），规则级台账
    # 没证明真覆盖提升 → 等 rD0v2 验真再决定。设 1 才开（只多一行，不进 system prompt）。
    if str(__import__("os").environ.get("TESTPLATFORM_TP_EXPAND") or "").strip() == "1":
        lines.append("硬要求：每个 TP 至少 1 条用例，备注以 TP-xx 开头；"
                     "多个 TP 合并成一条视为漏点。")
    if any(p.get("kind") == "规则契约" for p in points):
        lines.append("规则契约点（TP-Rxx）每条必须至少 1 条用例直接断言结果；"
                     "做不到就在备注写【待确认】：原因。")
    for p in points[:limit]:
        lines.append(f"- {p['id']} [{p['kind']}] {p['title']}（{p['src']}）")
    if len(points) > limit:
        lines.append(f"- 其余 {len(points) - limit} 条按原文顺序自取")
    return "\n".join(lines)


def counts(points: list[dict]) -> dict:
    out = {k: 0 for k in _KIND_ORDER}
    for p in points:
        out[p["kind"]] = out.get(p["kind"], 0) + 1
    return out
