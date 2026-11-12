"""复合预期拆分：一句预期里其实压着两三个断言（只在整句抽不出断言的兜底）。

真实交付稿高频形态（2026-11-12 C 稿实测 135 句含逗号）：

    「页面地址为「/system/menu」，查询区展示「A」输入框与「B」下拉框」

两个分句各自可判定，整句一起送进规则链却抽不出任何字面量 → 整句落 TODO，
等于两条断言一起丢。本层按**引号外**的「，/；」切分，逐分句过同一条规则链，
必须**每个分句都能判定**才合并返回；有一句判不了就整句回退 TODO——半句断言
会让人以为整句都断过了，比留 TODO 更坏。

零业务词：只认标点与引号形态，任何项目直接复用。
"""
from __future__ import annotations

import re

MAX_PARTS = 4          # 超过 4 个分句的多半是长段落，硬拆会断出无意义片段
# 隐藏/否定类语义：规则链上没有「定位到某个容器再断它没有」的定向断言，
# 拆开只能断成「正文出现该词」——正好与句子相反，必假失败。整句交给单句规则。
_RISKY = re.compile(r"隐藏|不展示|不显示|不出现|未出现|不可见")


def parts(src: str) -> list[str]:
    """按引号外的逗号/分号切分（引号内的逗号属于控件名/取值，不切）。"""
    out: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in str(src or ""):
        if ch in "「『":
            depth += 1
        elif ch in "」』":
            depth = max(0, depth - 1)
        if ch in "，；;" and depth == 0:
            out.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    out.append("".join(buf))
    return [p.strip() for p in out if p.strip()]


def compound(src: str, module: str, step: str, one):
    """整句 → (断言代码, 类别, 说明)；不适用/有分句判不了时返回 None。

    `one` 是调用方的单句规则链入口（注入以避免循环 import）。
    """
    if _RISKY.search(str(src or "")):
        return None
    chunks = parts(src)
    if len(chunks) < 2 or len(chunks) > MAX_PARTS:
        return None
    lines: list[str] = []
    notes: list[str] = []
    for p in chunks:
        code, kind, note = one(p, module, step)
        if kind == "todo" or not code or str(code).lstrip().startswith("#"):
            return None                        # 有分句判不了：整句回退 TODO
        lines.append(code)
        notes.append(str(note or "")[:24])
    return ("\n".join(lines), "det",
            "复合预期按分句拆 %d 条断言（%s）" % (len(lines), "；".join(notes)))
