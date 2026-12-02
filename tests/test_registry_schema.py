"""precondition 配置校验：key_applies 是字符串数组（2026-12-02）。"""
from core.registry_schema import validate_precondition


def test_key_applies_accepts_string_list():
    assert validate_precondition({"key_field": "车牌号", "key_value": "x",
                                  "key_applies": ["车辆"]}) == []


def test_key_applies_rejects_non_list_and_empty_items():
    assert validate_precondition({"key_field": "a", "key_value": "b",
                                  "key_applies": "车辆"})
    assert validate_precondition({"key_field": "a", "key_value": "b",
                                  "key_applies": ["车辆", " "]})
