"""生成空白测试用例模板（10 列，与平台导出逐像素一致）。

为什么要脚本而不是手搓 xlsx：模板与平台输出必须是**同一套样式**，否则人工照着
模板写的用例导进平台会出现列宽/对齐不一致。这里直接复用 `spec_io.style_sheet`，
样式只有一处定义。

用法：`python scripts/make_case_template.py [输出路径]`
默认输出 `docs/standards/测试用例模板-10列.xlsx`（两页：填写说明 + 模板）。
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import openpyxl                                              # noqa: E402
from openpyxl.styles import Alignment, Font, PatternFill     # noqa: E402

from core.agents.case_agent import spec_io                   # noqa: E402
from core.agents.case_agent.spec_def import (                # noqa: E402
    STANDARD_COLS, _HEADER_FILL,
)

DEFAULT_OUT = os.path.join("docs", "standards", "测试用例模板-10列.xlsx")

# 示例只用占位词（菜单甲/控件乙），不写任何具体行业名词
_SAMPLES = (
    ("UI-001", "【正向】菜单甲-字段取值合法时查询成功",
     "1. 已登录系统\n2. 账号具备菜单甲权限",
     "1、进入「菜单甲」页面\n2、输入「控件甲」「A001」\n3、点击【查询】",
     "1、进入成功\n2、输入框显示「A001」\n3、列表展示 1 条匹配记录", "P0",
     "方法：场景法／需求 3.1", "菜单甲", "", ""),
    ("UI-002", "【异常】控件甲-必填项为空时提交被拦截",
     "1. 已进入「菜单甲」页面",
     "1、清空「控件甲」\n2、点击【提交】",
     "1、控件甲为空\n2、提示「控件甲不能为空」【待确认】", "P1",
     "方法：等价类（无效类）", "菜单甲", "", ""),
    ("UI-003", "【边界】控件甲-长度达到上限时可保存",
     "1. 已进入「菜单甲」页面",
     "1、在「控件甲」输入框输入 20 位字符\n2、点击【保存】",
     "1、输入框显示 20 位字符\n2、保存成功并提示「保存成功」【待确认】", "P1",
     "方法：边界值（上点）", "菜单甲", "", ""),
)

_NOTES = (
    ("列序", "字段", "填写规范"),
    ("1", "用例编号", "系统按模块自动编号（UI-001 / API-001），人工写用例时同样补这一列，同 sheet 内连续"),
    ("2", "用例标题", "【正向】/【异常】/【边界】+ 场景描述，动词开头，≤40 字"),
    ("3", "前置条件", "只写业务状态，不写环境准备；多条用「1. … 2. …」"),
    ("4", "测试步骤", "按「1、…」编号，一句一个动作，动词开头且带操作对象（「字段」/【按钮】）"),
    ("5", "预期结果", "与步骤一一对应；写具体文案、数值或状态，禁用「正常」「合理」"),
    ("6", "优先级", "P0 关键写路径／P1 其他写操作与异常边界／P2 读操作；写操作禁止标 P2"),
    ("7", "备注", "需求依据、设计方法名、实测结论；无则留空"),
    ("8", "页面菜单", "用例所属页面或菜单，与需求给出的模块名一致"),
    ("9", "测试结果", "执行阶段填写 pass / fail / block；生成时留空"),
    ("10", "截图", "截图名称或存放链接；生成时留空"),
)

_RULES = (
    ("覆盖要求", "8 维矩阵：N 正常 / B 边界 / T 类型 / E 异常 / A 权限 / D 依赖 / I 幂等 / S 安全。"
                 "一条用例只承担 1~2 维，按模块凑齐：P0 写路径 N/B/E + 需求里实有的维度取最典型 1~2 个"
                 "（不要求八维全铺），P1 N/B/E，P2 N/B。"),
    ("设计方法", "等价类（有效/无效类各一条）／边界值（上点、内点、离点±1）／决策表（多条件组合）／"
                 "状态转换（合法路径+非法跳转）／正交（多因素两两组合）／场景法（主路径+分支+恢复）／"
                 "错误推测（补漏）。有上下限必做边界值，有「当…且…」必做决策表，有状态流转必做状态转换。"),
    ("不臆造", "PRD 未写的提示文案、上限值、枚举值、精度规则一律不猜：预期写「提示…【待确认】」，"
               "并汇总进「待澄清清单」。" ),
    ("结构", "一个模块一个 sheet（「、」替换为「-」，≤31 字符，禁 \\ / ? * [ ] :）；表头第 1 行、冻结首行。"),
)


def _notes_sheet(ws) -> None:
    head = Font(name="微软雅黑", size=11, bold=True, color="FFFFFF")
    fill = PatternFill(fill_type="solid", fgColor=_HEADER_FILL)
    body = Font(name="微软雅黑", size=10, color="000000")
    ws.title = "填写说明"
    ws.append(("测试用例填写说明（10 列，与平台导出格式一致）",))
    ws["A1"].font = Font(name="微软雅黑", size=14, bold=True)
    ws.append(())
    ws.append(_NOTES[0])
    for row in _NOTES[1:]:
        ws.append(row)
    ws.append(())
    ws.append(("其他规则", "", ""))
    for k, v in _RULES:
        ws.append((k, v, ""))
    for row in ws.iter_rows(min_row=3, max_row=ws.max_row, max_col=3):
        for c in row:
            if c.row == 3 or (c.column == 1 and isinstance(c.value, str)
                              and c.value in ("其他规则",)):
                c.font, c.fill = head, fill
            elif c.font.size != 14:
                c.font = body
            c.alignment = Alignment(vertical="center", wrap_text=True,
                                    horizontal="left")
    ws.column_dimensions["A"].width = 12
    ws.column_dimensions["B"].width = 22
    ws.column_dimensions["C"].width = 90
    ws.freeze_panes = "A4"


def build(path: str = DEFAULT_OUT) -> str:
    wb = openpyxl.Workbook()
    _notes_sheet(wb.active)
    ws = wb.create_sheet("模板")
    for row in _SAMPLES:
        ws.append(list(row))
    ws.insert_rows(1)                 # 表头占第 1 行，示例从第 2 行起（style_sheet 会写表头）
    spec_io.style_sheet(ws)           # 表头 + 列宽 + 对齐 + 冻结，与平台导出一致
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    wb.save(path)
    return path


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_OUT
    print("已生成：%s" % build(out))
