"""生成侧的「页面实测文案」查询工具。

独立成文件的原因与 `tools_fields.py` 一致：`tools.py` 贴着 300 行上限，而这里
只做一件事——把 `core/generator/page_texts` 的结果序列化给模型。

它补的是用例里最贵的一类缺口：**提示文案**。需求文档不写「空提交提示什么」，
模型只能标【待确认】，一半用例因此落不了地；而这些话探针早就采到了
（`data/kb/states/<项目>/`），此前只喂给断言层，用例生成侧看不到。
"""

from __future__ import annotations

from langchain_core.tools import tool

from core.agents.case_agent.tools_io import _dump, get_context
from core.generator import page_texts as _pt


def _proj() -> str:
    """当前生成的项目名（graph.run 开跑前登记；未登记为空 → 工具返回降级结果）。"""
    return str(get_context().get("project") or "").strip()


@tool
def page_texts(keyword: str = "") -> str:
    """查本项目页面上**实测出现过**的文案，重点是触发后才出现的提示语
    （空提交、非法输入、超长、区间越界、有效查询后的结果区字段名）。

    写「提示什么」「拦截后报什么」这类预期前先用它：查到的原文直接照抄进预期，
    **不要再标【待确认】**，这样用例才能被判为可执行。
    keyword 填你要写的字段名或动作名（如某字段名、某个按钮名），只返回相关的那几条；
    留空返回全部（可能被体积上限裁剪）。
    返回 ok=false 表示本项目没这类记录——**没采到不等于页面没有**，仍按需求原文写，
    文档也没写的文案继续用【待确认】占位，不要编造。
    """
    try:
        return _dump(_pt.summary(_proj(), keyword))
    except Exception as e:  # noqa: BLE001
        return f"[page_texts 失败] {type(e).__name__}: {e}"
