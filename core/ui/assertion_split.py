"""多分句断言编排：一句话里有多个可判定点，逐句出断言。

背景（2026-11-01 盘点）：2001 句预期里 713 句含「，/；」。整句送给规则时，
`assertion_map._deterministic` 的 `_STATUS_RE` 等分支都要求「整句 2~10 字且无标点」
（这是刻意的：长句里塞一句 `to_contain_text` 必假失败），于是整句落 TODO。
但这些句子往往**每个分句各自可判**：

    保存失败，弹出提示框，窗口保持打开
    ├─ 保存失败        → 状态文案断言
    ├─ 弹出提示框      → dialog 可见
    └─ 窗口保持打开    → dialog 可见（同一条，去重后合并）

实测：多分句 TODO 342 处里 37% 能靠拆句救回，且救回的多是**结构类**分句
（弹窗/页签/字段值），这些由 `assertion_struct` 负责。

三条纪律：
- **只在整句转不出时才拆**（`per_step` 里 `kind == "todo"` 才调）。整句能断说明
  规则已经处理好了，再拆只会让断言变碎、看不出作者原意。
- **括号/引号内不拆**：`提示「不支持，请联系管理员」` 拆开就断成两截假字面量。
- **同一条断言不重复**：`保存失败` 和 `窗口保持打开` 都可能落到同一个
  `to_be_visible()`，去重后只留一行（否则脚本里两条一模一样的 expect）。
"""

from __future__ import annotations

# 一句预期最多拆 5 段：再多就是叙述性长句，硬拆出来的断言也没有信息量。
_MAX_CLAUSES = 5
# 一句话最多出 4 条断言：再多单个 step 函数会顶到 step_guard 的 30 行上限。
_MAX_ASSERTS = 4
# 类别强弱：编排后的 kind 取最强的一档，避免「有确定性断言却被记成弱断言」。
_KIND_RANK = {"det": 6, "value": 5, "neg": 4, "text": 3, "url": 3,
              "llm": 2, "weak": 1}
_PAIRS = {"（": 1, "(": 1, "）": -1, ")": -1,
          "「": 1, "」": -1, "『": 1, "』": -1,
          "【": 1, "】": -1, "《": 1, "》": -1}
_BREAK = "，,；;"


def clauses(text) -> list[str]:
    """按「，；」切分句，括号/引号内的分隔符不切。返回去空后的列表。"""
    out: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in str(text or ""):
        if ch in _PAIRS:
            depth = max(0, depth + _PAIRS[ch])
            buf.append(ch)
            continue
        if depth == 0 and ch in _BREAK:
            seg = "".join(buf).strip()
            if seg:
                out.append(seg)
            buf = []
            continue
        buf.append(ch)
    seg = "".join(buf).strip()
    if seg:
        out.append(seg)
    return out


def orchestrate(text, module: str = "", step: str = "", one=None):
    """整句 todo 时的兜底：拆分成句，逐句转换后拼成多行断言。

    返回 `(code, kind, note)`；一句都转不出返回 `None`（让调用方保持原 TODO）。
    `one` 由调用方注入（`assertion_map.one`），避免本模块反向 import 造成循环。
    """
    if one is None:
        return None
    parts = clauses(text)
    if len(parts) < 2:
        return None                         # 单分句：拆无可拆，原样退回
    picked: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    for part in parts[:_MAX_CLAUSES]:
        code, kind, note = one(part, module=module, step=step)
        if kind == "todo" or not str(code or "").strip():
            continue
        flat = " ".join(str(code).split())
        if flat in seen:                    # 「弹出提示框」和「窗口保持打开」常常同一条
            continue
        seen.add(flat)
        picked.append((str(code), kind, part))
        if len(picked) >= _MAX_ASSERTS:
            break
    if not picked:
        return None
    best = max(picked, key=lambda r: _KIND_RANK.get(r[1], 0))[1]
    note = "分句编排（%d/%d 句可断）：%s" % (
        len(picked), len(parts), "；".join(p[:14] for _, _, p in picked))
    return "\n".join(c for c, _, _ in picked), best, note
