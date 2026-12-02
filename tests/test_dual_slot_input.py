# -*- coding: utf-8 -*-
"""双可选槽（A=完整需求/旧PRD，B=变更文件/粘贴文本）+ 自动判模式 的回归测试。

覆盖任务里的 6 条自验证：只A / A+B / 只B / 都空阻止 / 文本与文件合并 / 旧 file 兼容。
全程不联网、不调模型；store.ROOT 指到 tmp，不碰真实 kb 与 uploads。
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import web.app2 as app  # noqa: E402
from core import kb_store  # noqa: E402


class _F:
    """最小表单替身：支持 form[name] / getfirst / getlist。"""

    def __init__(self, flat=None, lists=None, files=None):
        self.flat, self.lists, self.files = flat or {}, lists or {}, files or {}

    def __getitem__(self, k):
        return self.files[k]

    def getfirst(self, k, d=None):
        return self.flat.get(k, d)

    def getlist(self, k):
        return self.lists.get(k, [])


class _File:
    def __init__(self, name, data=b"x"):
        import io
        self.filename = name
        self.file = io.BytesIO(data)


@pytest.fixture
def tmp_root(tmp_path, monkeypatch):
    """把所有落盘路径隔离到 tmp：store.ROOT 一改，uploads/kb 都跟着走。"""
    monkeypatch.setattr(app.store, "ROOT", str(tmp_path))
    os.makedirs(os.path.join(tmp_path, "data", "kb"), exist_ok=True)
    os.makedirs(os.path.join(tmp_path, "data", "uploads"), exist_ok=True)
    return tmp_path


def _put_baseline(chapters, project="p"):
    """把槽A 章节写进「按项目分文件」的知识库（项目 p 是这些用例统一用的项目名）。"""
    kb_store.save_kb("prd_baseline_chapters", project, chapters)


A = {"1.1": {"title": "登录", "text": "登录正文"},
     "1.2": {"title": "查询", "text": "查询正文"},
     "1.3": {"title": "导出", "text": "导出正文"}}


# ============================== 1. 只 A ==============================
def test_only_a_body_has_no_labels():
    r = app._build_requirement(["1.1"], A, "")
    assert r.startswith("【1.1 登录】\n登录正文")
    assert app.BASELINE_LABEL not in r and app.CHANGE_LABEL not in r
    assert r.endswith("补充要求：正向/异常/边界三类都要覆盖。")


# ============================== 2. A + B ==============================
def test_a_plus_b_labels_and_scope():
    r = app._build_requirement(["1.1", "1.2"], A, "", "改了导出超时")
    assert app.BASELINE_LABEL in r and app.CHANGE_LABEL in r
    base = r[r.index(app.BASELINE_LABEL):r.index(app.CHANGE_LABEL)]
    assert "登录正文" in base and "查询正文" in base
    assert "导出正文" not in base and "1.3" not in r      # 未勾中不参与
    assert r[r.index(app.CHANGE_LABEL):].count("改了导出超时") == 1


# ============================== 3. 只 B ==============================
def test_only_b_is_body_without_baseline():
    r = app._build_requirement([], {}, "", "只改导出")
    assert r.startswith(app.CHANGE_LABEL) and "只改导出" in r
    assert app.BASELINE_LABEL not in r


def test_run_only_b_creates_job(tmp_root):
    """只 B：view_cases_run 不因「无章节」拦下，需求以 B 为主体。"""
    app._save_prd_docs({"change_text": "粘贴的变更说明"}, "只B项目")
    captured = {}
    monkeypatched = app.case_jobs.create
    # create 现在还会带 doc/ver（「依据文档」透传），假函数用 **kw 吃掉
    app.case_jobs.create = lambda p, k, req, keys=None, **kw: captured.update(
        req=req, keys=keys) or "j_test"
    try:
        html = app.view_cases_run(_F({"project": "只B项目", "kind": "ui"}))
        assert "j_test" in html                                   # 已创建 job
        assert captured["req"].startswith(app.CHANGE_LABEL)        # B 即主体
        assert "粘贴的变更说明" in captured["req"]
        assert app.BASELINE_LABEL not in captured["req"]
        assert captured["keys"] == []                             # 无章节
    finally:
        app.case_jobs.create = monkeypatched


# ============================== 4. 都空阻止 ==============================
def test_both_empty_blocks_generation(tmp_root):
    called = []
    monkeypatched = app.case_jobs.create
    app.case_jobs.create = lambda *a, **k: called.append(1) or "j_x"
    try:
        html = app.view_cases_run(_F({"project": "空项目", "kind": "ui"}))
        assert "请上传完整需求或粘贴/上传本次变更内容" in html
        assert called == []                                       # 没进 Agent
    finally:
        app.case_jobs.create = monkeypatched


def test_upload_rejects_empty_form(tmp_root):
    html = app.view_cases_upload(_F({"project": "空项目"}, files={}))
    # 什么都没给：不跳第 2 步，提示要提供内容
    assert "请上传完整需求或粘贴/上传本次变更内容" in html


# ============================== 5. 文本 + 文件合并 ==============================
def test_b_text_merges_file_and_paste(tmp_root):
    p = tmp_root / "data" / "uploads" / "change.md"
    p.write_text("文件里的变更", encoding="utf-8")
    app._save_prd_docs({"change": {"name": "change.md", "path": str(p)},
                        "change_text": "粘贴的补充说明"}, "合并项目")
    txt = app._slot_b_text("合并项目")
    assert "文件里的变更" in txt and "粘贴的补充说明" in txt
    assert txt.index("文件里的变更") < txt.index("粘贴的补充说明")   # 文件在前
    r = app._build_requirement([], {}, "", txt)
    assert r.startswith(app.CHANGE_LABEL) and "粘贴的补充说明" in r


# ============================== 6. 旧 file 兼容 ==============================
def test_legacy_file_field_merges_into_slot_a(tmp_root, monkeypatch):
    """旧必填 file 仍传：并入槽A，不报错，baseline 与主需求缓存都更新。"""
    monkeypatch.setattr("core.parser.docx_parser.load_chapters",
                        lambda path: dict(A))
    out = app.view_cases_upload(_F({"project": "旧字段"},
                                   files={"file": _File("old_main.docx")}))
    assert isinstance(out, dict) and out.get("_redirect", "").startswith("/cases?step=2")
    assert set(app._baseline_chapters("旧字段")) == set(A)   # 槽A 有章节（按项目）
    assert set(app._chapters()) == set(A)               # 旧主需求缓存同步刷新


def test_page_step1_has_two_optional_slots(tmp_root):
    """页面：主 PRD 必填已取消，槽A/槽B 都在，含 change_text 文本域。"""
    html = app.view_cases({"step": ["1"], "project": ["p"]})
    assert 'name="baseline_file"' in html and 'name="change_file"' in html
    assert 'name="change_text"' in html and "<textarea" in html
    assert 'name="file"' not in html                    # 旧必填框已从页面移除
    # 槽A 的 accept 列表（后面可能挂 onchange，只校验属性本身）
    assert 'name="baseline_file" accept=".docx,.pdf,.md,.txt"' in html
    # 槽A 不再 required（不再硬拦截）
    assert 'name="baseline_file"' in html and "required></label>" not in \
        html.split('name="baseline_file"')[1].split("</label>")[0]


def test_page_step2_has_placeholder_buttons(tmp_root):
    """第 2 步入口区：缺陷转回归已实现（无单据→disabled 占位，不骗人），
    存量回归仍是占位。"""
    app._save_prd_docs({"change_text": "一点变更"}, "p")
    html = app.view_cases({"step": ["2"], "project": ["p"]})
    assert "缺陷补回归用例 · 暂无单据" in html      # tmp_root 没有 bugs/ → 占位
    assert ('disabled title="即将支持">存量回归/冒烟 · 即将支持</button>') in html
    assert 'name="chapter"' not in html        # 只B 模式不显示章节勾选


def test_page_step2_bugs_entry_links_when_present(tmp_root):
    """bugs/ 有单据时入口变真链接（带张数），不再是占位。"""
    bugs = tmp_root / "bugs"
    bugs.mkdir()
    (bugs / "BUG-20260101-001-甲.md").write_text("# x\n", encoding="utf-8")
    app._save_prd_docs({"change_text": "一点变更"}, "p")
    html = app.view_cases({"step": ["2"], "project": ["p"]})
    assert 'href="/cases/bugs?project=p"' in html and "1 张单据" in html


def test_page_mode_switch_chapter_list(tmp_root):
    """勾选列表随模式走：只A/ A+B 显示章节（文案不同），只B 不显示。"""
    _put_baseline(A)

    only_a = app.view_cases({"step": ["2"], "project": ["p"]})
    assert only_a.count('name="chapter"') == len(A)      # 只A：章节可勾（不重复渲染）
    # 勾选必须真的在 genForm 内部：此前靠 form="genForm" 外置关联，浏览器不提交
    # 勾选值，后端只能兜底取第 1 章（用户勾多章却显示「已选 1 个章节」）。
    # 切片要相对 genForm 起点取（页面里还有别的表单，绝对 index 会切到前一个表单的结尾）
    _s = only_a.index('<form id="genForm"')
    seg = only_a[_s:only_a.index('</form>', _s)]
    assert seg.count('name="chapter"') == len(A)
    assert 'name="kind"' in seg and 'name="project"' in seg and 'name="extra"' in seg
    assert 'form="genForm"' not in only_a   # 不再依赖 form 属性外置关联
    assert "勾选要生成用例的章节" in only_a
    assert "本次变更 ·" not in only_a

    app._save_prd_docs({"change_text": "有变更"}, "p")
    a_plus_b = app.view_cases({"step": ["2"], "project": ["p"]})
    assert a_plus_b.count('name="chapter"') == len(A)    # A+B：章节仍可勾，但作背景
    assert "本次只作背景" in a_plus_b
    assert "本次变更 · 粘贴文本 3 字" in a_plus_b


def test_run_keeps_all_selected_chapters(tmp_root, monkeypatch):
    """多选章节必须完整进入需求：修复「勾了很多章、只显示 1 个」的回归。"""
    _put_baseline(A, "多选")          # 项目名与下面 view_cases_run 传的一致
    picked = list(A)[:3]
    captured = {}

    def fake_create(project, kind, requirement, keys=None, **kw):
        captured["keys"] = list(keys or [])
        captured["req"] = requirement
        return "jTEST"

    monkeypatch.setattr(app.case_jobs, "create", fake_create)
    html = app.view_cases_run(
        _F({"project": "多选", "kind": "ui", "scope_mode": "pick"},
           lists={"chapter": picked}))
    assert captured["keys"] == picked                    # 勾选原样带到 job
    assert f"已选 <b>{len(picked)}</b> 个章节" in html     # 页面如实显示条数
    for k in picked:
        assert f"【{k} " in captured["req"]              # 每章正文都进了需求


def test_pick_diff_auto_detects_and_ignores_plain_text():
    """贴 diff 自动启用变更面注入；贴文件正文/普通需求返回空串（行为完全不变）。"""
    diff = "--- a/x.py\n+++ b/x.py\n@@ -1,2 +1,3 @@\n a\n+b = 1\n"
    assert app._pick_diff(_F({}), diff) == diff.strip()
    assert app._pick_diff(_F({}), "普通需求描述\n1、输入账号\n2、点击查询\n") == ""
    # 显式字段优先
    diff2 = "--- a/y.py\n+++ b/y.py\n@@ -1 +1,2 @@\n a\n+c = 2\n"
    assert app._pick_diff(_F({"diff": diff2}), "") == diff2.strip()
    # 显式字段不是 diff 时退回自动识别，绝不把普通文本当 diff
    assert app._pick_diff(_F({"diff": "普通文本"}), diff) == diff.strip()
    assert app._pick_diff(_F({"diff": "普通文本"}), "也是普通文本") == ""


# ===================== 6. web 章节模式接 compose =====================
def test_run_chapter_mode_default_unchanged(tmp_root, monkeypatch):
    """不勾开关、不填背景：compose 无背景退化为历史拼法，逐字不变。"""
    _put_baseline(A, "默认")
    captured = {}
    monkeypatch.setattr(app.case_jobs, "create",
        lambda p, k, req, keys=None, **kw: captured.update(req=req) or "jTEST")
    app.view_cases_run(_F({"project": "默认", "kind": "ui", "scope_mode": "pick"},
                          lists={"chapter": ["1.1"]}))
    assert captured["req"] == app._build_requirement(["1.1"], A, "")
    assert app.BASELINE_LABEL not in captured["req"]


def test_run_chapter_mode_manual_background(tmp_root, monkeypatch):
    """纯按章节生成：手动背景章节只作上下文，不抢勾选章节的重点。"""
    _put_baseline(A, "跨章")
    captured = {}
    monkeypatch.setattr(app.case_jobs, "create",
        lambda p, k, req, keys=None, **kw: captured.update(
            req=req, keys=list(keys or [])) or "jTEST")
    app.view_cases_run(_F({"project": "跨章", "kind": "ui", "background": "1.3",
                           "scope_mode": "pick"},
                          lists={"chapter": ["1.1"]}))
    r = captured["req"]
    assert captured["keys"] == ["1.1"]                    # 只有重点章节进 keys
    assert app.BASELINE_LABEL in r and app.CHANGE_LABEL in r
    base = r[r.index(app.BASELINE_LABEL):r.index(app.CHANGE_LABEL)]
    assert "【1.3" in base and "导出正文" in base         # 背景章节在背景段
    focus = r[r.index(app.CHANGE_LABEL):]
    assert "【1.1" in focus and "登录正文" in focus       # 勾选章节是重点
    assert "导出正文" not in focus                       # 不为背景章节生成用例


def test_run_chapter_mode_with_deps_brings_referenced(tmp_root, monkeypatch):
    """勾「带出被引章节」：正文里引用到的章节号自动进背景。"""
    ch = {"2.1": {"title": "重点", "text": "规则见 2.2 的字段说明"},
          "2.2": {"title": "字段", "text": "字段说明正文"}}
    _put_baseline(ch, "依赖")
    captured = {}
    monkeypatch.setattr(app.case_jobs, "create",
        lambda p, k, req, keys=None, **kw: captured.update(req=req) or "jTEST")
    app.view_cases_run(_F({"project": "依赖", "kind": "ui", "with_deps": "1",
                           "scope_mode": "pick"},
                          lists={"chapter": ["2.1"]}))
    r = captured["req"]
    assert app.BASELINE_LABEL in r
    base = r[r.index(app.BASELINE_LABEL):r.index(app.CHANGE_LABEL)]
    assert "【2.2" in base and "字段说明正文" in base    # 被引章节作背景
    assert "【2.1" in r[r.index(app.CHANGE_LABEL):]      # 勾选章节是重点


def test_run_scope_all_generates_every_chapter(tmp_root, monkeypatch):
    """生成范围选「全量」：keys 传空（产物名不带章节后缀），需求含所有章节。"""
    _put_baseline(A, "全量")
    captured = {}
    monkeypatch.setattr(app.case_jobs, "create",
        lambda p, k, req, keys=None, **kw: captured.update(keys=list(keys or []), req=req) or "jTEST")
    html = app.view_cases_run(_F({"project": "全量", "kind": "ui",
                                  "scope_mode": "all"}, lists={"chapter": []}))
    assert captured["keys"] == []
    assert "<b>全量</b>" in html
    for k in A:
        assert f"【{k} " in captured["req"]
