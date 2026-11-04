"""web_agent 真实模型端到端自检：计划 → 人工确认 → 生成脚本 → 执行。

与 selftest_web_agent.py 的区别：那份用桩模型跑确定性链路（免费、可重复），
这份调真实大模型（DeepSeek），验证 System Prompt、门禁话术与 ReAct 循环真的收敛。
会消耗平台 API 额度；跑完自动清理 真模型自检 项目的脚本与报告。

用法：.venv\\Scripts\\python.exe scripts\\selftest_web_agent_real.py
"""

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["NO_PROXY"] = "127.0.0.1,localhost"
os.environ["no_proxy"] = os.environ["NO_PROXY"]
for line in open(os.path.join(ROOT, ".env"), encoding="utf-8").read().splitlines():
    if "=" in line and not line.startswith("#"):
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())

import core.store as store
from core import eval_area
from core.agents.web_agent import graph
run = graph.run

# 自检产物（脚本/报告/用例）全落评估区，退出即删；不再往
# data/projects/真模型自检/、data/projects/_realrun/ 留壳。
_SCOPE = eval_area.temp_projects("selftest_web_agent_real")
_SCOPE.__enter__()

PORT = 18084
BASE = f"http://127.0.0.1:{PORT}/"
DEMO = """<!doctype html><html lang="zh"><head><meta charset="utf-8"></head><body>
<h3>车辆查询 · 单车实时位置</h3>
<label>车牌号 <input id="plate"></label>
<label>车牌颜色 <select id="color"><option>蓝色</option><option>黄绿色</option></select></label>
<button onclick="document.getElementById('out').textContent='查询结果：'+document.getElementById('plate').value">
查询</button><div id="out">查询结果</div></body></html>"""


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        b = DEMO.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def log_message(self, *a):
        pass


srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()

import openpyxl

d = os.path.join(store.PROJECTS_DIR, "_realrun", "cases", "ui")
os.makedirs(d, exist_ok=True)
case_file = os.path.join(d, f"【真模型自检】-UI测试用例-{store.today()}.xlsx")
wb = openpyxl.Workbook()
ws = wb.active
ws.append(["用例编号", "用例标题", "测试步骤", "预期结果", "优先级", "页面菜单"])
ws.append(["UI-001", "【正向】输入车牌号查询车辆位置",
           "1、在「车牌号」输入框输入「粤B12345」；2、点击【查询】",
           "1、车牌号可输入；2、结果区显示查询结果：粤B12345", "P0", "车辆查询"])
ws.append(["UI-002", "【正向】选择车牌颜色后查询车辆位置",
           "1、「车牌颜色」选择「黄绿色」；2、点击【查询】",
           "1、颜色可选为黄绿色；2、结果区按黄绿色筛选", "P1", "车辆查询"])
wb.save(case_file)

t0 = time.time()
r1 = run(mode="full", case_file=case_file, base_url=BASE)
print("=" * 70)
print(f"[第 1 次] status={r1['status']} end_reason={r1['end_reason']} "
      f"轮次={r1['iteration']} 耗时={time.time() - t0:.1f}s")
for s in r1["steps"]:
    print("   ", s[:180])
print("    计划:", json.dumps({k: r1["plan"].get(k) for k in
                              ("total_cases", "to_run", "scope", "browser")},
                             ensure_ascii=False))
print("    令牌:", r1["confirm_token"][:8] + "…", "| 模型结论:", r1["answer"][:120])

if r1["confirm_token"]:
    t1 = time.time()
    r2 = run(mode="full", case_file=case_file, base_url=BASE,
             approve_token=r1["confirm_token"])
    print("=" * 70)
    print(f"[第 2 次] status={r2['status']} end_reason={r2['end_reason']} "
          f"轮次={r2['iteration']} 耗时={time.time() - t1:.1f}s")
    for s in r2["steps"]:
        print("   ", s[:180])
    run_res = r2.get("run") or {}
    print("    执行:", {k: run_res.get(k) for k in
                      ("returncode", "passed", "failed", "errors", "screenshots")})
    print("    诊断:", (r2.get("diagnosis") or {}).get("category"))
    print("    修复:", len(r2.get("repairs") or []))
    print("    结论:", (r2.get("answer") or "")[:300])

srv.shutdown()
import shutil

shutil.rmtree(store.project_dir("真模型自检"), ignore_errors=True)
shutil.rmtree(os.path.join(store.PROJECTS_DIR, "_realrun"), ignore_errors=True)
for x in os.listdir(store.REPORTS_DIR):
    if x.startswith("真模型自检-"):
        shutil.rmtree(os.path.join(store.REPORTS_DIR, x), ignore_errors=True)
_SCOPE.__exit__(None, None, None)     # 评估区整目录删掉，保持 _tmp_projects 干净
print("清理完成")
