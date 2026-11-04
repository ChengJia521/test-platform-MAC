"""呈现层护栏：canvas / 自定义控件里的元素，UI 自动化没有可定位元素。

背景（2026-11-01 全量 98 条真机，4 条同源失败）：用例要求「悬浮××图标」「点击回放【播放】」「拖动时间轴到某个节点」，生成器把它们当普通控件翻译成
`get_by_role("button", name="播放")` / `get_by_role("slider")`，执行时一律
30 秒超时——这层图形和时间轴都是 canvas 画的，DOM 里没有这些 role，页面文案里也没有
这些字（快照可证）。

判据只认语言模式 + 页面证据，不认业务词：
1. **呈现层对象 + 视觉动作**（图标/画布/浮层… 配 悬浮/拖拽/缩放…）→ 只能靠
   坐标点，平台测不到；
2. **自定义控件名**（时间轴/进度条/滑块/播放/暂停/倍速）→ 不是原生控件，
   role 取不到；
3. 但**页面快照里出现过该名词**就放行：说明它是真实可读元素（例如真有个按钮
   写着「播放」），不能因为名字像 canvas 就误判；
4. 无项目上下文（离线/单测）放行——没有证据时不自作聪明（与 page_evidence 同口径）。
"""

from __future__ import annotations

import re

# 呈现层对象：指向「画在画布里的一张图」，不是 DOM 元素
_OBJ_RE = re.compile(r"图标|画布|canvas|浮层|浮窗|热区|覆盖层|色块|图层", re.I)
# 只能靠坐标完成的动作
_ACT_RE = re.compile(r"悬浮|悬停|拖拽|拖动|拖到|滑动|滚轮|缩放|双指|长按")
# 自定义控件名：外观像控件，role 拿不到（真机证据：role=slider / button 均未命中；
# 「复位」2026-11-02 真机 run 165727 test_04：role=button name=复位 15s 超时）
_WIDGET_RE = re.compile(r"时间轴|进度条|滑块|播放|暂停|倍速|倍数|快进|拖动条|复位|回退")
# 名词类（决定「这是什么」），动词不参与证据核对
_NOUN_RE = re.compile("|".join((_OBJ_RE.pattern, _WIDGET_RE.pattern)), re.I)


def _nouns(text: str) -> list[str]:
    """命中的名词类护栏词（按出现顺序去重）。"""
    seen: list[str] = []
    for m in _NOUN_RE.finditer(str(text or "")):
        if m.group(0) not in seen:
            seen.append(m.group(0))
    return seen


def reason(text: str, project: str = "") -> str:
    """该步骤是否踩在呈现层上：是则返回原因（写进 TODO），否则空串。"""
    s = str(text or "")
    if not s:
        return ""
    # 「图标/浮层」必须配视觉动作才算 canvas 内操作：单纯「点击导出图标」可能
    # 有 aria-label，不归本闸管；自定义控件名（播放/时间轴）单独成立。
    on_canvas = bool(_OBJ_RE.search(s) and _ACT_RE.search(s))
    if not (on_canvas or _WIDGET_RE.search(s)):
        return ""
    words = _nouns(s)
    if not words:
        return ""
    from core.ui import page_evidence as _ev
    proj = project or _ev._project()
    if not str(proj or "").strip():
        return ""                       # 无项目上下文：无从取证，放行
    if any(_ev.has(w, proj) for w in words):
        return ""                       # 页面上真有这些字 → 普通元素，放行
    return ("呈现场景（%s）没有可定位元素：快照查无此词，属 canvas/自定义控件"
            % "/".join(words[:3]))


def expect_reason(text: str, project: str = "") -> str:
    """预期句的呈现层判定（断言侧）：句中出现呈现层名词且快照查无此词即命中。

    与 `reason()`（动作侧）的区别：断言不需要动作动词配对——「浮窗展示关键字段」
    没有悬浮动词，但断言对象画在 canvas 里，DOM 文本断言必然落空
    （2026-11-01 全量 4 条同源失败的另一半根因）。命中 → 断言降级为
    TODO + 截图证据，不产出 DOM 文本断言。
    """
    s = str(text or "")
    if not s or not (_OBJ_RE.search(s) or _WIDGET_RE.search(s)):
        return ""
    words = _nouns(s)
    if not words:
        return ""
    from core.ui import page_evidence as _ev
    proj = project or _ev._project()
    if not str(proj or "").strip():
        return ""                       # 无项目上下文：无从取证，放行
    if any(_ev.has(w, proj) for w in words):
        return ""                       # 页面上真有这些字 → 可 DOM 断言，放行
    return ("预期断言对象（%s）在 canvas/自定义控件内：快照查无此词，DOM 断言落空，"
            "留待人工比对截图证据" % "/".join(words[:3]))
