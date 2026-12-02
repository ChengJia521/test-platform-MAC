import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.generator import case_prompt

TABLE = """查询条件字段：
| 字段 | UI 控件 | 必填 | 取值/示例 | 说明 |
|---|---|---|---|---|
| 车牌号 | 输入框 | 必填 | 陕 YH0009 | 不区分大小写 |"""


def test_prompt_carries_extracted_fields():
    _sys, user = case_prompt.build_prompt("车辆查询", TABLE, [], [], ["用例编号"], {})
    assert "结构化要素" in user and "车牌号｜控件=输入框" in user


def test_prompt_unchanged_when_no_structure():
    _sys, user = case_prompt.build_prompt("车辆查询", "用户在页面输入条件查询结果。", [], [], ["用例编号"], {})
    assert "结构化要素" not in user


def test_switch_off_keeps_prompt_plain(monkeypatch):
    monkeypatch.setenv("REQ_STRUCTURE_OFF", "1")
    _sys, user = case_prompt.build_prompt("车辆查询", TABLE, [], [], ["用例编号"], {})
    assert "结构化要素" not in user
