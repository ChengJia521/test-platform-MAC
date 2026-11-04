"""系统提示词各节的装配顺序。

从 `prompt_sections` 拆出来（那个文件顶到 300 行）。职责边界：
`prompt_sections` 只放**文本**，本模块决定「带哪些节、按什么顺序」，
`prompt` 负责渲染句式示例表并对外提供 SYSTEM_PROMPT。

会话型/模式型两节只在输入命中触发词时注入：常规单文档生成用不上它们，
常驻只会稀释注意力（还让系统提示词多 500 多字符）。各节编号写死在文本里，
跳过某一节不会让后面「按第十节核对」这类交叉引用错位。
"""

from __future__ import annotations

from core.agents.case_agent.prompt_methods import S3_DESIGN_METHODS
from core.agents.case_agent.prompt_sections import (
    S1_FIELDS, S2_PRIORITY, S3_MATRIX, S4_MAPPING, S5_MODULE, S6_COVERAGE,
    S7_DISCIPLINE, S8_ANTI_TEMPLATE, S9_DUAL_DOC, S10_CHECKLIST, S11_WORKFLOW,
    S12_SINGLE, S13_STOP,
)

# 章节顺序 + 是否常驻。会话型/模式型两节只在输入命中触发词时注入：
# 常规单文档生成用不上它们，常驻只会稀释注意力（还让系统提示词多 500 多字符）。
# 各节编号写死在文本里，跳过某一节不会让后面「按第十节核对」这类交叉引用错位。
_ORDER = (
    ("core", S1_FIELDS),
    ("core", S2_PRIORITY),
    ("core", S3_MATRIX),
    ("core", S3_DESIGN_METHODS),   # 3.2 设计方法选择
    ("core", S4_MAPPING),
    ("core", S5_MODULE),
    ("core", S6_COVERAGE),
    ("core", S7_DISCIPLINE),
    ("core", S8_ANTI_TEMPLATE),
    ("dual", S9_DUAL_DOC),
    ("core", S10_CHECKLIST),
    ("core", S11_WORKFLOW),
    ("single", S12_SINGLE),
    ("core", S13_STOP),
)

# 命中即注入：双文档模式看输入里有没有基线/变更标记，单条补生成看打回字样。
DUAL_DOC_TRIGGERS = ("本次发版改动", "完整需求 · 背景基线")
SINGLE_TRIGGERS = ("单条补生成",)


def body(dual: bool = False, single: bool = False) -> str:
    """拼提示词正文；dual/single 决定要不要带上那两节按需内容。"""
    keep = {"core"}
    if dual:
        keep.add("dual")
    if single:
        keep.add("single")
    return "\n".join(text for tag, text in _ORDER if tag in keep)


# 常规生成用的正文（不含按需两节）；全量正文 = body(True, True)。
BODY = body()
