"""开源通用化（C1-C5）单测：配置外置 / 词表解耦 / schema / CLI / 多项目隔离。

红线：所有会改动模块级词表的用例必须在 yield 后 `use("")` 还原内置默认，
否则污染同进程的其它测试（生成类测试对模板逐字节敏感）。
"""

from __future__ import annotations

import ast
import json
import os
import shutil
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from core import project_config as pc                 # noqa: E402
from core import registry_schema as rs                # noqa: E402

VOCAB_PROJECTS: list[str] = []


def _mk_project(name: str, config: dict[str, dict]) -> str:
    """在真实 data/projects 下建一个一次性配置项目（teardown 删目录）。"""
    VOCAB_PROJECTS.append(name)
    cfg = os.path.join(pc.project_dir(name), "config")
    os.makedirs(cfg, exist_ok=True)
    for fname, data in config.items():
        with open(os.path.join(cfg, fname), "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
    pc.clear_cache()
    return name


@pytest.fixture(autouse=True)
def _cleanup_projects():
    yield
    for name in VOCAB_PROJECTS:
        shutil.rmtree(pc.project_dir(name), ignore_errors=True)
    VOCAB_PROJECTS.clear()
    pc.clear_cache()
    # 词表必须还原内置默认（生成类测试对模板逐字节敏感）
    from core.ui import data_scenario as ds
    from core.ui import element_names as en
    from core.ui import locator_assert as la
    from core.ui import step_vocabulary as sv
    sv.use("")
    ds.use("")
    en.use("")
    la.use("")


# ---------------------------------------------------------------- C1 配置外置

def test_path_prefers_config_over_legacy(tmp_path, monkeypatch):
    """查找顺序：config/ → data/（遗留）→ 平台 config/。"""
    monkeypatch.setattr(pc, "_ROOT", str(tmp_path))
    name = "路径顺序P"
    legacy = os.path.join(pc.project_dir(name), "data")
    os.makedirs(legacy)
    with open(os.path.join(legacy, "x.json"), "w", encoding="utf-8") as fh:
        fh.write('{"v": 1}')
    assert pc.path(name, "x.json", scope="project") == os.path.join(
        legacy, "x.json")
    cfg = os.path.join(pc.config_dir(name))
    os.makedirs(cfg)
    with open(os.path.join(cfg, "x.json"), "w", encoding="utf-8") as fh:
        fh.write('{"v": 2}')
    assert pc.path(name, "x.json", scope="project") == os.path.join(
        cfg, "x.json")
    assert pc.load(name, "x.json", cache=False) == {"v": 2}


def test_load_missing_returns_default(tmp_path, monkeypatch):
    """项目/配置都不存在 → default，绝不抛。"""
    monkeypatch.setattr(pc, "_ROOT", str(tmp_path))
    assert pc.load("不存在的项目", "nothing.json", default={"k": 1}) == {"k": 1}


def test_migrate_copies_legacy_into_config_and_is_idempotent(tmp_path,
                                                             monkeypatch):
    """migrate：复制到 config/（幂等、不删旧文件）。"""
    monkeypatch.setattr(pc, "_ROOT", str(tmp_path))
    name = "迁移P"
    legacy = os.path.join(pc.project_dir(name), "data")
    os.makedirs(legacy)
    with open(os.path.join(legacy, "plates.json"), "w", encoding="utf-8") as fh:
        fh.write('{"pools": {"a": ["云A11111"]}}')
    moved = pc.migrate(name, ["plates.json"])
    assert moved == ["plates.json"]
    assert os.path.isfile(os.path.join(pc.config_dir(name), "plates.json"))
    assert os.path.isfile(os.path.join(legacy, "plates.json"))  # 旧文件保留
    assert pc.migrate(name, ["plates.json"]) == []              # 幂等


def test_real_project_configs_land_in_config_dir(real_projects):
    """商用大数据的 6 类配置已收编 config/（物理迁移落位）。"""
    for n in ("plates.json", "skip_rules.json", "precondition.json",
              "defect_webhook.json", "intent_routes.json", "data_factory.json"):
        assert os.path.isfile(os.path.join(pc.config_dir("商用大数据"), n)), n
    assert os.path.isfile(os.path.join(pc.platform_config_dir(), "ci_gate.json"))


# ---------------------------------------------------------------- C2 schema

def test_selector_page_schema():
    ok = {"历史轨迹": {"role": "tab", "name": "历史轨迹", "count": 1}}
    assert rs.validate_selector_page(ok) == []
    bad = {"裸条目": {"tag": "div"}, "计数错": {"css": ".a", "count": -1}}
    errs = rs.validate_selector_page(bad)
    assert len(errs) == 2 and "定位锚点" in errs[0]


def test_assertions_schema_requires_evidence():
    ok = {"rows": {"x": {"code": "expect(page.locator(\"body\")).to_be_visible()",
                         "kind": "det", "evidence": "probe.json#a"}}}
    assert rs.validate_assertions(ok) == []
    bad = {"rows": {"x": {"code": "expect(body)", "kind": "llm"}}}
    errs = rs.validate_assertions(bad)
    assert any("evidence" in e for e in errs)


def test_precondition_and_skip_rules_and_ci_gate():
    assert rs.validate_precondition(
        {"key_field": "订单号", "key_value": "A1", "wait_ms": 8000}) == []
    # 历史别名 plate 仍能读，但要求同时给 key_value（语义与领域无关）
    assert "key_value" in rs.validate_precondition({"plate": "云F03786D"})[0]
    assert rs.validate_precondition({"plate": "云F03786D",
                                     "key_value": "云F03786D"}) == []
    assert "未知字段" in rs.validate_precondition({"foo": 1})[0]
    assert rs.validate_skip_rules({"rules": [{"match": "接口报错"}]}) == []
    assert rs.validate_skip_rules({"rules": [{"reason": "没 match"}]})
    assert rs.validate_ci_gate({"min_passed": 572, "min_pass_rate": 0.75}) == []
    assert rs.validate_ci_gate({"min_passed": "572"})
    assert rs.validate_vocab("steps", {"verbs": ["长按"]}) == []
    assert rs.validate_vocab("steps", {"examples": [{"family": "点击"}]})
    assert rs.validate_vocab("nope", {})


def test_validate_file_auto_detect(tmp_path):
    p = tmp_path / "precondition.json"
    p.write_text('{"key_value": "A11111"}', encoding="utf-8")
    kind, errs = rs.validate_file(str(p))
    assert kind == "precondition" and errs == []


# ---------------------------------------------------------------- C3 词表解耦

def test_step_vocab_overlay_adds_verb_and_pattern():
    name = _mk_project("词表步骤P", {"vocab_steps.json": {
        "verbs": ["长按"],
        "vocab": [{"code": "LONGPRESS", "action": "click",
                   "re": "^长按\\s*(?P<obj>.+)$"}]}})
    from core.ui import step_vocabulary as sv
    sv.use(name)
    assert "长按" in sv.VERBS
    assert sv.step_action("长按【提交】") == "click"
    issues = sv.check_step("长按【提交】")
    assert issues == []
    sv.use("")
    assert "长按" not in sv.VERBS
    assert sv.step_action("长按【提交】") == ""


def test_prompt_sentence_examples_overlay_by_project():
    """G5 句式示例：默认域内置，项目可在 vocab_steps.json 的 examples 整体替换。"""
    from core.agents.case_agent.prompt import SYSTEM_PROMPT, build_system_prompt
    assert "点击【查询】" in SYSTEM_PROMPT

    name = _mk_project("句式示例P", {"vocab_steps.json": {"examples": [
        {"family": "点击", "pattern": "点击 + 【按钮】",
         "example": "点击【开始巡检】"}]}})
    custom = build_system_prompt(name)
    assert "点击【开始巡检】" in custom
    assert "点击【查询】" not in custom
    assert build_system_prompt("") == SYSTEM_PROMPT


def test_prompt_examples_bad_config_falls_back_to_default():
    from core.agents.case_agent.prompt import SYSTEM_PROMPT, build_system_prompt
    name = _mk_project("句式坏配置P", {"vocab_steps.json": {
        "examples": [{"family": "点击"}]}})          # 缺 pattern/example
    assert build_system_prompt(name) == SYSTEM_PROMPT


def test_scenario_vocab_overlay_adds_word():
    name = _mk_project("词表场景P", {"vocab_scenario.json": {
        "words": {"overflow": ["超上限"]},
        "patterns": {"overflow": "超上限"},
        "labels": {"overflow": "超限：提示超过上限"}}})
    from core.ui import data_scenario as ds
    old = ds.MAX_ROWS
    ds.use(name)
    assert ds.scenario("数据量超上限") == "overflow"
    ds.use("")
    assert ds.scenario("数据量超上限") != "overflow"
    assert ds.MAX_ROWS == old


def test_row_alias_overlay_rebuilds_helpers(tmp_path):
    name = _mk_project("词表别名P", {"vocab_alias.json": {
        "row_alias": {"文档话术X": "产品话术X"},
        "row_threshold": "阈值需在 1~9 分钟之间"}})
    from core.ui import locator_assert as la
    before = la.ASSERT_HELPERS
    la.use(name)
    assert "_ROW_ALIAS = {'文档话术X': '产品话术X'" in \
        la.ASSERT_HELPERS.replace(" ", "").replace(
            "文档话术X", "文档话术X") or "产品话术X" in la.ASSERT_HELPERS
    assert "_ROW_THRESHOLD = '阈值需在 1~9 分钟之间'" in la.ASSERT_HELPERS
    ast.parse(la.ASSERT_HELPERS)                 # 注入模板必须仍可解析
    la.use("")
    assert la.ASSERT_HELPERS == before           # 还原 = 逐字节一致


def test_element_names_overlay_and_runtime_sync():
    name = _mk_project("词表别名N", {"vocab_names.json": {
        "aliases": {"查询": ["检索"]},
        "icon_hints": {"提交": (".submit-fab",)}}})
    from core.ui import element_names as en
    before = en.ALIAS_HELPERS
    en.use(name)
    assert "检索" in en.ALIAS_HELPERS and ".submit-fab" in en.ALIAS_HELPERS
    ast.parse(en.ALIAS_HELPERS)
    en.use("")
    assert en.ALIAS_HELPERS == before


def test_vocab_apply_syncs_script_generator():
    name = _mk_project("词表同步P", {"vocab_alias.json": {
        "row_alias": {"同步探针": "同步产物"}}})
    from core.ui import locator_blocks as lb
    from core.ui import script_generator as sg
    from core.ui import vocab as vp
    vp.apply(name)
    assert sg.LOCATOR_HELPERS == lb.LOCATOR_HELPERS
    assert "同步产物" in sg.LOCATOR_HELPERS
    vp.apply("")
    assert sg.LOCATOR_HELPERS == lb.LOCATOR_HELPERS


# ---------------------------------------------------------------- C4 CLI/init

def test_cli_init_creates_scaffold(tmp_path, monkeypatch):
    import scripts.platform_init as pi
    from core import store
    # 项目目录走 store（临时作用域/单测注入都靠它），所以补的是 PROJECTS_DIR；
    # 以前补 pi.ROOT，改成 store 后会写进真实项目区。
    monkeypatch.setattr(store, "PROJECTS_DIR", str(tmp_path / "data" / "projects"))
    kb = str(tmp_path / "kb")
    assert pi.init_project("CLI冒烟项目", kb_dir=kb) == 0
    base = tmp_path / "data" / "projects" / "CLI冒烟项目"
    for rel in ("cases/ui", "data", "config", "docs", "README.md",
                "config/precondition.json", "config/skip_rules.json",
                "config/defect_webhook.json", "config/plates.json",
                "config/intent_routes.json"):
        assert (base / rel).exists(), rel
    # 幂等：二次 init 不覆盖
    assert pi.init_project("CLI冒烟项目", kb_dir=kb) == 0
    cfg = json.loads((base / "config" / "precondition.json").read_text(
        encoding="utf-8"))
    cfg["key_value"] = "A22222"
    (base / "config" / "precondition.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    pi.init_project("CLI冒烟项目", kb_dir=kb)
    assert json.loads((base / "config" / "precondition.json").read_text(
        encoding="utf-8"))["key_value"] == "A22222"


def test_cli_validate_and_intent(real_projects):
    from scripts import platform_cli as cli
    assert cli.main(["validate", os.path.join(
        pc.config_dir("商用大数据"), "precondition.json")]) == 0
    assert cli.main(["validate", "不存在的文件.json"]) == 1
    assert cli.main(["intent", "生成登录页的测试用例",
                     "--project", "商用大数据"]) == 0


# ------------------------------------------------------- C5 多项目隔离/冒烟

def test_multi_project_vocab_isolation():
    """两个项目各自的 row_alias 互不串台；切回空 = 内置。"""
    pa = _mk_project("隔离A", {"vocab_alias.json": {
        "row_alias": {"探针键": "A项目值"}}})
    pb = _mk_project("隔离B", {"vocab_alias.json": {
        "row_alias": {"探针键": "B项目值"}}})
    from core.ui import locator_assert as la
    la.use(pa)
    assert "'探针键': 'A项目值'" in la.ASSERT_HELPERS
    la.use(pb)
    assert "'探针键': 'B项目值'" in la.ASSERT_HELPERS
    assert "A项目值" not in la.ASSERT_HELPERS
    la.use("")
    assert "探针键" not in la.ASSERT_HELPERS


def test_demo_project_init_generate_smoke(tmp_path, monkeypatch, real_projects):
    """验收口径：全新演示项目 init + generate 冒烟（离线，不真机）。

    **必须落临时区**：以前这个用例直接 init 到 data/projects/演示项目/，
    每跑一次全量单测就往真实项目区留一个壳——正是本次要根除的污染。
    """
    import scripts.platform_init as pi
    from core import store

    monkeypatch.setattr(store, "PROJECTS_DIR", str(tmp_path / "projects"))
    assert pi.init_project("演示项目", kb_dir=str(tmp_path / "kb")) == 0
    import openpyxl
    xlsx = os.path.join(str(tmp_path), "projects", "演示项目", "cases", "ui",
                        "演示项目-冒烟.xlsx")
    if not os.path.isfile(xlsx):
        os.makedirs(os.path.dirname(xlsx), exist_ok=True)
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "演示模块"
        ws.append(["用例标题", "前置条件", "测试步骤", "预期结果"])
        ws.append(["【正向】打开查询页并搜索", "",
                   "1、进入「车辆查询」页面\n2、点击【查询】",
                   "1、页面打开\n2、查询发起"])
        wb.save(xlsx)
    import verify_batch_fix as vb
    from core.ui.script_generator import generate
    vb.CASE_XLSX = xlsx
    cases = vb.read_cases(xlsx)
    assert cases and "打开查询页" in cases[0]["用例标题"]
    rep: dict = {}
    script, _ = generate(cases, "http://127.0.0.1:8081", "演示项目",
                         report=rep)
    ast.parse(script)                                # 产物必须可解析
    assert "def _goto" in script                     # 登录/导航骨架在
    assert rep.get("assert_stats", {}).get("total", 0) >= 1


# ------------------------------------------- 通用性红线配置也进 schema（2026-11-01）
def test_business_words_baseline_shape_is_validated():
    """账本写坏 = 通用性闸形同虚设（值写成字符串，比较时抛异常被吞掉）。"""
    assert rs.validate_business_words(
        {"words": ["词"], "scope": ["core"], "baseline": {"a.py": 2}}) == []
    assert rs.validate_business_words({"words": "词"})
    assert rs.validate_business_words({"words": [], "scope": [],
                                       "baseline": {"a.py": "2"}})


def test_trace_boundary_shape_is_validated():
    assert rs.validate_trace_boundary({"keywords": ["悬浮"]}) == []
    assert rs.validate_trace_boundary({"keywords": "悬浮"})
    assert rs.validate_trace_boundary({"keywords": [""]})
    assert rs.validate_trace_boundary({"keywords": [], "kw": []})   # 未知字段


def test_validate_file_dispatches_generic_configs(tmp_path):
    for name, body, kind in (("business_words.json",
                              '{"words":["甲"],"scope":["core"],"baseline":{"a.py":1}}',
                              "business_words"),
                             ("trace_boundary.json",
                              '{"keywords":["悬浮"]}', "trace_boundary"),
                             ("recon_keywords.json",
                              '{"keywords":["甲产品"]}', "recon_keywords")):
        p = tmp_path / name
        p.write_text(body, encoding="utf-8")
        got_kind, errs = rs.validate_file(str(p))
        assert got_kind == kind and errs == []


def test_recon_keywords_shape_is_validated():
    """收录优先词：只有 keywords 一个字段，空串/写错类型都要拦。"""
    assert rs.validate_recon_keywords({"keywords": ["甲"]}) == []
    assert rs.validate_recon_keywords({"keywords": "甲"})
    assert rs.validate_recon_keywords({"keywords": [""]})
    assert rs.validate_recon_keywords({"keywords": [], "words": []})   # 未知字段


def test_recon_priority_keywords_are_project_config():
    """平台词表只放界面动作词；业务名词由项目配置追加，没配就等于没这些词。

    这条守的是通用性：把某个域的名词写进平台词表，换项目时「超量先保谁」的顺序
    会偏向原来那个域，属于典型的串味。
    """
    from core.ui import recon_collect as rc
    plat = rc.keywords()
    assert "查询" in plat and "上传" in plat
    assert plat == tuple(rc.KEYWORDS)                    # 不给项目 = 只有平台词
    name = _mk_project("词表扩展项目",
                       {"recon_keywords.json": {"keywords": ["甲产品", " ", "乙"]}})
    got = rc.keywords(name)
    assert "甲产品" in got and "乙" in got
    assert len(got) == len(rc.KEYWORDS) + 2              # 空串不算词
    assert rc.keywords("") == plat


def test_recon_rank_uses_given_words():
    """优先词是入参不是全局常量：传什么按什么排，方便按项目差异化。"""
    from core.ui import recon_collect as rc
    hit = {"role": "button", "name": "甲产品"}
    other = {"role": "button", "name": "某个按钮"}
    assert rc._rank(hit, ("甲产品",))[0] == 0
    assert rc._rank(other, ("甲产品",))[0] == 1
    assert rc._rank(other, ())[0] == 1                   # 没有词表也不崩
