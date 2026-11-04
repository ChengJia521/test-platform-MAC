"""词表/别名统一叠加入口（开源通用化 C3，2026-10-30）。

一次 `apply(project)` 完成四件事：
1. step_vocabulary.use(project)      ← config/vocab_steps.json
2. data_scenario.use(project)        ← config/vocab_scenario.json
3. element_names.use(project)        ← config/vocab_names.json
4. locator_assert.use(project)       ← config/vocab_alias.json
然后把重建后的注入模板同步给消费方（locator_blocks.LOCATOR_HELPERS 与
script_generator 的按值引用），保证**本次生成**就吃到叠加结果。

设计约束：
- 各模块 use("")（或项目无配置文件）= 内置默认原样，生成产物与历史版本
  **逐字节一致**——这是所有单测还能全绿的底线；
- 叠加只影响生成期：并发两次不同项目的生成，先各自 apply 再构建即可；
- 全部懒加载 import，避免顶层循环依赖。
"""

from __future__ import annotations

__all__ = ["apply", "overlay_files"]


def overlay_files() -> dict:
    """词表叠加文件清单（给 init 脚手架与文档用）。"""
    return {
        "vocab_steps.json": "步骤白名单句式叠加（verbs/vocab/vague/examples）",
        "vocab_scenario.json": "上传场景词表叠加（words/patterns/labels/max_rows）",
        "vocab_names.json": "元素别名与开闸叠加（aliases/gates/icon_hints）",
        "vocab_alias.json": "断言行别名叠加（row_alias/row_threshold/field_alias）",
        "vocab_failure.json": "失败归因词表叠加（select_fields/panel_words）",
    }


def apply(project: str) -> None:
    """把项目词表叠加进各消费模块并同步派生常量。

    project 为空（或无配置文件）= 全部还原内置默认——这也是测试钩子。
    """
    from core.ui import data_scenario as _ds
    from core.ui import element_names as _en
    from core.ui import failure_taxonomy as _ft
    from core.ui import field_alias as _fa
    from core.ui import locator_assert as _la
    from core.ui import locator_blocks as _lb
    from core.ui import step_vocabulary as _sv

    _sv.use(project)
    _fa.use(project)
    _ds.use(project)
    _en.use(project)
    _la.use(project)
    _ft.use(project)
    _lb.rebuild()
    # script_generator 顶部 `from … import LOCATOR_HELPERS` 是按值引用，
    # 重建后必须回写，本次 generate 才能吃到新模板。
    import core.ui.script_generator as _sg
    _sg.LOCATOR_HELPERS = _lb.LOCATOR_HELPERS
