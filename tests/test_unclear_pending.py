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


def test_menu_guard_accepts_chapter_name_as_entry():
    """章节名（模块名）算入口基线：声明优先，没声明用章节名，页面区块不算。"""
    from core.agents.case_agent.case_marks import normalize_menu_column
    req = ("4.14 车辆画像\n触发方式（入口）：无。\n"
           "4.6 导出中心\n触发方式（入口）：顶部导航\"导出中心\"入口。")
    cases = [
        {"模块": "车辆画像", "页面菜单": "车辆画像",
         "步骤": "1. 经菜单「车辆画像」进入页面。"},
        {"模块": "导出中心", "页面菜单": "导出中心",
         "步骤": "1. 经菜单「导出中心」进入页面。"},
        {"模块": "车辆画像", "页面菜单": "车辆画像",
         "步骤": "1. 经菜单「冷库资源可视 > 筛选区」进入页面。"},
    ]
    normalize_menu_column(cases, req, "")
    assert cases[0]["页面菜单"] == "车辆画像"      # 章节名兜底放行
    assert "【待确认】" not in (cases[0].get("备注") or "")
    assert cases[1]["页面菜单"] == "导出中心"
    assert cases[2]["页面菜单"] == "车辆画像"      # 列没问题
    assert "【待确认】" in cases[2]["备注"]         # 正文入口点不进去


def test_no_page_module_cannot_borrow_chapter_name():
    """需求写「无独立页面」的单元，章节名兜底不许生效（否则凭空造入口）。"""
    from core.agents.case_agent.case_marks import normalize_menu_column
    req = ("4.41 平台消息与短信通知\n（5）页面与交互说明：无独立页面，用户可见表现为站内消息。"
           "\n4.6 导出中心\n触发方式（入口）：顶部导航\"导出中心\"入口。")
    cases = [{"模块": "平台消息与短信通知", "页面菜单": "平台消息与短信通知", "步骤": "1. 触发通知。"},
             {"模块": "导出中心", "页面菜单": "导出中心", "步骤": "1. 进入导出中心。"}]
    normalize_menu_column(cases, req, "")
    assert cases[0]["页面菜单"] == ""
    assert "【待确认】" in cases[0]["备注"]
    assert cases[1]["页面菜单"] == "导出中心"


def test_steps_guard_accepts_top_menu_from_menu_tree(monkeypatch):
    """真机菜单的顶级分组也是入口出处（2026-12-03）。

    商数稿 86 条步骤写「点击菜单「铁路查询」」，铁路查询是真机顶级菜单但需求没声明
    入口，paths() 只给叶子名 → 整批被判未声明而逐条备注。
    """
    from core.agents.case_agent.case_marks import _steps_guard
    from core.ui import menu_tree

    monkeypatch.setattr(menu_tree, "paths",
                        lambda p: [("境内轨迹查询", "铁路查询 > 境内轨迹查询")])
    monkeypatch.setattr(menu_tree, "grouped",
                        lambda p: [("铁路查询", ["境内轨迹查询"])])
    req = "4.3 境内轨迹查询\n功能描述：按车牌查询车辆轨迹。\n"
    ok = {"用例标题": "T1", "模块": "境内轨迹查询",
          "步骤": "1. 点击菜单「铁路查询」，切到境内轨迹。", "备注": ""}
    bad = {"用例标题": "T2", "模块": "境内轨迹查询",
           "步骤": "1. 点击菜单「跨境轨迹查询」。", "备注": ""}
    assert _steps_guard([ok, bad], req, "商用大数据") == 1
    assert "【待确认】" not in (ok.get("备注") or "")
    assert "【待确认】" in bad["备注"]
