# -*- coding: utf-8 -*-
"""契约视图：聚合现有抽取，低置信项一律标待确认不可当断言。"""
from core.generator import contract_view as cv

_REQ = """
## 权限矩阵
| 操作/角色 | 管理员 | 普通员工 |
| --- | --- | --- |
| 新增订单 | √ | × |

## 状态流转
草稿 → 待审核 → 已完成

## 字段
- 订单号：必填，最多 20 个字符
- 备注：输入框，未写任何限制
"""


def test_low_confidence_items_all_pending():
    c = cv.build(_REQ)
    assert c["roles"]
    assert c["fields"]
    assert c["states"]
    low = [x for k in ("roles", "controls", "fields", "states", "chapters")
           for x in c[k] if x["confidence"] == "low"]
    assert low, "样例里应至少有一项低置信（未写限制的字段）"
    for it in low:
        assert it["status"] == "待确认"
        assert it["assertable"] is False
    assert set(id(x) for x in low) == set(id(x) for x in c["pending"])
    assert all(x["status"] == "待确认" for x in cv.pending(c))


def test_high_confidence_items_assertable():
    c = cv.build(_REQ)
    ok = [x for x in c["fields"] + c["roles"] if x["confidence"] == "high"]
    assert ok
    assert all(x["assertable"] and x["status"] == "已确认" for x in ok)
    a = cv.assertable(c)
    assert "管理员" in a["roles"]
    assert "订单号" in a["fields"]


def test_unknown_control_from_requirement_is_pending():
    c = cv.build("点击「神秘按钮」后列表刷新。")
    ctl = [x for x in c["controls"] if x["name"] == "神秘按钮"]
    assert ctl and ctl[0]["status"] == "待确认"
    assert ctl[0]["assertable"] is False
