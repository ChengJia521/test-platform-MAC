# -*- coding: utf-8 -*-
"""未用 PRD 元素三态处置：core 计数 + /cases/review POST 分支。"""
import pytest

from core import kb_store
from core.generator import review_gate as rg
from core.generator import review_trace as rt


def _setup(tmp_path, monkeypatch, elements=None):
    monkeypatch.setenv("TEST_PLATFORM_PROJECTS_DIR", str(tmp_path))
    monkeypatch.setattr(kb_store, "KB_DIR", str(tmp_path / "kb"))
    els = elements or [
        {"id": "E1", "kind": "button", "source": "4.2.1", "text": "导出按钮"},
        {"id": "E2", "kind": "text", "source": "4.2.2", "text": "支持筛选"},
    ]
    monkeypatch.setattr(rg, "scoped_chapters",
                        lambda project, scope=None, chapters=None: {"4.2": {"title": "列表", "text": "x"}})
    monkeypatch.setattr(rt._se, "prd_elements", lambda chapters: [dict(e) for e in els])
    pts = [{"id": "TP-01", "dim": "rule", "role": "用户", "precondition": "p",
            "action": "导出", "expected": "列表新增一条记录", "source": "4.2.1",
            "element_ids": ["E1"], "rule_ids": [], "scenario_ids": []}]
    rg.update_points("p_dispose", pts, action="init")
    return els


def test_set_disposition_validation_and_trace_counts(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    with pytest.raises(ValueError):
        rg.set_disposition("p_dispose", "E2", "bogus")
    with pytest.raises(ValueError):
        rg.set_disposition("p_dispose", "E2", "not_applicable", "")
    tr = rg.trace("p_dispose")
    assert tr["counts"]["unused_elements"] == 1
    assert tr["counts"]["undisposed_elements"] == 1
    rg.set_disposition("p_dispose", "E2", "not_applicable", "纯展示文案，无可测行为")
    tr2 = rg.trace("p_dispose")
    assert tr2["counts"]["unused_elements"] == 1
    assert tr2["counts"]["undisposed_elements"] == 0
    assert tr2["counts"]["disposition_not_applicable"] == 1
    assert tr2["counts"]["used_elements"] == 1
    assert tr2["undisposed_elements"] == []
    rg.set_disposition("p_dispose", "E2", "pending", "待产品确认")
    tr3 = rg.trace("p_dispose")
    assert tr3["counts"]["disposition_pending"] == 1
    assert tr3["counts"]["disposition_not_applicable"] == 0
    rg.set_disposition("p_dispose", "E2", "add_point", "")
    tr4 = rg.trace("p_dispose")
    assert tr4["counts"]["disposition_add_point"] == 1


def test_web_review_dispose_post_branch(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    from web import review_views as rv
    page = rv.view_review({"project": ["p_dispose"]})
    assert 'value="not_applicable"' in page and "补测试点" in page and "待确认" in page
    assert "未处置 1" in page
    bad = rv.view_review_post({
        "project": "p_dispose", "act": "dispose",
        "disp_id_0": "E2", "disp_status_0": "not_applicable", "disp_reason_0": "",
    })
    assert "不适用必须填写理由" in bad
    assert not (rg.load_state("p_dispose").get("dispositions") or {})
    ok = rv.view_review_post({
        "project": "p_dispose", "act": "dispose",
        "disp_id_0": "E2", "disp_status_0": "not_applicable",
        "disp_reason_0": "纯展示文案",
    })
    assert "未处置 0" in ok
    st = rg.load_state("p_dispose")
    assert st["dispositions"]["E2"]["status"] == "not_applicable"
    assert st["dispositions"]["E2"]["reason"] == "纯展示文案"


def test_web_review_save_add_freeze_post_branches(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    from web import review_views as rv
    form = {
        "project": "p_dispose", "act": "save",
        "id_0": "TP-01", "dim_0": "rule", "role_0": "用户",
        "precondition_0": "p", "action_0": "导出", "expected_0": "列表新增一条记录",
        "source_0": "4.2", "del_0": "0",
    }
    rv.view_review_post(form)
    assert len(rg.load_state("p_dispose")["draft"]["points"]) == 1
    rv.view_review_post({
        "project": "p_dispose", "act": "add",
        "id_0": "TP-01", "dim_0": "rule", "role_0": "用户",
        "precondition_0": "p", "action_0": "导出", "expected_0": "列表新增一条记录",
        "source_0": "4.2", "new_id": "TP-02", "new_dim": "custom",
        "new_role": "用户", "new_precondition": "p", "new_action": "新增导出",
        "new_expected": "导出任务进入队列", "new_source": "4.2",
    })
    pts = rg.load_state("p_dispose")["draft"]["points"]
    assert [p["id"] for p in pts] == ["TP-01", "TP-02"]
    # save 分支的删除：del_1=1 只保留 TP-01
    rv.view_review_post({
        "project": "p_dispose", "act": "save",
        "id_0": "TP-01", "dim_0": "rule", "role_0": "用户",
        "precondition_0": "p", "action_0": "导出", "expected_0": "列表新增一条记录",
        "source_0": "4.2", "id_1": "TP-02", "del_1": "1",
    })
    assert [p["id"] for p in rg.load_state("p_dispose")["draft"]["points"]] == ["TP-01"]
    # 再补回 TP-02 用于 freeze/golden 断言
    rv.view_review_post({
        "project": "p_dispose", "act": "add",
        "id_0": "TP-01", "dim_0": "rule", "role_0": "用户",
        "precondition_0": "p", "action_0": "导出", "expected_0": "列表新增一条记录",
        "source_0": "4.2", "new_id": "TP-02", "new_dim": "custom",
        "new_role": "用户", "new_precondition": "p", "new_action": "新增导出",
        "new_expected": "导出任务进入队列", "new_source": "4.2",
    })
    rv.view_review_post({"project": "p_dispose", "act": "freeze"})
    st = rg.load_state("p_dispose")
    assert st["frozen"] and len(st["frozen"]["points"]) == 2
    golden = rg.load_golden_cases("p_dispose")
    assert {c["备注"] for c in golden} == {"TP-01", "TP-02"}
    assert all(c["kind"] == "contract_ref" for c in golden)
