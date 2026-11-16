# -*- coding: utf-8 -*-
"""编号句形态自愈：残句与「步骤/预期条数不等」（写盘前确定性修复）。

`expect_repair.polish` 的 E1~E6 只在步骤与预期**已逐条对齐**时动手：遇到
「4、页面展示」这种只剩引导词、没有宾语的编号句，E6 认不出；遇到步骤 2 条
预期 1 条，`align_expected` 按句末标点切不开就原样返回。这两类会一路活到交付稿：
评审看到的是一条没有断言的编号行，执行人不知道判 PASS 还是 FAIL。

修法只借**同一编号步骤里已经写明的动作**，不猜任何业务结果：

    「4、页面展示」 + 「4、点击【开始校验】」
        → 「4、点击【开始校验】后页面无报错提示。」

与 `expect_repair` E6 是同一条纪律：整句没有可观测落点时只补「任何动作都成立」
的最低判据，一个业务事实都不发明。取不到动作/形态判不准就原样留着（幂等），
交给门禁报，绝不用后处理把断言造出来。
"""

from __future__ import annotations

import re

__all__ = ["LINE_NUM", "lines", "body", "is_fragment", "fragment_positions",
           "repair"]

# 与 expect_repair._NUM_ANY 同口径：四种编号写法，放过「2.0 版本」这类小数。
LINE_NUM = re.compile(
    r"^\s*(?:[（(]\s*\d{1,3}\s*[)）]|\d{1,3}\s*(?:[、)）]|[.．](?!\d)))\s*")

# 只剩引导词、没有任何宾语的编号句。整句匹配，避免误伤「页面展示结果列表」。
_LEAD = re.compile(
    r"^(?:页面|界面|结果|列表|详情区|系统)?"
    r"(?:展示|显示|呈现|返回|提示|出现|响应|处理)?$")

# 任何动作都成立的最低可判定判据（与 expect_repair.ensure_observable 同口径）。
_MIN = "后页面无报错提示"
# 已带这类否定判据的行：同一动作再补一遍是重复填充（2026-11-16 交付稿里
# 「点击【查询】后页面无报错提示」连写多行，评审看不出判据在哪）。
_COVERED = re.compile(r"无报错|无接口报错|无空白页|无白屏")


def lines(text: str) -> list[str]:
    """按行拆、丢空白行。"""
    return [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]


def body(line: str) -> str:
    """去掉行首编号，其余原样（保留句末标点，便于幂等）。"""
    m = LINE_NUM.match(line)
    return line[m.end():].strip() if m else str(line).strip()


def is_fragment(text: str) -> bool:
    """编号句是否只剩引导词。≤7 字限制防止把正常短断言判成残句。"""
    b = body(text).rstrip("。；;，, /")
    return bool(b) and len(b) <= 7 and bool(_LEAD.fullmatch(b))


def fragment_positions(expected: str) -> list[int]:
    """预期里残缺编号句的 1-based 位置（供自查闸报同一把尺子）。"""
    return [i for i, ln in enumerate(lines(expected), 1) if is_fragment(ln)]


def _action(step: str) -> str:
    """从步骤行取动作文本；太短/太长/无编号都判不准，返回空。"""
    b = body(step).rstrip("。；;")
    if not LINE_NUM.match(str(step)) or len(b) < 4 or len(b) > 60:
        return ""
    return b


def _covered(action: str, existing: list[str]) -> bool:
    """该动作是否已被某条预期覆盖了「无报错」判据（幂等去重的判断依据）。"""
    key = re.sub(r"[\s，。；、【】「」]", "", action)
    if len(key) < 4:
        return False
    for ln in existing:
        flat = re.sub(r"[\s，。；、【】「」]", "", ln)
        if _COVERED.search(ln) and key in flat:
            return True
    return False


def repair(steps: str, expected: str) -> str:
    """返回修好的预期；判不准时原样返回（幂等：修好的文本再跑一次不变）。

    R1 残句：同编号步骤有明确动作 → 就地换成「<动作>后页面无报错提示」。
    R2 条数不等：预期少于步骤 → 每个缺位从对应步骤借动作补同一最低判据。
    只对缺位追加、不搬动已有预期：已有断言的语义归属是模型的事，机械搬动
    等于替它重写用例，风险远大于留着。
    """
    s, e = lines(steps), lines(expected)
    if not s or not e:
        return expected
    out = list(e)
    for i, line in enumerate(out):
        if is_fragment(line) and i < len(s):
            act = _action(s[i])
            if act:
                m = LINE_NUM.match(line)
                pre = m.group(0) if m else f"{i + 1}、"
                out[i] = pre + act + _MIN + "。"
    if len(out) < len(s):
        for i in range(len(out), len(s)):
            act = _action(s[i])
            if not act:
                break                       # 取不到就停，不硬凑条数
            if _covered(act, out):
                continue                    # 该动作已有无报错判据，不重复填充
            out.append(f"{i + 1}、{act}{_MIN}。")
    return "\n".join(out) if out != e else expected
