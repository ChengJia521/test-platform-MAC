import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.generator import req_structure as rs

# 两种真实表头：冷链式与商用大数据式（列名完全不同，语义相同）
COLD = """功能说明：查询条件字段。
【表1】
| 字段名 | 类型 | 必填 | 长度 | 范围 | 默认值 | 校验规则 | 说明 |
|---|---|---|---|---|---|---|---|
| 车牌号 | 输入框 | 必填 | 8 | 省级简称+字母 | 空 | 格式校验 | 不区分大小写 |
| 车辆类型 | 下拉 | 选填 | - | 枚举 | 全部类型 | - | - |

最多返回 100 条，超过按车牌号升序取前 100 条。"""

BIZ = """查询条件字段：
【表1】
| 字段 | UI 控件 | 必填 | 取值/示例 | 说明 |
|---|---|---|---|---|
| 车牌号 | 输入框 | 必填 | 陕 YH0009 | 省级简称+地市字母+5位/6位号 |
| 车牌颜色 | 单选/下拉 | 必填 | 蓝色/黄色 | 系统可自动判断辅助填充 |"""

NO_STRUCT = "用户在车辆查询页面输入条件即可查询车辆实时位置，结果按更新时间倒序。"


def test_cold_header_maps_fields():
    st = rs.parse(COLD)
    names = [f["name"] for f in st["fields"]]
    assert names == ["车牌号", "车辆类型"]
    assert st["fields"][0]["control"] == "输入框"
    assert st["fields"][0]["value"] == "8"
    assert st["fields"][1]["default"] == "全部类型"
    assert any("最多返回 100 条" in r for r in st["rules"])


def test_business_header_maps_same_semantics():
    """表头叫「字段/UI 控件/必填/取值·示例」，与冷链式不同也必须认出来。"""
    st = rs.parse(BIZ)
    assert [f["name"] for f in st["fields"]] == ["车牌号", "车牌颜色"]
    assert st["fields"][1]["control"] == "单选/下拉"
    assert st["fields"][1]["value"] == "蓝色/黄色"


def test_no_table_degrades_without_inventing():
    st = rs.parse(NO_STRUCT)
    assert st["degraded"] is True
    assert st["fields"] == [] and st["rules"] == []
    assert rs.render(NO_STRUCT) == ""


def test_render_contains_no_placeholder_filler():
    out = rs.render(BIZ)
    assert "车牌号" in out and "控件=输入框" in out
    assert "页面无报错提示" not in out
