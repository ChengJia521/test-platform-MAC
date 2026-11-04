"""设计方法节（Agent 主链用）：内容在 `core/generator/design_methods`。

单独留这个模块的原因：`prompt_order` 只负责「带哪些节、按什么顺序」，方法与纪律
的正文属于生成规则本身；而直连兜底链路（`core/generator/case_prompt`）也要用同一份，
所以真源放在 generator 层，这里只做一层包装，保证两条链路拿到逐字相同的方法表。

不在这里写业务词：方法表讲的是「有上下限就做边界值」这类语言模式，跨域通用。
"""

from __future__ import annotations

from core.generator.design_methods import section as _section

S3_DESIGN_METHODS = _section()

__all__ = ["S3_DESIGN_METHODS"]
