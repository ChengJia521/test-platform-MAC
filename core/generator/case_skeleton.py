# -*- coding: utf-8 -*-
"""用例骨架与待澄清占位（从 field_matrix 拆出，2026-11-03）。

四个补充层生成器（field_matrix / matrix_ext / special_matrix / dim_ext）
共用同一套用例骨架：10 列的字段名、步骤/预期的「1、2、」编号、备注、
页面菜单、以及生成期必须留空的两列。骨架放一处，各生成器只管内容。

单独成文件还有两个好处：
- 避免 field_matrix ↔ field_matrix_build 的循环导入；
- 骨架改动（加列、改编号规则）只改一处，不会四个生成器各改一遍而漂移。

act/res：动作按钮名与结果区措辞，由 `action_plan` 从**本段原文**推导。
不写死「保存」——查表页面点不到保存按钮，写死它会产出点不动按钮的假用例
（2026-11-03 真机评估：某项目 8 个章节里「保存」出现 0 次）。
"""

from __future__ import annotations

__all__ = ["case", "pending"]


def case(title: str, module: str, menu: str, steps: list[str],
          expects: list[str], prio: str, note: str = "",
          act: str = "查询", res: str = "结果") -> dict:
    """act = 动作按钮名，res = 结果区措辞。

    两者由 `action_plan` 从本段原文推导，**不再默认「保存」**：保存只是众多
    写动作之一，查表页面点不到这个按钮（2026-11-03 真机评估：8 个章节里
    「保存」出现 0 次，写死它导致 15/50 条用例点了不存在的按钮）。

    前置条件由 `pre_cond.build` 生成四要素（账号角色/数据起始状态/环境版本/
    入口路径）：原先统一写「已登录并进入 X 页」，换个人执行复现不了
    （2026-11-04：45 条用例 45 条栽在这一句上）。
    """
    from core.generator import pre_cond

    # body = 步骤+预期：数据起始状态要与正文用的数据同一条（2026-11-06）。
    _body = "\n".join(steps) + "\n" + "\n".join(expects)
    return {
        "用例标题": title,
        "前置条件": (pre_cond.build(module, menu, body=_body) if module
                     else "1. 账号与角色：未登记。\n2. 数据起始状态：无既有数据依赖。\n"
                          "3. 环境与版本：未登记。\n4. 入口路径：登录后进入目标页面。"),
        "测试步骤": "\n".join(f"{i}、{s}" for i, s in enumerate(steps, 1)),
        "预期结果": "\n".join(f"{i}、{e}" for i, e in enumerate(expects, 1)),
        "优先级": prio,
        "备注": note,
        "页面菜单": menu or "",
        "模块": module,
        # 生成阶段这两列必须留空，但列要在——否则 spec_check 会按「缺列」报 C1。
        "测试结果": "",
        "截图": "",
    }


def pending(name: str, question: str, module: str, menu: str,
             title_hint: str) -> dict:
    """T-xx 待澄清占位：不猜值、不硬断言，编号由 sheets 统一回填重排。"""
    return case(f"T-xx 待澄清：{title_hint}"[:60], module, menu,
                 [f"查看「{name}」的校验规则与提示文案。"],
                 [f"需产品确认：{question}"], "P2",
                 note=f"待产品确认：{question}")
