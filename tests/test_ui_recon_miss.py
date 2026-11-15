# -*- coding: utf-8 -*-
"""未命中处理：分层兜底、未实现标记、手工条目优先、未命中落盘、补侦察匹配。"""

import ast
import json
import os

from core.ui import recon_fill as rf
from core.ui import selector_map as smap
from core.ui import selectors as sel
from core.ui.script_generator import generate

MAP = {
    "车辆查询": {"role": "menuitem", "name": "车辆查询", "count": 1},
    "查询": {"role": "button", "name": "查询", "count": 1},
}


def _patch(tmp_path, monkeypatch):
    monkeypatch.setattr(smap, "MAP_ROOT", str(tmp_path / "kb" / "selectors"))


def _case(steps, title="【正向】车辆查询"):
    return {"用例标题": title, "页面菜单": "车辆查询",
            "测试步骤": steps, "预期结果": "成功"}


def test_tracker_records_case_and_step(tmp_path, monkeypatch):
    _patch(tmp_path, monkeypatch)
    sel.save_page("P", "/v", MAP)
    with sel.use("P") as tk:
        sel.begin_case(3, "第三条用例")
        sel.begin_step(2, "点击【不存在】")
        assert sel.take("不存在", "click") is None
        sel.classify("todo", "口语化", "不存在", "click")
        stats = tk.summary()
    item = stats["miss_items"][0]
    assert (item["element"], item["case_no"], item["step_no"]) == ("不存在", 3, 2)
    assert item["handling"] == "todo" and item["step"] == "点击【不存在】"


def test_manual_entry_wins_and_survives_resave(tmp_path, monkeypatch):
    """手改 JSON 的 manual 条目：生成时优先，重跑侦察/覆盖写不丢。"""
    _patch(tmp_path, monkeypatch)
    dest = sel.save_page("P", "/v", MAP)
    raw = json.load(open(dest, encoding="utf-8"))
    raw["车辆查询"] = dict(raw["车辆查询"], role="link", manual=True,
                          source="手工补")
    json.dump(raw, open(dest, "w", encoding="utf-8"), ensure_ascii=False)

    # 侦察重跑：新采到的同名条目不能把 manual 覆盖掉
    sel.save_page("P", "/v", {"车辆查询": {"role": "button", "name": "车辆查询",
                                          "count": 1},
                              "新按钮": {"role": "button", "name": "新按钮",
                                       "count": 1}})
    table = sel.entries_of(sel.load_page("P", "/v"))
    assert table["车辆查询"]["role"] == "link" and table["车辆查询"]["manual"]
    assert table["新按钮"]["role"] == "button"
    # 查表时 manual 优先（同名条目里哪怕别的条目 role 更像菜单）
    key, entry = sel.lookup(table, "车辆查询", "click")
    assert key == "车辆查询" and entry["role"] == "link"


def test_generate_hits_menuitem_and_never_guesses_button(tmp_path, monkeypatch):
    _patch(tmp_path, monkeypatch)
    sel.save_page("P", "/v", MAP)
    rep = {}
    script, _ = generate([_case("1、点击菜单【车辆查询】；2、点击【查询】")],
                         "http://x", "P", report=rep)
    ast.parse(script)
    assert '_click_named(page, "车辆查询")' in script
    assert "'menuitem'" in script
    assert "get_by_role('button', name='车辆查询')" not in script
    assert rep["miss"] == 0 and rep["unimplemented"] == []


def test_vague_click_is_todo_and_unimplemented(tmp_path, monkeypatch):
    _patch(tmp_path, monkeypatch)
    sel.save_page("P", "/v", MAP)
    rep = {}
    script, _ = generate([_case("1、点击那个蓝色的东西")], "http://x", "P",
                         report=rep)
    ast.parse(script)
    assert "TODO 手工补充" in script and "蓝色的东西" in script
    assert "@pytest.mark.skip" in script
    assert rep["executable"] == 0 and rep["unimplemented"]
    assert any(m["element"] == "那个蓝色的东西" and m["step_no"] == 1
               for m in rep["miss_items"])
    assert "get_by_role('button', name='那个蓝色的东西')" not in script


def test_click_miss_uses_low_conf_fallback(tmp_path, monkeypatch):
    _patch(tmp_path, monkeypatch)
    sel.save_page("P", "/v", MAP)
    rep = {}
    script, _ = generate([_case("1、点击【批量导入】")], "http://x", "P",
                         report=rep)
    ast.parse(script)
    line = next(ln for ln in script.splitlines() if "_click_named(page, \"批量导入\")" in ln)
    assert "_click_named(page, \"批量导入\")" in line and "# low-conf" in line
    assert rep["unimplemented"] == [] and rep["low_conf"] >= 1
    assert "@pytest.mark.skipif" in script


def test_field_miss_is_todo_not_guessed_fill(tmp_path, monkeypatch):
    """下拉不猜：未命中就不生成 _select_value（选中错项会被当成成功）。"""
    _patch(tmp_path, monkeypatch)
    sel.save_page("P", "/v", MAP)
    rep = {}
    script, _ = generate([_case("1、在「车牌颜色」下拉框选择「蓝色」")],
                         "http://x", "P", report=rep)
    ast.parse(script)
    assert "TODO 手工补充" in script and "车牌颜色" in script
    assert '_select_value(page, "车牌颜色"' not in script
    assert rep["unimplemented"] and rep["executable"] == 0


def test_field_miss_fill_is_low_conf_not_todo(tmp_path, monkeypatch):
    """文本输入未命中：照生成 + 标低置信，不让整条用例空跑。

    生成期查不到表不等于运行时定位不到——_fill 的兜底链（placeholder/aria/id）能命中。
    """
    _patch(tmp_path, monkeypatch)
    sel.save_page("P", "/v", MAP)
    rep = {}
    script, _ = generate([_case("1、在「法人身份证号」输入框输入「110101199001011234」")],
                         "http://x", "P", report=rep)
    ast.parse(script)
    line = next(ln for ln in script.splitlines() if '_fill(page, "法人身份证号"' in ln)
    assert "# low-conf" in line
    assert "TODO 手工补充" not in script
    assert rep["unimplemented"] == [] and rep["low_conf"] >= 1
    assert rep["executable"] == 1


def test_miss_report_written_to_project(tmp_path, monkeypatch):
    _patch(tmp_path, monkeypatch)
    sel.save_page("P", "/v", MAP)
    rep = {}
    generate([_case("1、点击那个蓝色的东西")], "http://x", "P", report=rep)
    path = smap.miss_file("P")
    assert os.path.isfile(path)
    data = json.load(open(path, encoding="utf-8"))
    assert data["misses"] and data["misses"][0]["element"] == "那个蓝色的东西"
    assert data["unimplemented"]


def test_recon_fill_match_and_source():
    items = [{"tag": "li", "role": "menuitem", "name": "车辆查询"},
             {"tag": "button", "role": "button", "name": "查询"},
             {"tag": "input", "role": "textbox", "name": "请输入车牌号",
              "label": "车牌号", "placeholder": "请输入车牌号"}]
    assert rf.match(items, "车辆查询")["role"] == "menuitem"
    assert rf.match(items, "车牌号")["placeholder"] == "请输入车牌号"
    assert rf.match(items, "那个蓝色的东西") == {}
    key, entry = rf._entry_for(dict(items[0], _frame=""), "车辆查询",
                               "http://x/vehicle-query")
    assert key == "车辆查询" and entry["source"] == "http://x/vehicle-query"
