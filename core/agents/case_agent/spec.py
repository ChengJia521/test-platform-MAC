"""testcase-standard 的固定格式、规范校验与三种格式写出（统一门面）。

实现按依赖方向拆成三层，本文件只做出口，调用点与单测的既有引用一律不变：

- `spec_def`       常量：10 列定义、规则码、样式、别名词表（无逻辑）
- `spec_normalize` 归一化（别名补位/标题前缀/模块归属）+ 规范校验（纯内存）
- `spec_io`        写出 xlsx / 读回 / docx / markdown

2026-11-01 拆分前这里是 403 行一个文件（超单文件 300 行红线）。拆开后
`from core.agents.case_agent import spec` + `spec.write_workbook(...)`、
`spec.SPEC_RULES` 这类 20 多处引用零改动——门面保留全部同名符号。

格式来源：testcase-standard §3.1 / §3.2 / §3.6。
「用例编号」是平台列：由 write_workbook 按模块自动编号（UI-001 / API-001），
模型不产出该字段，也不参与「缺少必填列」校验。
"""

from __future__ import annotations

# 常量（spec_def）
from core.agents.case_agent.spec_def import (ID_COL, KIND_PREFIX,  # noqa: F401
                                             MAX_TITLE_LEN, MODULE_KEY,
                                             PRIORITIES, REQUIRED_COLS,
                                             RUNTIME_COLS, SPEC_RULES,
                                             STANDARD_COLS, TITLE_PREFIXES)

# 归一化与规范校验（spec_normalize）
from core.agents.case_agent.spec_normalize import (  # noqa: F401
    group_by_module, is_blank, normalize, sheet_name, spec_check, spec_issues)

# 写出 / 读回 / 格式转换（spec_io）
from core.agents.case_agent.spec_io import (assign_ids, read_workbook,  # noqa: F401
                                            style_sheet, to_docx, to_markdown,
                                            write_workbook)

__all__ = [
    # 常量
    "STANDARD_COLS", "ID_COL", "REQUIRED_COLS", "KIND_PREFIX", "MODULE_KEY",
    "RUNTIME_COLS", "TITLE_PREFIXES", "PRIORITIES", "MAX_TITLE_LEN", "SPEC_RULES",
    # 归一化与校验
    "normalize", "is_blank", "sheet_name", "group_by_module", "spec_issues",
    "spec_check",
    # 写出
    "style_sheet", "assign_ids", "write_workbook", "read_workbook", "to_docx",
    "to_markdown",
]
