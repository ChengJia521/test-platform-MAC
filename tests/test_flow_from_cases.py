import sys
from pathlib import Path

from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.agents.case_agent import sheets_v32_pages as pg

CASES = [{"模块": "车辆实时位置查询", "用例编号": "UI-001",
          "测试步骤": "1、输入车牌号\n2、点击查询",
          "预期结果": "1、输入框显示车牌号\n2、列表显示该车实时位置"}]


def test_flow_derived_from_cases_when_prd_has_no_flow_table(monkeypatch):
    monkeypatch.setattr(pg._dv, "flow_list", lambda *_: [])
    wb = Workbook(); wb.remove(wb.active)
    pg.sheet_flow(wb, {"project": "商用大数据"}, CASES)
    ws = wb["核心流程"]
    assert ws.cell(2, 1).value == "F-01"
    assert "由用例步骤反推" in ws.cell(2, 2).value
    assert ws.cell(2, 4).value.count("→") == 2
    assert "待确认" not in ws.cell(2, 4).value


def test_flow_marks_missing_expectation_as_pending(monkeypatch):
    monkeypatch.setattr(pg._dv, "flow_list", lambda *_: [])
    wb = Workbook(); wb.remove(wb.active)
    pg.sheet_flow(wb, {"project": "商用大数据"},
                  [{"模块": "M", "测试步骤": "1、点击查询", "预期结果": ""}])
    assert "（预期待确认）" in wb["核心流程"].cell(2, 4).value
