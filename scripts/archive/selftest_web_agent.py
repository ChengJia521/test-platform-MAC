#!/usr/bin/env python3
"""web_agent 四条路径自验证：真跑 chromium、真跑 pytest，不用大模型。

用法：
    .venv\\Scripts\\python.exe scripts\\selftest_web_agent.py [--keep]

四条路径：
    1 正常路径   列用例 → 计划 → 门禁拦截 → 人工确认 → 生成脚本 → 执行通过
    2 失败诊断   故意写坏 locator → 执行失败 → 定性脚本问题 → 修复 → 复跑通过
                 （另验「改断言预期」被拒 + 文案不符定性为产品缺陷）
    3 超迭代降级 主模型异常 → 直连 generate + venv 跑 pytest，仍能执行
    4 现有链路    /ui 各路由与视图函数仍在，step_patterns/data_files 未被改动
    5 异步进度    真起平台服务走 HTTP：提交 /ui/agent 立即返回进度页 →
                 长跑期间轮询到运行中日志 → 完成跳结果页出统计（真 pytest）

自检会临时在被测端口起一个演示页（18081），跑完清理自己产生的文件。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
# 本机有 HTTP 代理时，打向 127.0.0.1 的请求会被送进代理（平台启动脚本同样放行）。
os.environ["NO_PROXY"] = os.environ.get("NO_PROXY", "") + ",127.0.0.1,localhost"
os.environ["no_proxy"] = os.environ["NO_PROXY"]

import core.store as store  # noqa: E402
from core import eval_area  # noqa: E402
from core.agents.web_agent import spec, tools  # noqa: E402

PORT = 18081
BASE = f"http://127.0.0.1:{PORT}/"
APP_PORT = 18082          # 自检时临时起的平台服务（验证 /ui/agent 的异步与轮询）
APP_BASE = f"http://127.0.0.1:{APP_PORT}"
PROJECT = "Agent自检"
DEMO = """<!doctype html><html lang="zh"><head><meta charset="utf-8">
<title>车辆实时位置</title></head><body>
<h3>车辆查询 · 单车实时位置</h3>
<label>车牌号 <input id="plate" name="plate"></label>
<label>车牌颜色 <select id="color" name="color">
<option>蓝色</option><option>黄绿色</option><option>黄色</option></select></label>
<button id="q" onclick="document.getElementById('out').textContent=
 '查询结果：' + document.getElementById('plate').value + ' / ' + document.getElementById('color').value">
