"""同一天、同项目、同类型多轮落库文件名唯一，两轮 xlsx 并存不覆盖。"""

import os

from core import store


def _src(d, payload=b"x"):
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "src.xlsx")
    with open(p, "wb") as f:
        f.write(payload)
    return p


def test_same_day_two_rounds_save_distinct_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "PROJECTS_DIR", str(tmp_path / "projects"))
    src = _src(tmp_path / "src")

    first = store.save_case_file("演示项目", src, "ui")
    second = store.save_case_file("演示项目", src, "ui")

    assert first["file"] != second["file"]
    assert sorted(os.listdir(os.path.dirname(first["file"]))) == sorted(
        [first["name"], second["name"]])
    assert os.path.exists(first["file"]) and os.path.exists(second["file"])


def _case(title):
    return {"用例标题": title, "前置条件": "已登录平台",
            "测试步骤": "1、打开【台账维护】页面。",
            "预期结果": "1、页面正常打开。", "优先级": "P1",
            "备注": "", "页面菜单": "台账维护", "测试结果": "",
            "截图": "", "模块": "台账维护"}


def test_same_process_two_write_cases_keep_both_files(tmp_path, monkeypatch):
    import json

    from core.agents.case_agent import tools, tools_io

    monkeypatch.setattr(store, "PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setattr(store, "DATA", str(tmp_path / "data"))
    tools.reset_pending()
    tools.set_context(project="合成项目", kind="ui")
    try:
        r1 = json.loads(tools_io.write_cases.invoke({
            "cases_json": json.dumps([_case("【正向】台账-列表默认加载")],
                                     ensure_ascii=False)}))
        r2 = json.loads(tools_io.write_cases.invoke({
            "cases_json": json.dumps([_case("【正向】台账-列表默认加载")],
                                     ensure_ascii=False)}))
    finally:
        tools.reset_pending()
    assert r1["ok"] and r2["ok"]
    assert r1["file"] != r2["file"]
    assert os.path.exists(r1["file"]) and os.path.exists(r2["file"])
