# -*- coding: utf-8 -*-
"""打回闭环回归：语义修复 + 编辑学习 + 单条补生成 + 补充审核区。

全部不碰真实知识库与真实项目目录：知识库路径用 monkeypatch 指到 tmp，
补生成 job 直接注入 case_jobs._JOBS（不跑模型、不起线程）。
"""
import json
import os
import shutil
import sys

import pytest

sys.path.insert(0, ".")
import web.app2 as app  # noqa: E402
from web import case_jobs  # noqa: E402
import core.store as store  # noqa: E402
from core.agents.case_agent import spec  # noqa: E402
from core import kb_store  # noqa: E402
from core.generator import feedback_store as fs  # noqa: E402


class _Form:
    def __init__(self, flat):
        self.flat = flat

    def getfirst(self, k, d=None):
        return self.flat.get(k, d)


def _case(title, module="车辆查询", pri="P0", exp="提示「保存成功」"):
    return {"用例标题": title, "前置条件": "已登录", "测试步骤": "1、点击保存",
            "预期结果": exp, "优先级": pri, "备注": "", "页面菜单": "车辆查询",
            "测试结果": "", "截图": "", spec.MODULE_KEY: module}


@pytest.fixture(autouse=True)
def kb_tmp(tmp_path, monkeypatch):
    """整个知识库根指到 tmp（按项目分文件后是 data/kb/<kind>/<项目>.json），
    绝不动用户真实资产。"""
    monkeypatch.setattr(kb_store, "KB_DIR", str(tmp_path / "kb"))
    yield tmp_path


@pytest.fixture(autouse=True)
def regen_cleanup():
    yield
    for bid in list(app._REGENS):
        if bid.startswith("b_test"):
            app._REGENS.pop(bid, None)
    for jid in list(case_jobs._JOBS):
        if jid.startswith("j_test_"):
            case_jobs._JOBS.pop(jid, None)
    shutil.rmtree(os.path.join(store.ROOT, "data", "projects", "_test_打回闭环"),
                  ignore_errors=True)


def _done_job(jid, cases, quality=None):
    case_jobs._JOBS[jid] = {
        "id": jid, "project": "_test_打回闭环", "kind": "ui", "keys": [],
        "type": "regen", "regen_ctx": {}, "regen_round": 1,
        "status": "done", "steps": [], "cases": cases,
        "quality": quality or {"pass": True, "clean": len(cases),
                               "total": len(cases), "flagged": []},
        "count": len(cases), "end_reason": "normal", "error": "",
        "started": 0, "draft_file": ""}


# ---------------------------------------------------------------- 1 语义修复
def test_distill_rule_never_says_stop_generating(kb_tmp):
    """同类打回蒸馏后必须是「生成时必须满足」，不能是「不要再生成」。"""
    for i in range(3):
        fs.add_feedback(f"用例{i}", "预期结果里有空格", chapter="3.1", priority="P0")
    rules = kb_store.load_kb("review_rules", "")
    assert rules, "3 条同类反馈应蒸馏出规则"
    assert "不要再生成" not in rules[0]["rule"]
    assert "生成时必须满足" in rules[0]["rule"]
    assert rules[0]["source"] == "feedback"


def test_merged_rule_keeps_corrective_wording(kb_tmp):
    """同类规则合并（第 4 条）后也不该冒出「不要再生成」。"""
    for i in range(4):
        fs.add_feedback(f"用例{i}", f"预期结果里有空格{i}", chapter="3.1")
    rules = kb_store.load_kb("review_rules", "")
    assert len(rules) == 1, "同类规则只保留一条"
    assert "不要再生成" not in rules[0]["rule"]
    assert rules[0]["source_count"] >= 3


# ---------------------------------------------------------------- 2 编辑学习
def test_edit_sample_recorded_and_distilled_positive(kb_tmp):
    """编辑样例全量保存；同类 3 条蒸馏成**正向**规则（source=edit）。"""
    for i in range(3):
        fs.add_edit(f"用例{i}", "3.1", "P0",
                    [{"col": "预期结果", "old": "提示成功",
                      "new": "提示「保存成功」，列表自动刷新"}])
    edits = kb_store.load_kb("review_edits", "")
    assert len(edits) == 3, "样例全量保存不删除"
    assert all(e["distilled"] for e in edits), "蒸馏后应标记"
    assert edits[0]["fields"][0]["col"] == "预期结果"
    assert edits[0]["fields"][0]["old"] == "提示成功"

    rules = kb_store.load_kb("review_rules", "")
    edit_rules = [r for r in rules if r.get("source") == "edit"]
    assert edit_rules, "应产出编辑来源的规则"
    text = edit_rules[0]["rule"]
    assert "参考用户修正写法" in text
    assert "由「提示成功」改为「提示「保存成功」，列表自动刷新」" in text
    assert "不要再生成" not in text