查询</button>
<div id="out">查询结果</div>
</body></html>"""

RESULTS: list[tuple[str, bool, str]] = []
LAST: dict = {}


# ------------------------------------------------------------------ 演示页
class _Demo(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        body = DEMO.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):  # noqa: ANN002
        pass


def _serve() -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), _Demo)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


# ------------------------------------------------------------------ 用例夹具
def _case_file() -> str:
    import openpyxl

    d = os.path.join(store.PROJECTS_DIR, "_agent_selftest", "cases", "ui")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"【{PROJECT}】-UI测试用例-{store.today()}.xlsx")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "车辆查询-实时位置"
    ws.append(["用例编号", "用例标题", "测试步骤", "预期结果", "优先级", "页面菜单"])
    ws.append(["UI-001", "【正向】输入车牌号查询车辆位置",
               "1、在「车牌号」输入框输入「粤B12345」；2、点击【查询】",
               "1、车牌号可输入；2、结果区显示查询结果：粤B12345", "P0", "车辆查询"])
    ws.append(["UI-002", "【正向】选择车牌颜色后查询车辆位置",
               "1、「车牌颜色」选择「黄绿色」；2、点击【查询】",
               "1、颜色可选为黄绿色；2、结果区按黄绿色筛选", "P1", "车辆查询"])
    wb.save(path)
    return path


def _j(raw) -> dict:
    try:
        return json.loads(raw)
    except Exception:  # noqa: BLE001
        return {"ok": False, "raw": str(raw)}


def _rec(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    print(("PASS  " if ok else "FAIL  ") + name + (f" · {detail}" if detail else ""))


# ------------------------------------------------------------------ 路径 1
def path1(case_file: str) -> None:
    tools.reset()
    plan = _j(tools.plan_gate.invoke({"case_file": case_file, "base_url": BASE}))
    pending = plan.get("status") == "pending_approval"
    token = tools.pending_token()
    blocked = _j(tools.run_pytest.invoke({"base_url": BASE}))
    gate_ok = blocked.get("blocked") is True
    _rec("1a 计划挂起 + 未确认执行被门禁拦截", pending and gate_ok and bool(token),
         f"令牌 {token[:6]}…；拦截返回 {blocked.get('error', '')[:28]}")

    tools.approve(token)
    again = _j(tools.plan_gate.invoke({"case_file": case_file, "base_url": BASE}))
    gen = _j(tools.gen_ui_script.invoke({"case_file": case_file, "base_url": BASE}))
    LAST["script"] = gen.get("file", "")
    run = _j(tools.run_pytest.invoke({"script": LAST["script"], "base_url": BASE}))
    ok = (again.get("status") == "approved" and gen.get("ok")
          and run.get("returncode") == 0 and run.get("passed", 0) >= 2)
    _rec("1b 人工确认 → 生成脚本 → 执行通过", ok,
         f"用例 {gen.get('functions')} 条，通过 {run.get('passed')} / 失败 {run.get('failed')}；"
         f"报告 {os.path.basename(str(run.get('report', '')))}")


# ------------------------------------------------------------------ 路径 2
def path2(case_file: str) -> None:
    tools.reset()
    _j(tools.plan_gate.invoke({"case_file": case_file, "base_url": BASE}))
    tools.approve(tools.pending_token())
    script = LAST.get("script") or ""
    orig, broken = 'page.get_by_label("车牌号")', 'page.get_by_label("车牌号-错误")'
    text = open(script, encoding="utf-8").read()
    open(script, "w", encoding="utf-8").write(text.replace(orig, broken, 1))

    bad = _j(tools.run_pytest.invoke({"script": script, "base_url": BASE}))
    diag = _j(tools.diagnose_failure.invoke({}))
    _rec("2a 失败场景：故意写坏 locator → 判定为脚本问题",
         bad.get("failed", 0) >= 1 and diag.get("category") == "脚本问题",
         f"失败 {bad.get('failed')} 条；定性 {diag.get('category')} "
         f"({diag.get('confidence')})；截图 {len(diag.get('screenshots') or [])} 张")

    deny = spec.guard_repair('expect(page).to_have_text("查询结果")',
                            'expect(page).to_have_text("")')
    prod = spec.classify("AssertionError: Locator expected to have text\n"
                         "Expected string: '查询结果'\nReceived string: ''")
    _rec("2b 红线：改断言预期被拒 + 文案不符判为产品缺陷",
         bool(deny) and prod.get("category") == "产品缺陷", str(deny)[:40])

    rep = _j(tools.repair_script.invoke({"old": broken, "new": orig,
                                        "reason": "定位器文案写错，恢复为页面真实标签",
                                        "script": script}))
    after = _j(tools.run_pytest.invoke({"script": script, "base_url": BASE}))
    _rec("2c 修复后复跑通过", rep.get("ok") and after.get("returncode") == 0,
         f"改动第 {rep.get('repair', {}).get('line')} 行，备份 "
         f"{os.path.basename(str(rep.get('backup', '')))}；通过 {after.get('passed')} 条")


# ------------------------------------------------------------------ 路径 3
def path3(case_file: str) -> None:
    import core.agents.web_agent.graph as wg

    class _Boom:
        def invoke(self, *a, **k):  # noqa: ANN002, ANN003
            raise RuntimeError("模拟主模型 429 限流")

        def bind_tools(self, *a, **k):  # noqa: ANN002, ANN003
            return self

    wg._LLM = _Boom()
    try:
        r1 = wg.run(mode="full", case_file=case_file, base_url=BASE)
        _rec("3a 主模型异常 → 降级出计划并挂起（不绕过门禁）",
             r1.get("end_reason") == "fallback" and r1.get("status") == "pending_approval"
             and bool(r1.get("confirm_token")),
             f"end_reason={r1.get('end_reason')}；令牌 {str(r1.get('confirm_token'))[:6]}…")
        r2 = wg.run(mode="full", case_file=case_file, base_url=BASE,
                    approve_token=r1.get("confirm_token", ""))
        run = r2.get("run") or {}
        _rec("3b 确认后降级链直连执行成功（现有流水线可用）",
             r2.get("end_reason") == "fallback" and run.get("returncode") == 0,
             f"通过 {run.get('passed')} 条，脚本 {os.path.basename(str(r2.get('script', '')))}")
    finally:
        wg._LLM = None


# ------------------------------------------------------------------ 路径 4
def path4() -> None:
    import web.app2 as app

    names = ("view_ui", "view_ui_extract", "view_ui_run", "view_ui_exec",
             "view_ui_exec_post", "view_ui_agent", "view_ui_agent_post")
    have = all(hasattr(app, n) for n in names)
    pages = [len(app.view_ui({})), len(app.view_ui_agent({"script": [""], "url": [""]})),
             len(app._agent_result_page(
                 {"status": "pending_approval", "iteration": 1, "end_reason": "gate_pending",
                  "plan": spec.build_plan(LAST.get("case_file", ""), BASE, "chromium",
                                          automatable=["a"]),
                  "confirm_token": "t", "steps": ["x"]},
                 {"mode": "full", "case_file": "", "base_url": BASE}))]
    src = open(os.path.join(ROOT, "web", "server2.py"), encoding="utf-8").read()
    routed = src.count('"/ui/agent"') == 2
    from core.ui import data_files, step_patterns  # noqa: F401  翻译规则未被改动仍可导入
    _rec("4 现有 /ui 链路与路由完好", have and all(p > 5000 for p in pages) and routed,
         f"视图 {len(names)} 个；页面渲染 {pages}；/ui/agent 路由 {src.count('/ui/agent')} 处")


# ------------------------------------------------------------------ 路径 5
class _SlowStub:
    """桩模型：按脚本依次返回工具调用，每次调用先 sleep，模拟真实长跑。

    异步链路要验的是「跑的过程中页面能轮询到进度」，任务必须真持续一段
    时间；不 sleep 的话 job 在第一次轮询前就结束了，测不到 running 态。
    """

    def __init__(self, calls, sleep: float = 2.0):
        self.calls = list(calls)
        self.sleep = sleep
        self.n = 0

    def invoke(self, messages, *a, **k):  # noqa: ANN002, ANN003
        from langchain_core.messages import AIMessage

        time.sleep(self.sleep)
        if not self.calls:
            return AIMessage(content="本轮处理完成。")
        name, args = self.calls.pop(0)
        self.n += 1
        return AIMessage(content="", tool_calls=[
            {"name": name, "args": args, "id": f"call_{self.n}", "type": "tool_call"}])

    def bind_tools(self, *a, **k):  # noqa: ANN002, ANN003
        return self


def _post(url: str, data: dict) -> str:
    body = urllib.parse.urlencode(data).encode("utf-8")
    with urllib.request.urlopen(url, data=body, timeout=60) as r:
        return r.read().decode("utf-8")


def _get(url: str) -> str:
    with urllib.request.urlopen(url, timeout=120) as r:
        return r.read().decode("utf-8")


def _poll(jid: str, limit: float = 300) -> list[dict]:
    """按前端同样的节奏轮询进度，直到任务结束（或超时）。"""
    polls: list[dict] = []
    t0 = time.time()
    while time.time() - t0 < limit:
        d = json.loads(_get(f"{APP_BASE}/ui/agent/progress?jid="
                            f"{urllib.parse.quote(jid)}"))
        polls.append(d)
        if not d.get("ok") or d.get("status") != "running":
            break
        time.sleep(0.4)
    return polls


def _jid_of(html: str) -> str:
    m = re.search(r'var jid = "([^"]+)"', html or "")
    return m.group(1) if m else ""


def path5(case_file: str) -> None:
    """长跑任务期间前端能轮询到进度、完成后正常出结果（真实 HTTP 链路）。"""
    import web.server2 as server2
    import web.case_jobs as case_jobs
    import core.agents.web_agent.graph as wg

    srv = ThreadingHTTPServer(("127.0.0.1", APP_PORT), server2.Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        # --- 第一次提交：模型计划 → 门禁挂起（不驱动浏览器）
        wg._LLM = _SlowStub([("plan_gate", {"case_file": case_file, "base_url": BASE})])
        jid = _jid_of(_post(f"{APP_BASE}/ui/agent", {
            "mode": "full", "case_file": case_file, "base_url": BASE,
            "browser": "chromium"}))
        polls = _poll(jid)
        with_steps = [p for p in polls if p.get("status") == "running" and p.get("steps")]
        # 「进度在推进」有两条证据，取其一即算：日志条数变多，或多次抓到运行中状态。
        counts = {len(p["steps"]) for p in with_steps}
        grew = len(counts) >= 2 or len(with_steps) >= 3
        last = polls[-1] if polls else {}
        _rec("5a 提交即返回进度页 + 长跑期间轮询到进度",
             bool(jid) and grew and last.get("status") == "done"
             and last.get("agent_status") == "pending_approval",
             f"轮询 {len(polls)} 次，{len(with_steps)} 次抓到运行中日志"
             + (f"（条数 {sorted(counts)}）" if with_steps else "")
             + f"；终态 {last.get('status')}/{last.get('agent_status')}")

        # --- 结果页：计划待确认，能点确认；确认后用真实 pytest 长跑
        job = case_jobs.get(jid) or {}
        token = (job.get("result") or {}).get("confirm_token", "")
        gate_page = _get(f"{APP_BASE}/ui/agent/result?jid={urllib.parse.quote(jid)}")
        wg._LLM = _SlowStub([
            ("gen_ui_script", {"case_file": case_file, "base_url": BASE}),
            ("run_pytest", {"base_url": BASE})])
        jid2 = _jid_of(_post(f"{APP_BASE}/ui/agent", {
            "mode": "full", "case_file": case_file, "base_url": BASE,
            "browser": "chromium", "approve_token": token}))
        polls2 = _poll(jid2)
        last2 = polls2[-1] if polls2 else {}
        run = ((case_jobs.get(jid2) or {}).get("result") or {}).get("run") or {}
        page2 = _get(f"{APP_BASE}/ui/agent/result?jid={urllib.parse.quote(jid2)}")
        running2 = sum(1 for p in polls2 if p.get("status") == "running")
        _rec("5b 确认后长跑执行 → 完成后结果页出通过/失败统计",
             "确认执行计划并开始执行" in gate_page
             and last2.get("status") == "done" and last2.get("agent_status") == "done"
             and run.get("returncode") == 0 and run.get("passed", 0) >= 2
             and "执行结果" in page2 and "通过" in page2,
             f"计划页有确认按钮={('确认执行计划并开始执行' in gate_page)}；"
             f"执行轮询 {len(polls2)} 次（运行中 {running2} 次）；"
             f"通过 {run.get('passed')} / 失败 {run.get('failed')}；"
             f"结果页 {len(page2)} 字符")
    finally:
        wg._LLM = None
        srv.shutdown()


# ------------------------------------------------------------------ main
def _main() -> int:
    keep = "--keep" in sys.argv
    srv = _serve()
    case_file = _case_file()
    LAST["case_file"] = case_file
    print(f"演示页 {BASE} · 用例 {os.path.basename(case_file)}\n" + "-" * 66)
    t0 = time.time()
    try:
        for fn in (path1, path2, path3, path5):
            try:
                fn(case_file)
            except Exception as e:  # noqa: BLE001
                _rec(f"{fn.__name__} 异常", False, f"{type(e).__name__}: {e}")
        try:
            path4()
        except Exception as e:  # noqa: BLE001
            _rec("path4 异常", False, f"{type(e).__name__}: {e}")
    finally:
        srv.shutdown()
        if not keep:
            for p in (store.project_dir(PROJECT),
                      os.path.join(store.PROJECTS_DIR, "_agent_selftest")):
                shutil.rmtree(p, ignore_errors=True)
            for d in os.listdir(store.REPORTS_DIR):
                if d.startswith(f"{PROJECT}-"):
                    shutil.rmtree(os.path.join(store.REPORTS_DIR, d), ignore_errors=True)

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print("-" * 66)
    print(f"合计 {passed}/{len(RESULTS)} PASS · 耗时 {time.time() - t0:.1f}s"
          + ("" if keep else " · 已清理自检产物"))
    return 0 if passed == len(RESULTS) else 1


def main() -> int:
    """自检产物落评估区（data/eval/_tmp_projects/），跑完自动删。"""
    with eval_area.temp_projects("selftest_web_agent"):
        return _main()


if __name__ == "__main__":
    sys.exit(main())
