"""生成侧的「真实页面字段」查询工具。

独立成文件的原因：`tools.py` 已经贴到 300 行上限，而这个工具只做一件事——
把 `core/generator/page_fields` 的结果序列化给模型，没有别的逻辑。

它存在的意义：需求文档常只写字段名、不写长度/格式/必填，于是这些规格全被标成
【待确认】。页面侦察把这些信息（含占位符里的区间，如「请输入5-10000内的正整数」）
抓下来了，工具把它按需喂给模型，不必常驻提示词。
"""

from __future__ import annotations

from langchain_core.tools import tool

from core.agents.case_agent.tools_io import _dump, get_context
from core.generator import page_fields as _pf


def _proj() -> str:
    """当前生成的项目名（graph.run 开跑前登记；未登记为空 → 工具返回空清单）。"""
    return str(get_context().get("project") or "").strip()


@tool
def page_fields(page: str = "") -> str:
    """查本项目真实页面侦察到的字段清单（字段名 / 控件类型 / 是否必填 /
    占位符里的规格提示）。

    需求只写了字段名、没写长度/格式/必填时用它对齐真实界面，能把
    「规格缺失」从【待确认】里救回来。
    page 留空 = 本项目全部已侦察页面；给页面名或页签/面板名（如「查询」
    「历史轨迹」）只看匹配的那部分。
    返回 ok=false 表示本项目还没侦察过——此时按需求文档原文写字段名，
    文档没写的规格标【待确认】，不要编造。
    """
    try:
        return _dump(_pf.summary(_proj(), page))
    except Exception as e:  # noqa: BLE001
        return f"[page_fields 失败] {type(e).__name__}: {e}"
