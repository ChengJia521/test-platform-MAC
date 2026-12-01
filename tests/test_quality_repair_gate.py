# -*- coding: utf-8 -*-
"""交付前返修器的语义闸与标记拆账回归测试（2026-11-23）。

审查复核要求：pass2 不能「删掉业务内容只塞个落点词」骗过 V3；带【待确认】的
行要单列、不能算真修复。这两条是纯函数，无需真机模型即可测。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402
from scripts.case_quality_repair import _semantic_ok, _pending_marked  # noqa: E402


def test_semantic_ok_keeps_real_rewrite():
    """语义等价改写：业务词与数值都在 → 放行。"""
    old = "查询后过滤回到第一页，列表显示 10 条记录"
    new = "查询后分页显示第 1 页，列表显示 10 条记录"
    assert _semantic_ok(old, new, "")


def test_semantic_ok_rejects_dropped_number():
    """丢数值的改写 → 拒绝（防止把 10 条改成别的数）。"""
    assert not _semantic_ok("列表显示 10 条记录", "列表显示记录", "")


def test_semantic_ok_rejects_stuffed_only():
    """删光业务实体、只补状态词骗过 V3 → 拒绝。"""
    assert not _semantic_ok(
        "按品类名称/品类级别/状态查询后过滤回到第一页",
        "显示正常", "",
    )


def test_semantic_ok_rejects_empty():
    assert not _semantic_ok("原行有内容", "", "")


def test_pending_marked_extracts_lines():
    """带【待确认】的行被单列，供台账登记；干净用例不进。"""
    cases = [
        {"用例标题": "A", "预期结果": "1、结果区文案为【待确认】\n2、列表显示 3 条"},
        {"用例标题": "B", "预期结果": "1、列表显示 5 条"},
    ]
    pending = _pending_marked(cases)
    assert len(pending) == 1
    assert pending[0]["用例标题"] == "A"
    assert "待确认" in pending[0]["行"]


def test_hook_disabled_by_env(tmp_path, monkeypatch):
    """TESTPLATFORM_QUALITY_REPAIR=0 时钩子直接返回，不碰文件也不调模型。"""
    import web.quality_repair_hook as hook
    monkeypatch.setenv("TESTPLATFORM_QUALITY_REPAIR", "0")
    called = []
    monkeypatch.setattr("scripts.case_quality_repair.repair",
                        lambda *a, **k: called.append(1), raising=False)
    dummy = tmp_path / "dummy.xlsx"
    dummy.write_bytes(b"")
    out = {"file": str(dummy), "cases": []}
    hook.maybe("jid", out, "req", project="测试项目")
    assert called == []


def test_hook_registers_pending_to_ledger(tmp_path, monkeypatch):
    """钩子把【待确认】行登记进追问台账——标记的用例不会石沉大海。"""
    import web.quality_repair_hook as hook
    import web.question_store as qs

    monkeypatch.setattr(qs, "project_dir", lambda p: str(tmp_path), raising=False)
    # 让 store.project_dir 也指向临时目录（question_store 内部经 core.store 取路径）
    monkeypatch.setattr("core.store.project_dir", lambda p: str(tmp_path))

    fake_cases = [{"用例标题": "A", "预期结果": "1、结果区文案为【待确认】"}]
    fake_res = {"changed": 1, "before": {"V3": 1, "V9": 0},
                "after": {"V3": 0, "V9": 0},
                "pending": [{"用例标题": "A", "行": "结果区文案为【待确认】"}],
                "cases": fake_cases}
    calls = []
    monkeypatch.setattr("scripts.case_quality_repair.repair",
                        lambda *a, **k: fake_res, raising=False)
    # 钩子是函数内 import+就地回填，拦截 _write_xlsx 与 load，避免真实文件 IO
    import scripts.case_quality_repair as cqr
    monkeypatch.setattr(cqr, "_write_xlsx", lambda *a, **k: calls.append("write"))
    monkeypatch.setattr(cqr, "read_cases", lambda p: fake_cases)
    monkeypatch.setattr("core.env_bootstrap.load", lambda: None)

    import web.job_store as js
    monkeypatch.setattr(js, "_append_steps", lambda jid, steps: calls.extend(steps))

    dummy = tmp_path / "dummy.xlsx"
    dummy.write_bytes(b"")  # 钩子要求文件真实存在
    out = {"file": str(dummy), "cases": []}
    hook.maybe("jid", out, "req", project="测试项目")

    state = qs.load("测试项目")
    assert any("待确认" in it.get("question", "") for it in state["items"])
    assert any("write" == c for c in calls)


def test_pass1_splits_into_chunks(monkeypatch):
    """整批 151 条会被模型截断；必须分批调用 _ask，且某批失败不影响其他批。"""
    import scripts.case_quality_repair as cqr
    from core.generator.case_validity import judge_batch  # noqa: F401

    seen = []
    def fake_ask(system, items, model):
        seen.append(len(items))
        if len(seen) == 2:
            return [], "改写结果为空/无法解析"
        if not items or "预期结果" not in items[0]:
            return [], "pass2 不在本用例断言范围"
        return [{"用例标题": it["用例标题"], "预期结果": it["预期结果"] + " 显示成功"}
                for it in items], ""
    monkeypatch.setattr(cqr, "_ask", fake_ask)
    monkeypatch.setattr(cqr, "_bad", lambda cs, req: cs[:40])
    scores = iter([{"V3": 40, "V9": 20}, {"V3": 0, "V9": 5}, {"V3": 0, "V9": 5}])
    monkeypatch.setattr(cqr, "_score", lambda cs, req: next(scores, {"V3": 0, "V9": 5}))

    cases = [{"用例编号": f"UI-{i:03d}", "用例标题": f"t{i}", "步骤": "1. 点击保存",
              "预期结果": "保存"} for i in range(40)]
    res = cqr.repair(cases, "")
    assert seen and max(seen) <= cqr._PASS1_CHUNK
    assert res["changed"] > 0, "第 2 批失败的 15 条应被跳过，其余批仍应改写"


def test_stamp_sheet_marks_snapshot(tmp_path):
    """返修只改预期列，自检表其余行是旧快照；必须留一行标记，别让交付稿自相矛盾。"""
    from openpyxl import Workbook, load_workbook

    from web.quality_repair_hook import SHEET, _stamp_sheet

    f = tmp_path / "a.xlsx"
    wb = Workbook()
    wb.active.title = SHEET
    wb.active.append(["项", "值"])
    wb.save(f)
    _stamp_sheet(str(f), "改写 118 条")
    ws = load_workbook(f)[SHEET]
    assert ws.cell(ws.max_row, 1).value == "预期返修"
    assert "118" in str(ws.cell(ws.max_row, 2).value)


def test_refresh_selfcheck_recomputes_snapshot(tmp_path):
    """返修后自检表必须能重拍：V3 从有到无，表里那一行要跟着变。"""
    from openpyxl import Workbook, load_workbook

    from scripts.refresh_selfcheck import refresh

    f = tmp_path / "b.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "基础信息"
    ws.append(["用例编号", "用例标题", "前置条件", "测试步骤", "预期结果",
               "优先级", "备注", "页面菜单", "测试结果", "截图"])
    ws.append(["UI-001", "【正向】打开页面", "", "1、进入「基础信息」", "页面显示 3 条记录",
               "P1", "", "基础信息", "", ""])
    s = wb.create_sheet("说明与覆盖自检")
    s.append(["条目", "内容"])
    s.append(["依据文档", "x.docx（版本：未标注；覆盖章节：全部上传章节）"])
    s.append(["成立性 V3 预期里有一句没有可观测落点", "99 条"])
    wb.save(f)
    refresh(str(f), "", "")
    ws2 = load_workbook(f)["说明与覆盖自检"]
    vals = {str(ws2.cell(r, 1).value): str(ws2.cell(r, 2).value) for r in range(2, ws2.max_row + 1)}
    assert "用例总数" in vals and "1 条" in vals["用例总数"]
    assert not vals.get("成立性 V3 预期里有一句没有可观测落点", "").startswith("99")
    assert "依据文档" in vals


def test_v9_pass_accepts_only_verified_rewrite(monkeypatch):
    """V9 逐条验收：改完仍照抄的不接受，只有 V9 消失的单条落库。"""
    import scripts.case_quality_repair as q
    req = "仓库列表区按仓库所属分三类列展示自有仓库、租赁仓库和运营仓库，并显示库容占用情况。"
    copied = "1. 仓库列表区按仓库所属分三类列展示自有仓库、租赁仓库和运营仓库，并显示库容占用情况。"
    cases = [{"用例标题": "仓库列表-分类展示", "前置条件": "1. 已登录", "测试步骤": "1. 打开仓库列表",
              "预期结果": copied, "优先级": "P1", "页面菜单": "仓库管理", "备注": ""}]

    def fake_ask(system, items, model=""):
        if system is q.SYSTEM:       # pass1 只把原文再抄一遍，V9 不动（真实失败形态）
            return ([{"用例标题": "仓库列表-分类展示", "预期结果": copied}], "")
        if system is q.SYSTEM3:      # 模型这次真的写成了可判定形式
            return ([{"用例标题": "仓库列表-分类展示",
                      "预期结果": "1. 列表按「自有/租赁/运营」三类分区显示\n2. 每行显示库容占用百分比"}], "")
        return ([], "跳过")

    monkeypatch.setattr(q, "_ask", fake_ask)
    out = q.repair(cases, req)
    exp = out["cases"][0]["预期结果"]
    assert "列表按「自有/租赁/运营」三类分区显示" in exp
    assert out["after"]["V9"] == 0


def test_deadline_abandons_hanging_call():
    """墙钟截止兜住「网关持续心跳、socket 超时永不触发」（实测卡 2 小时）。"""
    import time as _t

    import scripts.case_quality_repair as q

    assert q._with_deadline(lambda: "ok", 5) == "ok"

    with pytest.raises(TimeoutError):
        q._with_deadline(lambda: _t.sleep(5), 0.2)

    def boom():
        raise RuntimeError("上游 502")

    with pytest.raises(RuntimeError):
        q._with_deadline(boom, 5)
