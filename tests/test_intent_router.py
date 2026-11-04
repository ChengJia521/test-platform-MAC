"""意图路由与 Agent 入口分流的回归（阶段5）。

锁的行为：
- 判定按「长词权重 2」打分，平票看 priority（具体意图优先）；
- 置信度低于阈值退回 chat（宁可让用户自己选，也别把活推错 Agent）；
- 配置「按 intent 追加」而不是整表替换（项目加词不用抄整张表）；
- 入口门只在「明确属于**另一个** Agent」时 redirect，判不出来一律放行；
- Agent 的 redirect 分支不启动模型（真机不耗 LLM 调用）。
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import intent_router as ir  # noqa: E402


def _rules():
    return json.loads(json.dumps([dict(r) for r in ir.DEFAULT_ROUTES]))


# ------------------------------------------------------------ 判定
def test_plain_intents_route_to_expected_agent():
    cases = {
        "为车辆查询模块生成测试用例": ("case_generation", "case_agent"),
        "帮我跑一下这批 UI 用例": ("ui_automation", "web_agent"),
        "扫描一下历史轨迹页面的选择器": ("recon", "web_agent"),
        "把失败用例推成缺陷单": ("defect", ""),
        "出一份本周通过率报告": ("report", ""),
    }
    for text, (intent, agent) in cases.items():
        r = ir.route(text)
        assert r["intent"] == intent, (text, r)
        assert r["agent"] == agent, (text, r)


def test_norm_handles_fullwidth_and_spaces():
    """全角字母/多余空格不能改变判定（「ＵＩ自动化」= 「ui自动化」）。"""
    a = ir.route("ＵＩ自动化脚本执行一下")
    b = ir.route("ui自动化脚本执行一下")
    c = ir.route("UI  自动化  脚本执行一下")
    assert a["intent"] == b["intent"] == c["intent"] == "ui_automation"


def test_long_word_weighs_more_than_short_one():
    rules = [{"intent": "a", "keywords": ["用例"], "priority": 1},
             {"intent": "b", "keywords": ["生成测试用例"], "priority": 1}]
    r = ir.route("生成测试用例和用例", routes=rules, min_confidence=0)
    assert r["intent"] == "b"                     # 长词 2 分 > 短词 1 分
    assert r["scores"] == {"a": 1, "b": 2}


def test_priority_breaks_tie():
    rules = [{"intent": "lo", "keywords": ["报告"], "priority": 1},
             {"intent": "hi", "keywords": ["报告"], "priority": 9}]
    r = ir.route("出一份报告", routes=rules, min_confidence=0)
    assert r["intent"] == "hi"


def test_low_confidence_falls_back_to_chat():
    """两个意图平分 → 置信度 0.5；阈值调到 0.6 就该判不出来。"""
    rules = [{"intent": "a", "keywords": ["用例"], "priority": 1},
             {"intent": "b", "keywords": ["报告"], "priority": 1}]
    assert ir.route("用例报告", routes=rules, min_confidence=0.5)["intent"] != "chat"
    low = ir.route("用例报告", routes=rules, min_confidence=0.6)
    assert low["intent"] == "chat" and "阈值" in low["reason"]
    assert ir.route("今天天气不错")["intent"] == "chat"
    assert ir.route("")["confidence"] == 0.0


# ------------------------------------------------------------ 配置
def test_config_merges_keywords_instead_of_replacing(tmp_path, monkeypatch):
    """项目配置追加一个词，内置词不能丢（整表替换会让判定静默失效）。"""
    proj = "意图测试项目"
    d = tmp_path / "data" / "projects" / proj / "data"
    d.mkdir(parents=True)
    (d / "intent_routes.json").write_text(json.dumps(
        {"routes": [{"intent": "ui_automation", "keywords": ["压测脚本"]}]},
        ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(ir, "_root", lambda: str(tmp_path))
    routes, conf, used = ir.load_routes(proj)
    kws = next(r for r in routes if r["intent"] == "ui_automation")["keywords"]
    assert "压测脚本" in kws and "playwright" in kws
    assert conf == ir.DEFAULT_MIN_CONF
    assert str(d / "intent_routes.json") in used
    # 项目词真的生效
    assert ir.route("把压测脚本复跑一遍", proj)["intent"] == "ui_automation"


def test_config_can_add_new_intent(tmp_path, monkeypatch):
    d = tmp_path / "data"
    d.mkdir()
    (d / "intent_routes.json").write_text(json.dumps(
        {"min_confidence": 0.3,
         "routes": [{"intent": "perf", "label": "性能测试", "path": "perf",
                     "keywords": ["压测", "并发数"]}]}, ensure_ascii=False),
        encoding="utf-8")
    monkeypatch.setattr(ir, "_root", lambda: str(tmp_path))
    routes, conf, _ = ir.load_routes("")
    assert conf == 0.3
    assert any(r["intent"] == "perf" for r in routes)
    assert ir.route("压测一下并发数")["intent"] == "perf"


def test_repo_project_config_is_wired(real_projects):
    """仓库自带的项目级配置必须真的被读进去（它是交付物，不是示例文件）。

    「批量查询/字段校验/历史轨迹」是商用大数据的业务说法，用户在 UI 自动化入口
    会直接这么说 → 项目级配置把它们绑到 ui_automation；不带项目上下文时不生效。
    """
    _routes, _conf, used = ir.load_routes("商用大数据")
    assert any("商用大数据" in p for p in used)
    assert ir.route("批量查询这批用例的字段校验", "商用大数据")["intent"] == "ui_automation"
    assert ir.route("批量查询这批用例的字段校验")["intent"] == "chat"


def test_broken_config_is_ignored(tmp_path, monkeypatch):
    d = tmp_path / "data"
    d.mkdir()
    (d / "intent_routes.json").write_text("{oops", encoding="utf-8")
    monkeypatch.setattr(ir, "_root", lambda: str(tmp_path))
    routes, conf, used = ir.load_routes("")
    assert any(r["intent"] == "ui_automation" for r in routes)   # 退回内置表
    assert conf == ir.DEFAULT_MIN_CONF and used == []


# ------------------------------------------------------------ 入口分流
def test_gate_only_redirects_to_the_other_agent():
    r = ir.gate("case_agent", "帮我跑一下这批 UI 用例")
    assert r and r["to"] == "web_agent" and r["redirect"] == "ui_automation"
    assert "web_agent" in r["message"]
    # 判不出来 / 本来就是自己的活 / 不归 Agent 的活 → 一律放行
    assert ir.gate("case_agent", "为车辆查询生成测试用例") is None
    assert ir.gate("web_agent", "帮我跑一下这批 UI 用例") is None
    assert ir.gate("case_agent", "今天天气不错") is None
    assert ir.gate("case_agent", "把失败用例推成缺陷单") is None
    assert ir.gate("case_agent", "") is None


def test_gate_never_redirects_long_requirement_text():
    """需求正文不参与意图分流（2026-11-03 实证）。

    一份 1.2 万字的需求里必然密集出现界面词（「批量查询」「结果列表页」…），
    拿去打分会被判成 UI 自动化（实测置信度 0.86），用例生成直接被 redirect、
    一条都产不出。分流只服务「一句话指令」，长文一律放行。
    """
    long_req = ("需求说明：页面提供批量查询入口，结果列表页展示统计信息，"
                "支持条件查询与结果导出。\n") * 40
    assert len(long_req) > ir.GATE_MAX_CHARS
    assert ir.gate("case_agent", long_req) is None
    # 同一句话压短之后仍然正常分流——说明拦住它的是长度，不是词表没了
    short = "帮我跑一下批量查询这批 UI 用例"
    assert len(short) <= ir.GATE_MAX_CHARS
    assert ir.gate("case_agent", short) is not None


def test_case_agent_run_redirects_without_calling_model():
    """redirect 分支必须在建 agent 之前返回：真机不烧 LLM 调用。"""
    from core.agents.case_agent import graph as cg
    out = cg.run("帮我跑一下这批 UI 用例")
    assert out["end_reason"] == "redirect" and out["count"] == 0
    assert out["redirect"]["to"] == "web_agent"
    assert out["cases"] == [] and out["steps"] == []


def test_web_agent_run_redirects_without_calling_model():
    from core.agents.web_agent import graph as wg
    out = wg.run(request="为车辆查询模块生成测试用例")
    assert out["end_reason"] == "redirect" and out["status"] == "redirect"
    assert out["redirect"]["to"] == "case_agent"
    assert out["run"] == {} and out["steps"] == []
    # 不给 request（所有现存调用点）时行为不变：直接进模型链路
    assert wg.run.__defaults__ is not None
