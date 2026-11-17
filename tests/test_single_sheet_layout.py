"""单 sheet 交付版式回归（2026-11-17 用户定稿）。

meta["layout"]=="single_sheet" 时 write_workbook 把所有用例写进一个「测试用例」
sheet，列序 用例编号/模块/页面菜单/优先级/用例标题/…；默认仍是一模块一 sheet。
锁定三件事：开关生效且默认零回归、读回不丢模块、自动换行/冻结/筛选齐全。
"""

import openpyxl

from core.agents.case_agent import spec


def _case(module, title="【正向】示例用例保存成功"):
    return spec.normalize([{
        "用例标题": title, "优先级": "P0", "模块": module,
        "页面菜单": "档案 > " + module,
        "前置条件": "已登录", "测试步骤": "1、点击【新增】",
        "预期结果": "1、保存成功", "备注": "备注文本",
    }])[0]


def test_single_sheet_layout_uses_dedicated_columns_and_reads_back(tmp_path):
    cases = [_case("模块甲"), _case("模块乙")]
    path = tmp_path / "single.xlsx"
    sheets = spec.write_workbook(cases, str(path), "ui",
                                 meta={"layout": "single_sheet"})

    assert list(sheets) == ["测试用例"]
    assert sheets["测试用例"] == 2

    wb = openpyxl.load_workbook(str(path))
    ws = wb["测试用例"]
    assert [c.value for c in ws[1]][:4] == ["用例编号", "模块", "页面菜单", "优先级"]
    assert [ws.cell(r, 2).value for r in (2, 3)] == ["模块甲", "模块乙"]
    assert [ws.cell(r, 1).value for r in (2, 3)] == ["UI-001", "UI-002"]
    assert ws.freeze_panes == "E2"
    assert ws.auto_filter.ref == "A1:K3"
    for col in ("A", "B", "C", "D", "E"):
        assert ws[f"{col}2"].alignment.wrap_text is True

    back = spec.read_workbook(str(path))
    assert [c["模块"] for c in back] == ["模块甲", "模块乙"]
    assert len(back) == 2


def test_default_layout_unchanged(tmp_path):
    cases = [_case("模块甲"), _case("模块乙")]
    path = tmp_path / "default.xlsx"
    sheets = spec.write_workbook(cases, str(path), "ui")
    assert set(sheets) == {"模块甲", "模块乙"}
    wb = openpyxl.load_workbook(str(path))
    assert [c.value for c in wb["模块甲"][1]][:2] == ["用例编号", "用例标题"]