def test_relevant_edits_prefers_same_chapter(kb_tmp):
    fs.add_edit("甲", "3.1", "P0", [{"col": "备注", "old": "", "new": "补版本号"}])
    fs.add_edit("乙", "3.2", "P0", [{"col": "备注", "old": "", "new": "补账号"}])
    assert [x["title"] for x in fs.relevant_edits("3.1")] == ["甲"]


def test_kb_search_returns_review_edits(kb_tmp, monkeypatch):
    """kb_search 要把编辑样例渲染成可读片段（正面参考）。"""
    fs.add_edit("轨迹导出命名", "3.1", "P1",
                [{"col": "预期结果", "old": "导出成功", "new": "文件名为【项目】-轨迹-日期.xlsx"}])
    from core.agents.case_agent import tools
    # kb_search 的其它段按 _KB_DIR 取数；上面 add_edit 已经写进同一个 kb 根。
    monkeypatch.setattr(tools, "_KB_DIR", str(kb_tmp / "kb"))
    out = json.loads(tools.kb_search.func("轨迹导出"))
    assert "review_edits" in out
    assert out["review_edits"], out
    frag = out["review_edits"][0]["edit"]
    assert frag.startswith("用例「轨迹导出命名」：")
    assert "列「预期结果」由「导出成功」改为「文件名" in frag


# ---------------------------------------------------------------- 3 保存侧采集
def test_save_collects_field_edit_and_starts_regen(monkeypatch):
    """通过用例的字段改动 → add_edit；打回 → 起单条补生成。"""
    jid = "j_test_save"
    _done_job(jid, [_case("【正向】保存成功提示", exp="提示成功"),
                    _case("【边界】超长输入被拦截", exp="提示超长")])
    edits, created = [], []
    monkeypatch.setattr(app, "add_edit", lambda **kw: edits.append(kw))
    monkeypatch.setattr(app, "add_feedback", lambda **kw: None)
    monkeypatch.setattr(app.case_jobs, "create",
                        lambda *a, **kw: created.append((a, kw)) or "j_test_regen")
    form = _Form({
        "jid": jid, "project": "_test_打回闭环", "kind": "ui", "n": "2",
        "cols": "用例标题,前置条件,测试步骤,预期结果,优先级,备注,页面菜单,测试结果,截图",
        "confirmed": "0", "auto_pass": "", "chapter": "3.1",
        "c_0_用例标题": "【正向】保存成功提示", "c_0_预期结果": "提示「保存成功」",
        "c_0_前置条件": "已登录", "c_0_测试步骤": "1、点击保存", "c_0_优先级": "P0",
        "c_1_用例标题": "【边界】超长输入被拦截", "c_1_预期结果": "提示超长",
        "reject_1": "预期不可判定，要给出具体提示文案",
    })
    app.view_cases_save(form)

    assert len(edits) == 1, edits
    assert edits[0]["title"] == "【正向】保存成功提示"
    assert edits[0]["fields"] == [{"col": "预期结果", "old": "提示成功",
                                   "new": "提示「保存成功」"}]
    assert len(created) == 1, created
    ctx = created[0][1]["regen_ctx"]
    assert ctx["title"] == "【边界】超长输入被拦截" and ctx["round"] == 1
    assert ctx["module"] == "车辆查询"
    req = created[0][0][2]
    assert "单条补生成（第 1 轮）" in req
    assert "不要扩展为完整用例集" in req
    assert "预期不可判定" in req


def test_save_without_reject_keeps_old_page(monkeypatch):
    """全通过 → 仍是原来的「保存成功」页，不启动补生成。"""
    jid = "j_test_allpass"
    _done_job(jid, [_case("【正向】保存成功提示")])
    created = []
    monkeypatch.setattr(app.case_jobs, "create",
                        lambda *a, **kw: created.append(1) or "j_test_x")
    form = _Form({"jid": jid, "project": "_test_打回闭环", "kind": "ui", "n": "1",
                  "cols": "用例标题,前置条件,测试步骤,预期结果,优先级,备注,页面菜单,测试结果,截图",
                  "confirmed": "0", "auto_pass": "", "chapter": "3.1",
                  "c_0_用例标题": "【正向】保存成功提示"})
    html = app.view_cases_save(form)
    assert "已保存" in html and created == []


# ---------------------------------------------------------------- 4 并入主文件
def test_merge_appends_case_to_same_sheet(tmp_path):
    path = str(tmp_path / "cases.xlsx")
    spec.write_workbook([_case("【正向】已有用例", module="车辆查询")], path, "ui")
    n, sheets, _p = app._merge_case_into_file(
        path, _case("【正向】补生成用例", module="车辆查询"), "ui")
    assert n == 2
    back = spec.read_workbook(path)
    assert [c["用例标题"] for c in back] == ["【正向】已有用例", "【正向】补生成用例"]
    assert back[1][spec.MODULE_KEY] == "车辆查询"
    assert back[1][spec.ID_COL] == "UI-002", "并回后编号按模块重排"


