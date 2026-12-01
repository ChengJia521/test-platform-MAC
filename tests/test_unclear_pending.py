"""「没标全」回归：查无实据与不可判定的条目必须回写到用例备注。"""

from core.agents.case_agent import spec_io

REQ = "4.1 基础信息\n功能描述：用户进入基础信息页面后查看并编辑姓名、手机号与所属企业，保存成功后提示保存成功。\n"


def _case(**kw):
    c = {"用例标题": "编辑基础信息保存成功", "测试步骤": "进入基础信息页面，修改姓名后点击保存",
         "预期结果": "提示保存成功", "备注": "", "前置条件": "已登录"}
    c.update(kw)
    return c


def _run(cases, req):
    """按落盘顺序：先出追问项，collect_pending 之后再把标记写回备注。"""
    items, notes = spec_io._unclear_pending(cases, req, "")
    for c, note in notes:
        spec_io._mark_unclear(c, note)
    return items


def test_unknown_menu_is_marked_in_remarks():
    c = _case(页面菜单="虚构页面-详情")
    items = _run([c], REQ)
    assert "【待确认】菜单名「虚构页面-详情」" in c["备注"]
    assert any("菜单名查无实据" in i["question"] for i in items)


def test_v9_expectation_copy_is_marked():
    copy = "保存成功后页面提示保存成功"
    req = REQ + "页面提示保存成功并自动刷新当前列表数据，用户无需手动刷新即可看到最新结果。\n"
    c = _case(预期结果="保存成功后页面提示保存成功并自动刷新当前列表数据")
    items = _run([c], req)
    assert "照抄需求原文" in c["备注"]
    assert any("判不出" in i["question"] for i in items)


def test_marks_are_idempotent():
    c = _case(页面菜单="虚构页面-详情")
    _run([c], REQ)
    first = c["备注"]
    _run([c], REQ)
    assert c["备注"] == first


def test_write_workbook_keeps_marks_after_pending_numbers(tmp_path):
    """备注先被写成「T-01：…」，逐条标记必须追加在后面而不是被覆盖。"""
    path = str(tmp_path / "u.xlsx")
    c = _case(页面菜单="虚构页面-详情")
    meta = {"requirement": REQ, "project": ""}
    spec_io.write_workbook([c], path, "ui", meta=meta)
    # 用例自身没有 T-xx 编号时备注就是标记本身；有编号时标记追加在其后
    assert c["备注"].startswith(("T-", "【待确认】"))
    assert "【待确认】菜单名「虚构页面-详情」" in c["备注"]


def test_menu_guard_blanks_undeclared_entrance():
    """章节名 + 页面区块拼的入口要留空并标待确认，声明过的入口不许动。"""
    from core.agents.case_agent.case_marks import _menu_guard

    req = '触发方式（入口）：顶部导航"导出中心"入口。'
    bad = {"用例标题": "T1", "页面菜单": "资源可视 > 筛选区"}
    good = {"用例标题": "T2", "页面菜单": "导出中心"}
    assert _menu_guard([bad, good], req, "") == 1
    assert bad["页面菜单"] == ""
    assert "【待确认】" in bad["备注"]
    assert good["页面菜单"] == "导出中心"
