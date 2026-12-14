"""web_agent 门禁 / 定性 / 修复红线 的确定性回归（不跑浏览器、不调模型）。

真跑浏览器与降级链的端到端验证在 scripts/selftest_web_agent.py。
本文件只锁住「代码能判的那部分规则」，避免以后改提示词时把硬边界改没了。
"""

import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from core.agents.web_agent import spec, tools  # noqa: E402


@pytest.fixture(autouse=True)
def _clean():
    """每个用例从干净会话开始；待确认计划表也清掉，避免串味。"""
    tools.reset()
    tools._PLANS.clear()
    yield
    tools.reset()


def _j(raw):
    return json.loads(raw)


def _case_file(tmp_path):
    import openpyxl

    path = tmp_path / "【自检】-UI测试用例-20261026.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["用例编号", "用例标题", "测试步骤", "预期结果", "优先级", "页面菜单"])
    ws.append(["UI-001", "【正向】输入车牌号查询", "1、在「车牌号」输入框输入「粤B12345」；2、点击【查询】",
               "显示查询结果", "P0", "车辆查询"])
    ws.append(["UI-002", "【异常】账号权限不足查看明细", "1、查看数据库校验结果",
               "提示无权限", "P1", "车辆查询"])
    wb.save(str(path))
    return str(path)


def test_gate_blocks_pytest_before_approval():
    """未确认计划时，执行一律被拦下（模型无法自行放行）。"""
    res = _j(tools.run_pytest.invoke({"base_url": "http://127.0.0.1:8081"}))
    assert res["blocked"] is True
    assert "计划未获人工确认" in res["error"]


def test_plan_pending_then_approve_by_token():
    plan = _j(tools.plan_gate.invoke({"base_url": "http://127.0.0.1:8081"}))
    assert plan["status"] == "pending_approval"
    token = tools.pending_token()
    assert token and "token" not in plan          # 令牌只回页面，不进模型上下文
    assert tools.approve("错的令牌") is False
    assert tools.approve(token) is True
    again = _j(tools.plan_gate.invoke({"base_url": "http://127.0.0.1:8081"}))
    assert again["status"] == "approved"


def test_plan_reports_scope_from_cases(tmp_path):
    case_file = _case_file(tmp_path)
    plan = _j(tools.plan_gate.invoke({"case_file": case_file}))["plan"]
    assert plan["total_cases"] == 2
    assert plan["pages"] == ["车辆查询"]
    assert "车辆查询" in plan["scope"]


def test_guard_repair_rejects_product_expectation_change():
    """改期望文案 = 改产品断言，必须拒绝；只改定位器要放行。"""
    deny = spec.guard_repair('expect(page).to_have_text("查询结果")',
                             'expect(page).to_have_text("")')
    assert deny and "禁止修改产品断言预期" in deny
    assert spec.guard_repair('page.get_by_label("车牌号-X")',
                             'page.get_by_label("车牌号")') is None
    assert spec.guard_repair('expect(page.get_by_label("A")).to_have_text("X")',
                             'expect(page.get_by_label("B")).to_have_text("X")') is None


def test_guard_repair_rejects_assert_and_syscall():
    assert spec.guard_repair("pass", "assert 1 == 1")
    assert spec.guard_repair("pass", "    os.system('rm -rf /')")
    assert spec.guard_repair("", "page.reload()")


def test_classify_three_categories():
    assert spec.classify(
        "playwright._impl._errors.TimeoutError: Locator.fill: Timeout 30000ms exceeded."
    )["category"] == "脚本问题"
    assert spec.classify(
        "AssertionError: Locator expected to have text\nExpected string: '查询结果'\n"
        "Received string: ''")["category"] == "产品缺陷"
    assert spec.classify(
        "Error: page.goto: net::ERR_CONNECTION_REFUSED at http://127.0.0.1:8081/"
    )["category"] == "环境或数据问题"
    assert spec.classify("something odd happened")["category"] == "脚本问题"


def test_scan_script_flags_out_of_bound():
    risks = spec.scan_script("import requests\nrequests.get('https://example.com/x')\n")
    rules = {r["rule"] for r in risks}
    assert "访问非本机地址" in rules and "系统调用/外网请求" in rules
    assert spec.scan_script("page.goto('http://127.0.0.1:8081/')") == []


def test_script_path_guard_blocks_outside_archive():
    assert spec.guard_script_path(os.path.join(ROOT, "start.py"))
    assert spec.guard_script_path("") == "脚本文件不存在"