def test_merge_into_new_module_creates_sheet(tmp_path):
    path = str(tmp_path / "cases.xlsx")
    spec.write_workbook([_case("【正向】甲", module="车辆查询")], path, "ui")
    app._merge_case_into_file(path, _case("【正向】乙", module="船舶查询"), "ui")
    back = spec.read_workbook(path)
    assert {c[spec.MODULE_KEY] for c in back} == {"车辆查询", "船舶查询"}


# ---------------------------------------------------------------- 5 补生成闭环
def _batch(tmp_path, jid, title="【边界】超长输入被拦截"):
    path = str(tmp_path / "cases.xlsx")
    spec.write_workbook([_case("【正向】已有用例")], path, "ui")
    bid = "b_test_loop"
    app._REGENS[bid] = {
        "file": path, "project": "_test_打回闭环", "kind": "ui", "base_count": 1,
        "items": [{"jid": jid, "title": title, "reason": "预期不可判定",
                   "module": "车辆查询", "chapter": "3.1", "priority": "P0",
                   "round": 1, "prev": "", "done": False, "merged": False,
                   "stopped": False}],
    }
    return bid, path


def test_regen_page_lists_card_and_reason(tmp_path):
    bid, _ = _batch(tmp_path, "j_test_r1")
    _done_job("j_test_r1", [_case("【边界】超长输入被拦截（已修正）")])
    html = app.view_cases_regen({"b": [bid]})
    assert "补充用例审核" in html
    assert "第1轮" in html
    assert "预期不可判定" in html
    assert 'name="act" value="merge"' in html
    assert 'name="act" value="reject"' in html
    assert 'name="c_0_预期结果"' in html


def test_regen_merge_writes_file_and_records_edit(tmp_path, monkeypatch):
    bid, path = _batch(tmp_path, "j_test_r2")
    _done_job("j_test_r2", [_case("【边界】超长输入被拦截（已修正）")])
    edits = []
    monkeypatch.setattr(app, "add_edit", lambda **kw: edits.append(kw))
    form = _Form({"b": bid, "idx": "0", "act": "edit",
                  "c_0_用例标题": "【边界】超长输入被拦截（已修正）",
                  "c_0_预期结果": "提示「输入超长，最多 100 字」"})
    app.view_cases_regen_save(form)

    item = app._REGENS[bid]["items"][0]
    assert item["merged"] is True
    back = spec.read_workbook(path)
    assert len(back) == 2
    # 用户在手填页里写的是无编号的「提示…」，落盘前统一被格式自愈补成「1、」——
    # 预期结果按规范必须有编号，这是对齐不是改写（正文一个字没动）。
    assert back[1]["预期结果"] == "1、提示「输入超长，最多 100 字」"
    assert edits and edits[0]["fields"][0]["col"] == "预期结果"


def test_regen_merge_deletes_draft_archive(tmp_path, monkeypatch):
    """并入成功后删除补生成草稿归档（…-2.xlsx），主文件是唯一权威副本。

    草稿 = 主文件时不动；并入前草稿必须存在（恢复点），并入后必须消失。
    """
    bid, path = _batch(tmp_path, "j_test_r5")
    _done_job("j_test_r5", [_case("【边界】超长输入被拦截（已修正）")])
    draft = str(tmp_path / "cases-2.xlsx")
    shutil.copyfile(path, draft)          # 模拟 Agent 归档出的草稿
    case_jobs._JOBS["j_test_r5"].update(draft_file=draft, regen_ctx={"draft_file": ""})

    form = _Form({"b": bid, "idx": "0", "act": "merge"})
    app.view_cases_regen_save(form)

    assert app._REGENS[bid]["items"][0]["merged"] is True
    assert not os.path.exists(draft), "并入成功后草稿应被删除"
    assert os.path.exists(path), "主文件保持完好"
    back = spec.read_workbook(path)
    assert len(back) == 2


