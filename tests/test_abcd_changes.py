# -*- coding: utf-8 -*-
"""双文档拼接 / 审核分流 / 接口页精简 / 生成表单精简 的回归测试。

对应一次完成的四块组装层改动（Agent 循环、工具、质量门、模型均未动）：
  A. 主需求 + 基线 + 变更 双文档结合生成
  B. 审核页分流：P2/干净 P1 自动通过，只人工审 P0 + 存疑 P1
  C. 接口测试页：无真实 API 文档前不生成，执行以上传 xlsx 为主
  D. 用例生成表单：去掉每章条数，项目名称只读复用第 1 步值

跑法：./.venv/Scripts/python.exe -m pytest tests/test_abcd_changes.py -q
"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import web.app2 as app  # noqa: E402
import web.case_jobs as case_jobs  # noqa: E402

BASE = {"3.1": {"title": "登录", "text": "基线登录正文"},
        "3.2": {"title": "查询", "text": "基线查询正文"},
        "3.3": {"title": "导出", "text": "基线导出正文"}}
MAIN = {"4.1": {"title": "主需求A", "text": "主需求A正文"}}
CHANGE = "本次改动：新增车牌颜色筛选，修复导出超时。"


# ============================== A ==============================
def test_a1_dual_doc_segments():
    """槽A 勾 2 节 + 槽B 全文：背景段只含勾中章节，重点段含变更全文。"""
    r = app._build_requirement(["3.1", "3.2"], BASE, "", CHANGE)
    assert app.BASELINE_LABEL in r and app.CHANGE_LABEL in r
    seg_base = r[r.index(app.BASELINE_LABEL):r.index(app.CHANGE_LABEL)]
    assert "基线登录正文" in seg_base and "基线查询正文" in seg_base
    assert "基线导出正文" not in seg_base              # 未勾中的不进背景
    assert CHANGE in r[r.index(app.CHANGE_LABEL):]      # 变更全文在重点段
    assert "【3.3" not in r                             # 未勾章节整体不出现


def test_a2_no_change_falls_back():
    """只有槽A：勾中章节即主体，不加任何标签（与改造前单文档一致）。"""
    r = app._build_requirement(["3.1"], BASE, "补充X", "")
    assert r == ("【3.1 登录】\n基线登录正文"
                 "\n\n补充要求：正向/异常/边界三类都要覆盖。\n用户补充约束：补充X")
    assert app.BASELINE_LABEL not in r and app.CHANGE_LABEL not in r


def test_a3_change_only():
    """只有槽B：只剩重点段，不带基线标签。"""
    r = app._build_requirement([], {}, "", CHANGE)
    assert r.startswith(app.CHANGE_LABEL) and CHANGE in r
    assert app.BASELINE_LABEL not in r


def test_a4_baseline_stored_separately(tmp_path, monkeypatch):
    """基线解析结果写独立文件，绝不覆盖主需求 prd_chapters.json。"""
    kb = os.path.join(app.store.ROOT, "data", "kb")
    main_p = os.path.join(kb, "prd_chapters.json")
    # 基线章节按项目分文件，项目名为空时落 _shared
    base_p = os.path.join(kb, "prd_baseline_chapters", "_shared.json")
    os.makedirs(os.path.dirname(base_p), exist_ok=True)
    bak = {p: (open(p, encoding="utf-8").read() if os.path.exists(p) else None)
           for p in (main_p, base_p)}
    try:
        json.dump({"9.9": {"title": "主需求哨兵", "text": "主哨兵"}},
                  open(main_p, "w", encoding="utf-8"), ensure_ascii=False)
        json.dump(BASE, open(base_p, "w", encoding="utf-8"), ensure_ascii=False)
        main_after = json.load(open(main_p, encoding="utf-8"))
        base_after = json.load(open(base_p, encoding="utf-8"))
        assert list(base_after) == list(BASE)
        assert list(main_after) == ["9.9"]                 # 主需求未被覆盖
        assert list(app._baseline_chapters()) == list(BASE)
    finally:
        for p, content in bak.items():
            if content is None:
                if os.path.exists(p):
                    os.remove(p)
            else:
                open(p, "w", encoding="utf-8").write(content)


def test_a3_prompt_has_dual_doc_rules():
    """双文档规则只在输入带基线/变更标记时注入（2026-11-01 起按需，不再常驻）。

    常驻会让常规单文档任务白背 500 多字符的另一套规则，还稀释注意力；
    但规则本身一条都不能少，所以两个方向都要钉住：命中就出现、不命中就不出现。
    """
    from core.agents.case_agent.prompt import (SYSTEM_PROMPT,
                                               build_system_prompt)
    hit = build_system_prompt("", "【本次发版改动 · 本次测试重点】新增导出按钮")
    for anchor in ("本次发版改动", "完整需求 · 背景基线", "绝不为它全量生成用例"):
        assert anchor in hit, anchor
    # 常规单文档需求不注入这一节
    plain = build_system_prompt("", "需求：车辆查询支持按车牌查询实时位置。")
    assert "完整需求 · 背景基线" not in plain
    assert plain == SYSTEM_PROMPT


# ============================== B ==============================
def _mk(title, prio):
    return {"用例标题": title, "优先级": prio, "前置条件": "1. 数据已就绪",
            "测试步骤": "1、点击【查询】", "预期结果": "1、列表展示 10 条数据记录",
            "备注": "", "页面菜单": "查询", "测试结果": "", "截图": ""}


CASES = [
    _mk("【正向】P0干净", "P0"),        # 0 → review（P0 必审）
    _mk("【正向】P0被点名", "P0"),      # 1 → review（flagged）
    _mk("【正向】P1干净", "P1"),        # 2 → auto_pass
    _mk("【异常】P1被点名", "P1"),      # 3 → review（flagged）
    _mk("【边界】P1含T占位", "P1"),     # 4 → review（T 占位）
    _mk("【正向】P2", "P2"),            # 5 → auto_pass
    _mk("【正向】空优先级", ""),         # 6 → review（无法识别，保守）
]
CASES[4]["用例标题"] = "T-01：阈值需产品确认，请补充后再测"


def test_b1_truth_table():
    cls = app.classify(CASES, [1, 3])
    assert cls["auto_pass"] == [2, 5]
    assert cls["review"] == [0, 1, 3, 4, 6]


def test_b1_pure_and_safe():
    assert app.classify(CASES, [1, 3]) == app.classify(CASES, [1, 3])
    assert CASES[0]["优先级"] == "P0"                     # 无副作用
    assert app.classify(CASES, [])["auto_pass"] == [2, 3, 5]   # 无 flag 全放行
    assert app.classify([_mk("a", "高"), _mk("b", "中"), _mk("c", "低")],
                        [])["auto_pass"] == [1, 2]        # 旧口径归一


def test_b3_result_page_split():
    jid = "job_test_b3"
    case_jobs._JOBS[jid] = {
        "id": jid, "project": "验证项目", "kind": "ui", "keys": ["4.1"],
        "status": "done", "cases": CASES, "count": len(CASES),
        "quality": {"total": 7, "clean": 5,
                    "flagged": [{"idx": 1, "title": "x", "issues": {"E3": "仅 5 字"}},
                                {"idx": 3, "title": "y", "issues": {"P3": "当前值「高」"}}]},
        "end_reason": "normal", "error": "", "steps": [], "started": 0.0,
    }
    try:
        html = app.view_cases_result({"jid": [jid]})
        assert 'id="case2"' not in html and 'id="case5"' not in html
        assert all(f'id="case{i}"' in html for i in (0, 1, 3, 4, 6))
        assert "var total = 5;" in html                   # 分母只算 review
        assert "[2,5].forEach" in html                    # auto_pass 初始计入 done
        assert 'name="auto_pass" value="2,5"' in html
        assert "待人工 <b>5</b>（P0 2 / 存疑 P1 3）" in html and "自动通过 2" in html
        assert "T-xx 待澄清占位" in html
    finally:
        case_jobs._JOBS.pop(jid, None)


def test_b2_save_keeps_auto_pass_only():
    jid = "job_test_b2"
    # job 里的用例带模块（保存时分 sheet 用），并标记每条属于哪个模块
    job_cases = [dict(c, 模块="模块A" if i != 5 else "模块B")
                 for i, c in enumerate(CASES)]
    case_jobs._JOBS[jid] = {
        "id": jid, "project": "验证项目", "kind": "ui", "keys": ["4.1"],
        "status": "done", "cases": job_cases, "count": len(CASES), "quality": None,
        "end_reason": "normal", "error": "", "steps": [], "started": 0.0,
    }
    captured = {}
    started = []          # 打回会真的起补生成 job —— 必须在这里拦掉
    orig = (app.spec.write_workbook, app.store.save_case_file, app.add_feedback,
            case_jobs.create)

    class F:
        def __init__(self, flat):
            self.flat = flat

        def getfirst(self, k, d=None):
            return self.flat.get(k, d)

        def getlist(self, k):
            v = self.flat.get(k)
            return v if isinstance(v, list) else ([v] if v is not None else [])

    # 第三个参数是用例类型（决定用例编号前缀 UI/API）
    app.spec.write_workbook = lambda cs, p, kind="ui": captured.update(cases=cs) or {}
    app.store.save_case_file = lambda pr, t, kind="ui", dest_path="": {
        "name": "fake.xlsx", "file": t}
    app.add_feedback = lambda **kw: None
    # 打回会调 case_jobs.create → 真起后台线程跑 graph.run → 真的去打模型。
    # 这里只验落库口径，补生成必须拦住（2026-11-01 实测：不拦每次跑单测都会
    # 真调 6 次模型，既烧配额又污染耗时统计）。
    case_jobs.create = lambda *a, **k: started.append(a) or "j_fake_regen"
    try:
        form = F({"jid": jid, "project": "验证项目", "kind": "ui", "n": "7",
                  "cols": ",".join(app.spec.STANDARD_COLS), "chapter": "4.1",
                  "confirmed": "0,3,4",        # 0/3/4 人工通过；1 打回；6 未处理
                  "auto_pass": "2,5",
                  "reject_1": "预期不可判定"})
        # 真实审核页只渲染待审项：auto_pass(2,5) 在表单里没有字段
        for i in (0, 1, 3, 4, 6):
            for col in app.spec.STANDARD_COLS:
                form.flat[f"c_{i}_{col}"] = str(CASES[i].get(col, ""))
            form.flat[f"c_{i}_模块"] = "模块A"
        app.view_cases_save(form)
        got = captured.get("cases") or []
        titles = [c.get("用例标题", "") for c in got]
        assert len(titles) == 5                            # 0,2,3,4,5
        assert "【正向】P1干净" in titles and "【正向】P2" in titles   # auto_pass 并入
        assert "【正向】P0被点名" not in titles              # 打回不进文件
        assert "【正向】空优先级" not in titles              # P0 未手动通过不进
        assert "【正向】P0干净" in titles                    # 手动通过的 P0 进文件
        # auto_pass 项靠 job 兜底：标题/步骤不能是空行，模块不能被吞掉
        auto_rows = [c for c in got if c["用例标题"] == "【正向】P1干净"]
        assert auto_rows and auto_rows[0]["测试步骤"].startswith("1、点击")
        assert auto_rows and auto_rows[0].get(app.spec.MODULE_KEY) == "模块A"
        p2 = [c for c in got if c["用例标题"] == "【正向】P2"][0]
        assert p2.get(app.spec.MODULE_KEY) == "模块B"
        assert all(c["用例标题"] for c in got)                # 无空标题行
        # 打回确实走了补生成路径（证明拦住的是真分支，不是把分支测没了）
        assert started, "打回没有触发补生成，这条用例失去了对补生成入口的覆盖"
    finally:
        (app.spec.write_workbook, app.store.save_case_file,
         app.add_feedback, case_jobs.create) = orig
        case_jobs._JOBS.pop(jid, None)


# ============================== C ==============================
def test_c_api_page_slim():
    html = app.view_api({})
    assert "/api/run" not in html                          # 无生成入口
    assert hasattr(app, "view_api_run") and hasattr(app, "view_api_save")
    assert 'name="case_file"' in html                      # 上传为主输入
    assert 'name="file"' in html and "<select" in html     # 历史下拉为辅
    assert 'enctype="multipart/form-data"' in html


# ============================== D ==============================
def test_d_generation_form_slim(monkeypatch):
    # 不依赖真实 data/kb：第 2 步要求「槽A 有章节或槽B 有文档」，
    # 数据被清空后（空平台）页面会退回第 1 步，本用例就取不到第 2 步表单。
    # 这里注入假的章节与文档名，让用例自包含——页面不因环境数据缺失而改变行为。
    monkeypatch.setattr(app, "_slot_chapters",
                        lambda *a, **k: {"4.1": {"title": "轨迹回放"}})
    monkeypatch.setattr(app, "_prd_docs",
                        lambda *a, **k: {"baseline": {"name": "需求.docx"},
                                 "change": {}, "change_text": ""})
    html = app.view_cases({"step": ["2"], "project": ["我的项目"]})
    assert 'name="count"' not in html                      # 每章条数已删
    assert "每章" not in app._build_requirement(["4.1"], MAIN, "")
    assert 'name="project"' in html and "readonly" in html  # 项目名只读
    assert 'value="我的项目"' in html                      # 第 1 步值带过来
    assert 'name="kind"' in html and 'value="api"' in html  # 类型下拉保留


# ============================== 坏 rel docx 容错 ==============================
def _make_broken_docx(tmp_path, name="broken.docx"):
    """构造一个 rels 引用缺失部件（Target=\"../NULL\"）的最小 docx。

    真实文档里这类坏关系很常见（导出工具残留），python-docx 会 KeyError。
    """
    import zipfile
    p = tmp_path / name
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("[Content_Types].xml",
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
                   'content-types"><Default Extension="xml" ContentType="application/'
                   'xml"/><Override PartName="/word/document.xml" ContentType='
                   '"application/vnd.openxmlformats-officedocument.wordprocessingml.'
                   'document.main+xml"/></Types>')
        z.writestr("_rels/.rels",
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/'
                   '2006/relationships"><Relationship Id="rId1" Type="http://schemas.'
                   'openxmlformats.org/officeDocument/2006/relationships/officeDocument"'
                   ' Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml",
                   '<?xml version="1.0"?><w:document xmlns:w="http://schemas.'
                   'openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r>'
                   '<w:t>坏 rels 文档正文</w:t></w:r></w:p></w:body></w:document>')
        z.writestr("word/_rels/document.xml.rels",
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/'
                   '2006/relationships"><Relationship Id="rId1" Type="http://schemas.'
                   'openxmlformats.org/officeDocument/2006/relationships/officeDocument"'
                   ' Target="../NULL"/></Relationships>')
    return str(p)


def test_open_docx_tolerates_broken_rels(tmp_path):
    from core.parser.docx_parser import open_docx

    broken = _make_broken_docx(tmp_path)
    import docx
    with pytest.raises(KeyError):          # 原生 python-docx 确实读不了
        docx.Document(broken)
    d = open_docx(broken)                  # 平台容错后能读
    assert [p.text for p in d.paragraphs] == ["坏 rels 文档正文"]


def test_read_document_text_broken_docx(tmp_path):
    broken = _make_broken_docx(tmp_path)
    assert app._read_document_text(broken) == "坏 rels 文档正文"


# ============================== 一次生成只留一份 ==============================
def test_save_case_file_overwrites_on_second_archive(tmp_path):
    """Agent 一轮生成可能多次 write_cases（生成→质量门→修补），只留最新版。

    这里只需要验证「覆盖同一路径」的语义，用纯文本当 src 即可——save_case_file
    只做复制。避开 openpyxl，免得受 test_result_stats 的打桩影响。
    """
    import shutil

    from core import store

    proj = "_pytest_覆盖验证"
    proj_dir = ""
    src1 = tmp_path / "a.txt"
    src2 = tmp_path / "b.txt"
    src1.write_text("第一版", encoding="utf-8")
    src2.write_text("第二版", encoding="utf-8")
    try:
        rec1 = store.save_case_file(proj, str(src1), "ui")
        proj_dir = os.path.dirname(os.path.dirname(os.path.dirname(rec1["file"])))
        rec2 = store.save_case_file(proj, str(src2), "ui", dest_path=rec1["file"])
        assert rec2["file"] == rec1["file"]              # 覆盖同一路径
        d = os.path.dirname(rec1["file"])
        assert len(os.listdir(d)) == 1                   # 不留 -2
        assert open(rec1["file"], encoding="utf-8").read() == "第二版"
    finally:
        if proj_dir:
            shutil.rmtree(proj_dir, ignore_errors=True)
