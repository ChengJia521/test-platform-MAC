# -*- coding: utf-8 -*-
"""收尾阶段从「只报不改」改成可执行（2026-12-09）：后台语言删句/转待澄清 + 7 条交付判定。

判据只有一条：稿里「执行人做不下去、判不了 PASS/FAIL」的用例必须被改掉，或被打包成
逐条点名的不合格明细；只出一行统计（「40 条含后台实现语言…」）不算处理。
"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.agents.case_agent import sheets_checks as sc  # noqa: E402
from core.generator import backend_lang as bl  # noqa: E402


def _c(title: str, steps: str, exp: str, note: str = "") -> dict:
    return {"用例编号": "UI-001", "用例标题": title, "测试步骤": steps,
            "预期结果": exp, "备注": note}


def test_clean_drops_backend_expect_and_parks_unpaged_steps():
    a = _c("【正向】提交绑定", "1、点击【提交】",
           "1、提交后服务端校验所有人、现有绑定与车主长期许可。\n2、页面显示「绑定成功」")
    b = _c("【异常】篡改租户标识", "1、抓取列表查询请求，将租户标识参数改为租户 B 后重放",
           "1、页面显示无权限提示")
    cases, stat = bl.clean([a, b])
    assert stat["dropped"] == 1 and stat["parked"] == 1, stat
    # 预期：后台那句删掉，同条的页面结果留着
    assert "服务端" not in cases[0]["预期结果"]
    assert "页面显示「绑定成功」" in cases[0]["预期结果"]
    # 步骤做不出来的：整条转待澄清占位（ask_park 形态），不再当正式用例
    assert cases[1]["用例标题"].startswith("T-xx 待澄清：")
    assert cases[1]["预期结果"].startswith("1、需产品确认：")
    assert cases[1]["备注"].startswith("待产品确认：")
    assert "转待澄清 1 条" in bl.clean_line(stat)
    _, again = bl.clean([dict(c) for c in cases])
    assert again["dropped"] == 0 and again["parked"] == 0   # 幂等


def test_delivery_rows_flag_each_check_with_real_lines():
    cases = [
        _c("【正向】提交绑定", "1、点击【提交】",
           "1、提交后服务端校验所有人。\n2、页面显示「绑定成功」"),
        _c("【异常】抓包改请求", "1、抓取列表查询请求后重放", "1、页面显示无权限提示"),
        _c("【正向】空宾语", "1、点击【提交】", "6、页面显示，列表新增 1 行"),
        _c("【正向】七步", "1、a\n2、b\n3、c\n4、d\n5、e\n6、f\n7、g",
           "1、页面显示「x」"),
        _c("【正向】套话", "1、点击提交",
           "6、执行后界面按步骤所述响应，页面无报错提示。"),
        _c("【异常】否定式", "1、点击【提交】", "1、点击【提交】后页面无报错提示。"),
    ]
    rows = sc._delivery_rows(cases, {})
    assert rows[0][0] == "交付判定清单" and "合格" in rows[0][1], rows[0]
    head = rows[0][1]
    for frag in ("第1条 步骤可执行", "第2条 预期可判定", "第3条 一行一动作",
                 "第4条 预期无后台语言", "第5条 无套话/残句", "第7条 备注 ≤80 字"):
        assert frag in head, frag
    assert "不合格" in head and "合格" in head
    detail = " ".join(t for k, t in rows if k == "交付判定警示")
    for frag in ("第1条：第2条", "第2条：第3条", "第3条：第4条",
                 "第4条：第1条", "第5条：第5条"):
        assert frag in detail, (frag, detail)


def test_delivery_without_requirement_says_unchecked_not_pass():
    """没有需求原文时第 6 条报「未统计」，不许写成「合格」——出处无从判断。"""
    ok = _c("【正向】列表新增", "1、点击【提交】\n2、点击【确定】",
            "1、列表新增 1 行。\n2、该行状态显示已提交。", note="短备注")
    rows = sc._delivery_rows([ok], {})
    assert rows[0][1].startswith("合格 6/7 条"), rows[0][1]
    assert "第6条 引号内名称有出处：未统计" in rows[0][1]
    assert [k for k, _ in rows] == ["交付判定清单"]     # 全过/未统计都不出明细行