def test_regen_reject_round2_then_stop(tmp_path, monkeypatch):
    bid, _ = _batch(tmp_path, "j_test_r3")
    _done_job("j_test_r3", [_case("【边界】超长输入被拦截（已修正）")])
    fb, created = [], []
    monkeypatch.setattr(app, "add_feedback", lambda **kw: fb.append(kw))
    monkeypatch.setattr(app.case_jobs, "create",
                        lambda *a, **kw: created.append((a, kw)) or "j_test_r3b")

    # 第 1 次再打回 → 起第 2 轮
    app.view_cases_regen_save(_Form({"b": bid, "idx": "0", "act": "reject",
                                     "reason_0": "还是不够具体"}))
    item = app._REGENS[bid]["items"][0]
    assert item["round"] == 2 and item["jid"] == "j_test_r3b"
    assert fb and fb[0]["reason"] == "还是不够具体"
    assert "第 2 轮" in created[0][0][2]
    assert "上一轮生成结果" in created[0][0][2]

    # 第 2 轮结果再打回 → 停止自动重试
    _done_job("j_test_r3b", [_case("【边界】超长输入被拦截（第2版）")])
    app.view_cases_regen_save(_Form({"b": bid, "idx": "0", "act": "reject",
                                     "reason_0": "仍然不行"}))
    item = app._REGENS[bid]["items"][0]
    assert item["stopped"] is True
    assert len(created) == 1, "达到上限后不再起新任务"
    html = app.view_cases_regen({"b": [bid]})
    assert "已达自动重试上限" in html


def test_regen_failed_or_quality_blocked_not_reviewable(tmp_path):
    bid, _ = _batch(tmp_path, "j_test_r4", title="甲")
    app._REGENS[bid]["items"].append(
        {"jid": "j_test_r5", "title": "乙", "reason": "原因", "module": "车辆查询",
         "chapter": "3.1", "priority": "P0", "round": 1, "prev": "", "done": False,
         "merged": False, "stopped": False})
    _done_job("j_test_r4", [])
    case_jobs._JOBS["j_test_r4"].update(status="error", error="模型异常")
    _done_job("j_test_r5", [_case("乙-新")],
              quality={"pass": False, "clean": 0, "total": 1,
                       "flagged": [{"idx": 0, "issues": {"S3": ["步骤没编号"]}}]})
    html = app.view_cases_regen({"b": [bid]})
    assert "未进入审核：模型异常" in html
    assert "未进入审核：质量门未通过" in html
    assert 'name="c_0_预期结果"' not in html      # 两条都不该出现编辑框


def test_two_rejects_different_modules_start_two_jobs(monkeypatch):
    """打回 2 条不同模块 → 两个独立补生成任务，模块各自带回。"""
    jid = "j_test_two"
    _done_job(jid, [_case("【正向】甲", module="车辆查询"),
                    _case("【正向】乙", module="船舶查询")])
    created = []
    monkeypatch.setattr(app, "add_feedback", lambda **kw: None)
    monkeypatch.setattr(app.case_jobs, "create",
                        lambda *a, **kw: created.append((a, kw)) or f"j_test_c{len(created)}")
    cols = ("用例标题,前置条件,测试步骤,预期结果,优先级,备注,页面菜单,测试结果,截图")
    form = _Form({"jid": jid, "project": "_test_打回闭环", "kind": "ui", "n": "2",
                  "cols": cols, "confirmed": "", "auto_pass": "", "chapter": "3.1",
                  "reject_0": "标题没动词开头", "reject_1": "步骤没编号"})
    app.view_cases_save(form)
    assert len(created) == 2, created
    ctxs = [c[1]["regen_ctx"] for c in created]
    assert {c["module"] for c in ctxs} == {"车辆查询", "船舶查询"}
    assert all(c["round"] == 1 for c in ctxs)
    # 每条的需求文本只点名自己那一条，不串台
    assert "「【正向】甲」" not in created[0][0][2]
    assert "【正向】甲" in created[0][0][2] and "【正向】乙" not in created[0][0][2]
    assert "【正向】乙" in created[1][0][2] and "【正向】甲" not in created[1][0][2]


def test_all_rejected_does_not_crash_and_still_starts_regen(monkeypatch):
    """全部打回：不写空工作簿（openpyxl 不允许零 sheet），但仍逐条起补生成。"""
    jid = "j_test_allrej"
    _done_job(jid, [_case("【正向】甲")])
    created = []
    monkeypatch.setattr(app, "add_feedback", lambda **kw: None)
    monkeypatch.setattr(app.case_jobs, "create",
                        lambda *a, **kw: created.append((a, kw)) or "j_test_ar")
    form = _Form({"jid": jid, "project": "_test_打回闭环", "kind": "ui", "n": "1",
                  "cols": "用例标题,前置条件,测试步骤,预期结果,优先级,备注,页面菜单,测试结果,截图",
                  "confirmed": "", "auto_pass": "", "chapter": "3.1",
                  "reject_0": "整条不达标"})
    html = app.view_cases_save(form)
    assert "审核未完成" in html and "已发起 1 条单条补生成" in html
    assert len(created) == 1
    assert created[0][1]["regen_ctx"]["file"] == "", "全部打回时主文件路径应为空"


def test_regen_batch_expired_shows_hint():
    html = app.view_cases_regen({"b": ["b_not_exist"]})
    assert "批次不存在" in html
    assert json.dumps(app.view_cases_regen_job({"b": ["b_not_exist"]}),
                      ensure_ascii=False).find("批次不存在") > 0
