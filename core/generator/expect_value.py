# -*- coding: utf-8 -*-
"""「（文案以实测为准）」占位里其实有真值：从**配对步骤**把它借回来（2026-11-06）。

## 为什么

模型有时不写具体值，直接写「页面展示已上传文件名（文案以实测为准）」「「某字段」
输入框显示（文案以实测为准）」。可那个值就在同一节的步骤里（「上传「XX模板.xlsx」」
「输入「某字段」「XX123」」）——这是模型自己刚写下的，不是外部知识。

不借的代价：一句本来能跑 `to_contain_text("XX模板.xlsx")` 的预期落进 TODO，执行
人只能去猜文件名；借了，它立刻变成可判定断言，且**不引入任何新事实**。

## 凭什么敢借

用例的「步骤 ↔ 预期」一一对应是平台的硬约束（`spec_io` 校验、`expect_subject`
也按同一假设补主语）。所以「第 3 步上传了 F」→「第 3 句预期说页面展示了上传的文件名」
里的文件名只能是 F。判据还要求：

- 占位必须是「（文案以实测为准）」，且紧跟值位动词（显示/回显/为）或「文件名」；
- 步骤里该值**唯一**出现，出现两个候选就放弃（宁可留 TODO，也不猜）。

不碰其他形态的占位：页面名、提示文案不知道就是不知道，借不到。
"""

from __future__ import annotations

import re

__all__ = ["fill", "summary"]

# 值位：占位前面是这些词，说明该位置应当是一个**取值**，而不是一句提示文案。
_VALUE_SLOT = re.compile(r"(显示|回显|展示|为|是)\s*（文案以实测为准）")
# 文件名位：模型写「已上传文件名（文案以实测为准）」，值 = 步骤里上传的那个文件。
_FILE_SLOT = re.compile(r"(?:文件名|文件|附件)\s*(?:为|是|显示)?\s*（文案以实测为准）")
# 步骤里的取值来源：上传/输入/选择/设置。
_PICK = [
    re.compile(r"(?:上传|导入|选择|添加附件)\s*[「『]([^」』]{2,60})[」』]"),
    re.compile(r"(?:输入|填入|填写|键入|录入)\s*(?:[「『][^」』]{1,20}[」』])?\s*"
               r"[「『]([^」』]{1,40})[」』]"),
    re.compile(r"(?:设置为|设为|改为|选为|选择)\s*(?:[「『][^」』]{1,20}[」』])?\s*"
               r"[「『]([^」』]{1,40})[」』]"),
]
_ROW = re.compile(r"^\s*(\d+)\s*[、.．)）]\s*")
NUM = "（文案以实测为准）"


def _step_by_no(steps: str, no: int) -> str:
    """取步骤里第 no 项（没有编号时整段返回）。"""
    lines, cur = [], None
    for ln in str(steps or "").splitlines():
        m = _ROW.match(ln)
        if m:
            cur = int(m.group(1))
            lines.append((cur, ln[m.end():]))
        elif cur is not None:
            lines.append((cur, ln))
    for n, body in lines:
        if n == no:
            return body
    return "" if lines else str(steps or "")


def fill(cases: list[dict]) -> tuple[list[dict], dict]:
    """把「（文案以实测为准）」的值位占位，用配对步骤里的取值填回去。"""
    stats = {"filled": 0, "files": 0, "skipped": 0, "details": []}
    for case in cases or []:
        expect = str(case.get("预期结果") or "")
        if NUM not in expect:
            continue
        steps = str(case.get("测试步骤") or "")
        out, changed = [], False
        for line in expect.splitlines():
            m_row = _ROW.match(line)
            no = int(m_row.group(1)) if m_row else 1
            body = line[m_row.end():] if m_row else line
            step = _step_by_no(steps, no)
            if _FILE_SLOT.search(body):
                cand = {m.group(1) for m in _PICK[0].finditer(steps)} \
                    or {m.group(1) for m in _PICK[0].finditer(step)}
                if len(cand) == 1:
                    body = _FILE_SLOT.sub(f"「{cand.pop()}」", body, count=1)
                    stats["files"] += 1
                    changed = True
            elif _VALUE_SLOT.search(body):
                cand = {m.group(1) for p in _PICK for m in p.finditer(step)}
                if len(cand) == 1:
                    body = _VALUE_SLOT.sub(rf"\1「{cand.pop()}」", body, count=1)
                    changed = True
            out.append(f"{m_row.group(0) if m_row else ''}{body}")
        if changed:
            case["预期结果"] = "\n".join(out)
            stats["filled"] += 1
            stats["details"].append(str(case.get("用例标题") or "")[:30])
    return cases, stats


def summary(stat: dict) -> str:
    return (f"{stat.get('filled', 0)} 条用例的「（文案以实测为准）」由配对步骤的"
            f"取值补回（其中文件名 {stat.get('files', 0)} 处）")
