# -*- coding: utf-8 -*-
"""业务覆盖终检：PRD 要求 A/I/S 维度但本批 0 条时，不得 ready。"""

from core.generator import delivery_verdict as dv
from core.generator import dimensions as dm

_REQ = """
## 权限与安全要求
- 角色权限矩阵：仅管理员可新增订单。
- 重复提交同一订单需幂等处理，防止重复生成。
- 输入内容需防 XSS 注入，敏感信息脱敏展示。
"""


def _case(title, steps, exp, pid="P0"):
    return {"用例编号": "UI-001", "用例标题": title, "前置条件": "已登录",
            "测试步骤": steps, "预期结果": exp, "优先级": pid, "备注": ""}


def test_requirement_dims_reads_prd_keywords():
    dims = dm.requirement_dims(_REQ)
    for d in ("A", "I", "S"):
        assert d in dims


def test_missing_dim_reported_and_not_ready():
    cases = [_case("【正向】新增订单", "1、填写订单并提交。",
                   "1、订单新增成功，列表出现该订单。")]
    v = dv.verdict(cases, _REQ)
    miss = v["metrics"]["dim_endcheck"]["missing"]
    for d in ("A", "I", "S"):
        assert d in miss
    assert any("维度终检" in r for r in v["reasons"])
    assert v["level"] != "ready"


def test_dim_text_lists_zero_and_covered():
    cases = [_case("【正向】新增订单", "1、填写订单并提交。",
                   "1、订单新增成功，列表出现该订单。")]
    txt = dv.dim_text(cases, _REQ)
    assert txt.startswith("维度终检")
    assert "A 0" in txt and "未覆盖维度" in txt
    full = [_case("【正向】新增订单", "1、填写订单并提交。",
                  "1、订单新增成功，列表出现该订单。"),
            _case("【异常】无权限访问", "1、用无权限账号点击新增订单。",
                  "1、提示无权限，操作被拦截。", "P1"),
            _case("【异常】重复提交幂等", "1、连续两次点击提交。",
                  "1、只生成一条订单，无重复提交。", "P1"),
            _case("【异常】XSS 注入", "1、标题输入脚本注入串并提交。",
                  "1、脚本被转义，敏感信息脱敏展示。", "P1")]
    txt2 = dv.dim_text(full, _REQ)
    assert "未覆盖维度" not in txt2
