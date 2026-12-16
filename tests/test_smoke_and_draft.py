"""UI 冒烟模式与失败归因/缺陷草稿的回归。"""

import ast
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ui import defect_draft  # noqa: E402
from core.ui import failure_taxonomy as ft  # noqa: E402
from core.ui import smoke  # noqa: E402
from core.ui import selector_registry as reg  # noqa: E402


# --------------------------------------------------------------- 冒烟
def test_smoke_script_has_three_checks_and_env_vars():
    script = smoke.smoke_script("http://127.0.0.1:8081", "", buttons=["查询"])
    ast.parse(script)
    # 模板占位符必须全部替换干净：{login_cfg} 漏替换时 `LOGIN_CFG = {login_cfg}`
    # 是合法集合字面量，ast.parse 拦不住，只能按残留占位符断言。
    assert "{login_cfg}" not in script and "{base_url}" not in script \
        and "{functions}" not in script
    for name in ("test_01_login_state_valid", "test_02_target_page_open",
                 "test_03_key_buttons_clickable"):
        assert name in script
    # 凭据/地址/登录态走环境变量，不硬编码
    assert 'os.environ.get("TEST_USERNAME")' in script or \
        'TEST_USERNAME' in script
    assert "UI_STORAGE_STATE" in script
    assert "SMOKE_BUTTONS" in script
    # 明确标注不作发版唯一门禁
    assert "不作发版唯一门禁" in script


def test_key_buttons_from_registry_ranked(tmp_path):
    root = str(tmp_path)
    rows = [
        {"path": "/v", "action": "click", "target": "扫描按钮", "tag": "button"},
        {"path": "/v", "action": "fill", "target": "输入框", "tag": "input"},
    ]
    reg.merge("P", rows, source="scan", root=root)
    assert smoke.key_buttons("P", root) == ["扫描按钮"]
    reg.merge("P", [{"path": "/v", "action": "click", "target": "人工按钮",
                     "tag": "button"}], source="manual", root=root)
    assert smoke.key_buttons("P", root, limit=2) == ["人工按钮", "扫描按钮"]


def test_key_buttons_tiebreak_is_deterministic(tmp_path):
    root = str(tmp_path)
    rows = [
        {"path": "/z", "action": "click", "target": "乙", "tag": "button"},
        {"path": "/a", "action": "click", "target": "甲", "tag": "button"},
        {"path": "/a", "action": "fill", "target": "丙", "tag": "input"},
    ]
    reg.merge("P", rows, source="scan", root=root)
    assert smoke.key_buttons("P", root, limit=5) == ["甲", "乙"]


# --------------------------------------------------------------- 归类
def test_categorize_maps_cls_and_root_to_five_cats():
    f = {"cls": ft.F, "root": "table-locator", "why": "元素未命中"}
    c = {"cls": ft.C, "root": "wait", "why": "等待超时"}
    e = {"cls": ft.E, "root": "assert-truth-mismatch", "why": "值不一致"}
    assert defect_draft.categorize(f) == "定位层级"
    assert defect_draft.categorize(c) == "定位层级"
    assert defect_draft.categorize(e) == "断言"
    assert defect_draft.categorize({"cls": ft.E, "root": "map-canvas",
                                    "why": "地图"}) == "地图依赖"
    assert defect_draft.categorize({"cls": ft.B, "root": "page-not-reached",
                                    "why": "页面没到"}) == "用例缺陷"
    assert defect_draft.categorize({"cls": ft.E, "root": "x",
                                    "why": "暂无实时位置数据"}) == "数据依赖"


def _make_run(tmp_path, failures, fail_json=None):
    d = tmp_path / "runs" / "r1"
    d.mkdir(parents=True)
    (d / "result.json").write_text(json.dumps(
        {"total": 3, "passed": 0, "failed": len(failures),
         "failures": failures}, ensure_ascii=False), encoding="utf-8")
    if fail_json:
        (d / "locator_fail_120000.json").write_text(
            json.dumps(fail_json, ensure_ascii=False), encoding="utf-8")
    return str(d)


def test_diagnose_failures_reads_result_and_locator_fail(tmp_path):
    run = _make_run(tmp_path, [
        {"nodeid": "test_01", "message": '找不到字段「车牌号」：均未命中'},
        {"nodeid": "test_02", "message":
            "Locator expected to have Value '京A'\\nActual value: 京AB"},
        {"nodeid": "test_03", "message": "等待目标可交互失败（state=visible）"},
    ], fail_json={"target": "车牌号", "levels": ["k L2"], "screenshot": "s.png"})
    diag = defect_draft.diagnose_failures(run)
    assert diag["total"] == 3
    assert set(diag["by_cat"]) <= set(defect_draft.CATGS)
    item = next(i for i in diag["items"] if i["element"] == "车牌号")
    assert item["locator_levels"] == ["k L2"] and item["screenshot"] == "s.png"


def test_export_drafts_writes_markdown(tmp_path):
    run = _make_run(tmp_path, [
        {"nodeid": "test_01", "message": "找不到可点击的「查询」"},
    ])
    path = defect_draft.export_drafts(run)
    text = open(path, encoding="utf-8").read()
    assert "缺陷草稿" in text and "定位层级" in text and "修复建议" in text
    assert "test_01" in text


def test_diagnose_without_result_json_is_safe(tmp_path):
    empty = str(tmp_path / "nothing")
    os.makedirs(empty)
    assert defect_draft.diagnose_failures(empty)["total"] == 0
