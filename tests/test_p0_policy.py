"""G2 与优先级口径的一致性（纯查询模块不该被逼着标 P0）。

真实问题（2026-11-01 实测 P0 占比 24%）：旧 G2 要求「每个模块必须有正向 P0」，
和第二节判定表「读操作标 P2」直接对撞。纯查询模块无论怎么写都被拦，模型只能
把查询抬成 P0 来交差——P0 于是变成「一半用例都是 P0」，优先级失去区分度。

新口径：主路径必须有（阻断）；档位看模块有没有关键写路径——
有 → 必须 P0（阻断）；没有（纯读）→ P1 即合规，全 P2 只提示。
"""

from core.generator import gate


def _case(title, steps="1、点击「查询」", exp="1、列表刷新", prio="P2",
          module="车辆查询"):
    return {"用例标题": title, "前置条件": "已登录且具备车辆查询菜单权限",
            "测试步骤": steps, "预期结果": exp, "优先级": prio, "备注": "",
            "页面菜单": "车辆查询", "测试结果": "", "截图": "", "模块": module}


def _section(*cases):
    return gate._p0_section({cases[0]["模块"]: list(cases)})


# ---------------------------------------------------------------- 纯读模块
def test_read_only_module_passes_with_p1_main_path():
    sec = _section(_case("【正向】按车牌号查询车辆", prio="P1"),
                   _case("【边界】车牌号为空时列表为空"))
    assert sec["ok"] is True, sec["issues"]
    assert sec["issues"] == []
    assert sec["read_only"] == ["车辆查询"]


def test_read_only_module_all_p2_only_warns():
    sec = _section(_case("【正向】按车牌号查询车辆", prio="P2"),
                   _case("【异常】未登录查询跳转登录页"))
    assert sec["ok"] is True                       # 不阻断
    assert sec["warnings"] and sec["warnings"][0]["code"] == "G2w"


def test_read_only_module_without_main_path_blocks():
    sec = _section(_case("【异常】未登录查询跳转登录页"),
                   _case("【边界】车牌号为空"))
    assert sec["ok"] is False
    assert any("缺正向主路径" in i["detail"] for i in sec["issues"])


def test_pure_read_module_is_not_forced_to_p0():
    """核心回归：旧规则会把这条判成 G2 阻断，逼模型把查询标 P0。"""
    res = gate.run_gate([_case("【正向】按车牌号查询车辆", prio="P1"),
                         _case("【边界】车牌号为空时列表为空")], "ui")
    assert "G2" not in res["by_rule"]
    assert res["sections"]["P0主路径"]["ok"] is True


# ---------------------------------------------------------------- 写模块
def test_write_module_main_path_must_be_p0():
    sec = _section(_case("【正向】新增车辆档案并提交保存",
                         steps="1、点击「新增」\n2、点击「提交」", prio="P1"))
    assert sec["ok"] is False
    assert any("关键写路径" in i["detail"] for i in sec["issues"])


def test_write_module_with_p0_main_path_passes():
    sec = _section(_case("【正向】新增车辆档案并提交保存",
                         steps="1、点击「新增」\n2、点击「提交」", prio="P0"),
                   _case("【异常】提交时字段为空被拦截",
                         steps="1、点击「提交」"))
    assert sec["ok"] is True, sec["issues"]


def test_mixed_module_counts_as_write():
    """同一模块里既查询又提交 → 按写模块要求，主路径必须 P0。"""
    sec = _section(_case("【正向】查询后导出列表", prio="P1"),
                   _case("【正向】批量导入车辆数据并提交",
                         steps="1、上传「车辆模板」\n2、点击「提交」", prio="P1"))
    assert sec["ok"] is False
    assert any("关键写路径" in i["detail"] for i in sec["issues"])


# ---------------------------------------------------------------- 与 G4 不打架
def test_read_main_path_p1_is_not_a_priority_violation():
    """读操作升档是允许的：G4 只拦「标低」，不能把 P1 读用例判成口径错。"""
    case = _case("【正向】按车牌号查询车辆", prio="P1")
    from core.generator import dimensions as dim
    assert dim.priority_issues(case) == []


def test_multi_module_section_lists_read_only():
    sec = gate._p0_section({
        "车辆查询": [_case("【正向】查询车辆", prio="P1")],
        "机型档案": [_case("【正向】新增机型并保存",
                           steps="1、点击「提交」", prio="P0", module="机型档案")],
    })
    assert sec["ok"] is True
    assert sec["read_only"] == ["车辆查询"]
    assert sec["count"] == 2
