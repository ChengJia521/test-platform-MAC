"""本平台真实动作的步骤翻译入口：切页签/双击/右键/悬浮/滚动/框选/拖动时间轴/
地图缩放/导出/回放倍速/勾选/地图与轨迹。

规则本体（正则/词表常量 + 各动作的模板函数 + 分发表）在 action_map.py，
这里只留对外入口 `translate()`——调用方（step_patterns）签名零改动。
"""

from __future__ import annotations

from core.ui.action_map import _HANDLERS


def translate(s: str) -> tuple[list[str], str] | None:
    """把一步翻译成 (语句行, 剩余片段)；不归本模块管则返回 None。"""
    text = str(s or "").strip()
    if not text:
        return None
    for fn in _HANDLERS:
        hit = fn(text)
        if hit:
            lines, rest = hit
            return lines, rest
    return None
