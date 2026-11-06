# -*- coding: utf-8 -*-
"""预期列禁占位：把「（…以实测为准）」从预期里摘出去，模糊口径归待澄清（2026-11-06）。

## 为什么要有这一层（mac 侧交接 + 预期三原则 #2）

文案是**执行时才看得见**的东西。降级层（`fact_demote`）把查无出处的文案换成
「（文案以实测为准）」留在预期里，本意是诚实——但交付稿实测一批预期就挂着占位符：
评审看到的是一句「页面出现失败或降级提示（提示文案以实测为准）」，不知道执行完该
看什么；断言层拿到的是一段我们自己生产的字面量。

三原则早有定论：**预期只写可判定的事实，文案/口径缺口归备注/待澄清**。填得上的
（探针实测、配对步骤借值）上游已填；这一层管的是填不上还留在预期里的——

    摘掉占位符，留下可判定的谓语：「页面出现失败或降级提示（提示文案以实测为准）。」
    →「页面出现失败或降级提示。」+ 备注「提示文案需求未写，以实测为准」。

## 两类必须摘（mac -14 复审点名的两类）

- **嵌在别的词里**：`（拦截反馈文案以实测为准）`、`（提示文案以实测为准）`——
  早先正则只认「（文案以实测为准）」裸形态，前缀带字就漏摘，还留半截破句。
- **业务口径没写死**：`（拒绝整批还是只取前 100 行，以实测为准）`——这不是文案
  未知，是**规则本身没定**。这种不能留在预期（不是可验证行为），必须把模糊口径
  整段摘进待澄清备注，预期只留可判定事实（「页面给出上限提示」）。

判据只认占位符/模糊口径形态，不碰业务词；导航类占位（`页面名待确认` 等）由别处
处理，本层不碰。
"""

from __future__ import annotations

import re

__all__ = ["strip", "summary"]

# 占位/模糊口径两种形态：
#   形态 A：括号内含「以实测为准」（可能前缀带别的字，如「拦截反馈文案」）
#   形态 B：裸「以实测为准（…）」前导（如「文件名称结构以实测为准（需求未给示例）」）
# 导航类占位（含 页面/位置/菜单/入口/模块）排除——位置名摘掉会拆出残句，另治。
_PH = re.compile(
    r"[（(](?![^（）()]*?(?:页面|位置|菜单|入口|模块))"
    r"([^（）()]*?以实测为准[^（）()]*?)[）)]"
    r"|以实测为准\s*[（(]([^（）()]*)[）)]"
)
# 摘掉占位后，行内还残留的「二选一/或」类模糊谓语（如「被拒绝或被截断」），
# 它描述的是不确定的行为，与已摘走的口径是同一件事，一并清掉。
_HEDGE = re.compile(r"被拒绝或被截断|或被拒绝|或被截断|或截断|或拒绝")

# 摘掉后「这一行还剩什么」的判据：编号、引号、实质内容。
_NUM = re.compile(r"^(\s*)(\d+)\s*[、.．)）]\s*(.*)$")
_VOID = re.compile(r"[\s，,。；;、：:（）()「」\-—]+")


def _line_body(line: str) -> str:
    m = _NUM.match(line or "")
    return (m.group(3) if m else line) or ""


def _ambig(m) -> str:
    """从一处匹配里取出模糊口径原文（去掉「以实测为准」字样）。"""
    inner = m.group(1) if m.group(1) is not None else m.group(2) or ""
    inner = inner.replace("以实测为准", "").strip(" ，,。；;、：:")
    return inner


def _note_for(ambig: str) -> str:
    """模糊口径 → 备注写法：文案未知 vs 业务口径未定，两档。"""
    if re.search(r"文案|提示|名称|结构|反馈", ambig):
        return "提示文案需求未写，以实测为准"
    if ambig:
        return f"口径待澄清：{ambig}（需求未写死）"
    return "需求未写死，以实测为准"


def _clean(line: str) -> tuple[str, list[str]]:
    """摘占位/模糊口径 + 收拾残标点；返回 (清洗后行, 摘出的模糊口径列表)。"""
    ambigs: list[str] = []
    def _sub(mm: "re.Match") -> str:
        amb = _ambig(mm)
        if amb:
            ambigs.append(amb)
        return ""
    s = _PH.sub(_sub, str(line or ""))
    s = _HEDGE.sub("", s)                       # 清掉残留的二选一谓语
    s = s.replace("（ ）", "").replace("( )", "")
    s = re.sub(r"([，,、；;：:])(?:\s*[，,、；;：:])+", r"\1", s)
    s = re.sub(r"[，,、；;：:]\s*。", "。", s)
    s = re.sub(r"\s+([，,。；;：:）])", r"\1", s)
    return s.strip(), ambigs


def strip(cases: list[dict]) -> tuple[list[dict], dict]:
    """把预期里的文案占位符/模糊口径摘掉；返回 (用例, 统计)。只动「预期结果」一列。"""
    stats = {"stripped": 0, "lines": 0, "details": []}
    for c in cases or []:
        if not isinstance(c, dict):
            continue
        expect = str(c.get("预期结果") or "")
        if "以实测为准" not in expect and "待确认" not in expect:
            continue
        kept: list[str] = []
        dropped = 0
        all_amb: list[str] = []
        for ln in expect.splitlines():
            new, amb = _clean(ln)
            all_amb.extend(amb)
            body = _line_body(new)
            if _VOID.sub("", body):
                kept.append(new)          # 摘完还有实质内容 → 留
            else:
                dropped += 1              # 整行只剩占位符/标点 → 摘
        new_expect = "\n".join(kept)
        # 重排编号（摘行后会跳号）
        out, n = [], 0
        for ln in new_expect.splitlines():
            m = _NUM.match(ln)
            if m:
                n += 1
                out.append(f"{m.group(1)}{n}、{m.group(3).strip()}")
            else:
                out.append(ln)
        new_expect = "\n".join(out)
        if new_expect == expect:
            continue
        c["预期结果"] = new_expect
        note = str(c.get("备注") or "").strip()
        for amb in dict.fromkeys(all_amb):       # 去重保序
            add = _note_for(amb)
            if add not in note:
                note = (note + "；" if note else "") + add
        c["备注"] = note
        stats["stripped"] += 1
        stats["lines"] += dropped
        stats["details"].append(str(c.get("用例标题") or "")[:30])
    return cases, stats


def summary(stats: dict) -> str:
    n = int((stats or {}).get("stripped") or 0)
    if not n:
        return "预期无文案占位符"
    return (f"{n} 条预期的「（…以实测为准）」占位已摘除"
            f"（摘空 {int(stats.get('lines') or 0)} 行，模糊口径归备注待澄清）")