# ---------------------------------------------------------------- 异步任务
class _Form:
    """最小表单桩：只要 getfirst，够 view_ui_agent_post 用。"""

    def __init__(self, data):
        self.data = dict(data)

    def getfirst(self, k, d=None):
        v = self.data.get(k)
        return d if v is None else v


def test_ui_agent_job_exposes_agent_status():
    """Agent 任务：跑完的结论走 agent_status，结果本体留在服务端。"""
    import web.case_jobs as case_jobs

    jid = case_jobs._jid()
    case_jobs._new_job(jid, type="ui_agent", fields={"mode": "full"}, result={})
    p = case_jobs.progress(jid)
    assert p["status"] == "running"
    assert p["agent_status"] == "" and p["result_ready"] is False
    case_jobs._finish(jid, status="done", result={"status": "pending_approval",
                                                  "script": "x.py"})
    p = case_jobs.progress(jid)
    assert p["status"] == "done" and p["agent_status"] == "pending_approval"
    assert p["result_ready"] is True and p["has_script"] is True
    assert "result" not in p          # 几 KB 的结果不随轮询反复传输


def test_case_job_progress_unchanged():
    """用例生成的轮询字段不能被 Agent 任务污染（前端在用）。"""
    import web.case_jobs as case_jobs

    jid = case_jobs._jid()
    case_jobs._new_job(jid, type="full", project="p", kind="ui")
    p = case_jobs.progress(jid)
    assert set(p) == {"ok", "status", "steps", "count", "end_reason", "error",
                      "type", "regen_round", "elapsed"}


def test_ui_agent_post_returns_progress_page(monkeypatch):
    """POST /ui/agent 不再同步跑：只建 job、立刻回轮询页。"""
    import web.app2 as app
    import web.case_jobs as case_jobs

    def fake_create(fields, on_start=None):
        jid = "jtest-async"
        case_jobs._new_job(jid, type="ui_agent", fields=dict(fields), result={})
        return jid

    monkeypatch.setattr(case_jobs, "create_ui_agent", fake_create)
    html = app.view_ui_agent_post(_Form({"mode": "full", "case_file": "a.xlsx",
                                         "base_url": "http://127.0.0.1:8081"}))
    assert 'var jid = "jtest-async"' in html
    assert "/ui/agent/progress" in html and "/ui/agent/result" in html
    assert case_jobs.progress("jtest-async")["type"] == "ui_agent"


def test_ui_agent_post_view_never_calls_graph_directly():
    """守死异步：视图里出现 graph.run 说明又退回同步执行了。"""
    import glob
    src = "".join(open(p, encoding="utf-8").read()
                  for p in sorted(glob.glob(os.path.join(ROOT, "web", "app2*.py"))))
    seg = src[src.index("def view_ui_agent_post"):src.index("def _agent_progress_page")]
    assert "graph.run" not in seg and "import graph" not in seg
    assert "case_jobs.create_ui_agent" in seg


def test_ui_agent_result_page_handles_missing_job():
    import web.app2 as app

    html = app.view_ui_agent_result({"jid": ["不存在的任务"]})
    assert "任务不存在或已过期" in html


def test_ui_agent_jobs_are_serialized(monkeypatch):
    """连点两次提交 = 两个任务，必须串行（Agent 中间状态是进程级单例）。"""
    import time

    import core.agents.web_agent.graph as wg
    import web.case_jobs as case_jobs

    active = {"now": 0, "max": 0}

    def fake_run(**kw):
        active["now"] += 1
        active["max"] = max(active["max"], active["now"])
        time.sleep(0.3)
        active["now"] -= 1
        return {"status": "done", "run": {"passed": 2}, "end_reason": "normal"}

    monkeypatch.setattr(wg, "run", fake_run)
    j1 = case_jobs.create_ui_agent({"mode": "full"})
    j2 = case_jobs.create_ui_agent({"mode": "full"})
    deadline = time.time() + 15
    while time.time() < deadline:
        if all((case_jobs.get(j) or {}).get("status") != "running" for j in (j1, j2)):
            break
        time.sleep(0.05)
    assert active["max"] == 1                      # 同一时刻只有一个 Agent 在跑
    queued = [j for j in (j1, j2)
              if any("[排队]" in s for s in (case_jobs.get(j) or {}).get("steps", []))]
    assert len(queued) == 1                        # 后到的那个留下排队记录
    assert case_jobs.get(j1)["result"]["status"] == "done"
