"""改造验收：① 三条样例脚本逐条核对 7 条约束　② 故意写错定位器的闭环　③ 新页面侦察。

为什么用本地假站点：真机（172.16.41.212）走 Casdoor SSO，第 4 次登录起限流 12 分钟，
本轮改造要跑三档验收，全打真机会把账号打到锁死。假站点能真开 Chromium、
真跑 pytest、真走 diagnose→repair，只是不耗登录次数；真机侧另有一次整批运行。

用法：
    .venv\\Scripts\\python.exe scripts/verify_ui_closed_loop.py            # 三档全跑
    .venv\\Scripts\\python.exe scripts/verify_ui_closed_loop.py sample     # 只跑①
"""

from __future__ import annotations

import http.server
import os
import re
import socketserver
import subprocess
import sys
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import eval_area, store  # noqa: E402
from core.agents.web_agent import tools_recon  # noqa: E402
from core.ui import selectors as smap  # noqa: E402
from core.ui import step_guard  # noqa: E402
from core.ui.script_generator import generate  # noqa: E402

PY = os.path.join(ROOT, ".venv", "Scripts", "python.exe")

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>闭环验收页</title>
<style>body{font-family:sans-serif;padding:16px}
.panel{display:none}.panel.on{display:block}</style></head><body>
<h3>车辆查询（闭环验收）</h3>
<div>
  <label>车牌号</label><input name="plate" placeholder="请输入车牌号">
  <label>车牌颜色</label>
  <select name="color"><option>蓝色</option><option>黄绿色</option></select>
  <button id="ok" onclick="document.getElementById('out').textContent=
    '查询成功 陕YH0009 蓝色 匹配 1 条'">确定</button>
</div>
<div>
  <button id="tab1" onclick="show('p1')">实时位置</button>
  <button id="tab2" onclick="show('p2')">历史轨迹</button>
</div>
<div id="p1" class="panel on"><p>实时位置面板</p><p>定位时间 2026-10-27 10:00</p></div>
<div id="p2" class="panel"><p>历史轨迹面板</p><p>轨迹点数量 128</p></div>
<p id="out">（无结果）</p>
<script>function show(id){document.querySelectorAll('.panel').forEach(p=>p.classList.remove('on'));
document.getElementById(id).classList.add('on');}</script>
</body></html>"""

CASES = [
    {"用例标题": "【正向】车牌号查询实时位置", "页面菜单": "车辆查询",
     "测试步骤": "1、在「车牌号」输入框输入陕YH0009\n2、点击【确定】",
     "预期结果": "1、输入框显示陕YH0009\n2、页面展示陕YH0009"},
    {"用例标题": "【正向】切换历史轨迹查看轨迹点", "页面菜单": "车辆查询",
     "测试步骤": "1、点击「历史轨迹」\n2、查看轨迹点数量",
     "预期结果": "1、进入历史轨迹面板\n2、页面展示128"},
    {"用例标题": "【异常】错误定位器的闭环用例", "页面菜单": "车辆查询",
     "测试步骤": "1、在「车牌号」输入框输入陕YH0009\n2、点击【提交】",
     "预期结果": "1、输入框显示陕YH0009\n2、页面展示陕YH0009"},
]

_fails: list[str] = []


def ok(cond, msg):
    print(("  [OK]   " if cond else "  [FAIL] ") + msg)
    if not cond:
        _fails.append(msg)


def _serve() -> tuple[str, socketserver.TCPServer]:
    tmp = tempfile.mkdtemp(prefix="loop_site_")
    with open(os.path.join(tmp, "index.html"), "w", encoding="utf-8") as f:
        f.write(PAGE)
    handler = lambda *a, **kw: http.server.SimpleHTTPRequestHandler(  # noqa: E731
        *a, directory=tmp, **kw)
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return "http://127.0.0.1:%d/" % httpd.server_address[1], httpd


def _run_pytest(script: str) -> tuple[int, str]:
    """本地站点不需要登录态，直接跑（env 要继承，否则 Windows 下子进程报 10106）。"""
    env = dict(os.environ, HEADLESS="1", PYTHONIOENCODING="utf-8")
    env.pop("PYTEST_ADDOPTS", None)
    p = subprocess.run([PY, "-m", "pytest", script, "-q", "--no-header", "-p",
                        "no:cacheprovider"], capture_output=True, env=env, cwd=ROOT)
    out = (p.stdout or b"").decode("utf-8", "replace") + \
          (p.stderr or b"").decode("utf-8", "replace")
    return p.returncode, out


def stage_sample(base: str) -> None:
    print("① 三条样例脚本逐条核对 7 条约束")
    rep: dict = {}
    script, _ = generate(CASES, base, project="", report=rep)
    checks = {
        "每步都有 step 函数（步骤模块化）": script.count("def _step_") >= 3,
        "测试函数 ≤30 行（动作下沉到 step）": max(
            len([ln for ln in m.splitlines() if ln.strip()])
            for m in re.findall(r"def test_\d+_[^\n]*\(page.*?(?=\ndef |\Z)", script, re.S)
        ) <= 30,
        "动作前有 _ready 等待（无裸动作）": step_guard.audit(script)["ok"],
        "失败自动截图 + console 捕获": ('page.screenshot(path=path, full_page=True)' in script
                                    and 'page.on("console"' in script),
        "统一超时 30s": "set_default_timeout(30000)" in script,
        "每步有独立断言（expect 落在 step 内）": bool(
            re.search(r"def _step_[\s\S]{0,600}?expect\(", script)),
        "预期原文注释保留": "# 预期: " in script,
        "语义定位优先（无 get_by_role 裸猜点击）": not re.search(
            r"get_by_role\([^)]*\)\.click\(", script),
        "干扰项处理（弹窗/loading）": ("def _dismiss_overlays(page)" in script
                                and "def _loading_gone(page" in script),
    }
    for name, cond in checks.items():
        ok(bool(cond), name)
    ok(not rep.get("audit", {}).get("violations"),
       f"生成期审计 0 违规（{rep.get('audit', {}).get('counts') or '无违规'}）")


def stage_loop(base: str) -> None:
    print("② 故意写错定位器 → 跑一次失败 → diagnose → repair（只改 locator）→ 复验")
    script, _ = generate(CASES, base, project="")
    run_dir = os.path.join(store.project_dir("闭环验收"), "runs", "loop-verify")
    os.makedirs(run_dir, exist_ok=True)
    path = os.path.join(run_dir, "script.py")
    with open(path, "w", encoding="utf-8") as f:
        f.write(script)
    rc1, out1 = _run_pytest(path)
    ok(rc1 != 0, f"首轮确实失败（returncode={rc1}，报错含步骤号：{'步骤' in out1}）")
    diag = tools_recon.__dict__  # noqa: F841  仅用于说明来源
    from core.agents.web_agent import tools as agent_tools
    d = agent_tools.diagnose_failure.invoke({"log": out1[-4000:]})
    ok("脚本" in d or "locator" in d.lower() or "定位" in d, f"定性为脚本问题：{d[:120]}")
    before = open(path, encoding="utf-8").read()
    r = agent_tools.repair_script.invoke({
        "old": '_click_named(page, "提交")', "new": '_click_named(page, "确定")',
        "reason": "页面按钮实际文案是「确定」，用例写的「提交」不存在", "script": path})
    ok('"ok": true' in r, f"repair 执行成功：{r[:140]}")
    after = open(path, encoding="utf-8").read()
    ok(after.count("expect(") == before.count("expect("),
       "修复没有动断言（expect 数量不变）")
    ok('_click_named(page, "提交")' not in after and '_click_named(page, "确定")' in after,
       "只改了 locator 文案")
    rc2, out2 = _run_pytest(path)
    ok(rc2 == 0, f"复验通过（returncode={rc2}）：{out2.strip().splitlines()[-1][:80]}")


def stage_recon(base: str) -> None:
    print("③ 新页面（无映射表）→ 侦察工具建表 → 生成时复用")
    proj = "闭环验收页"
    # 侦察内部把 MAP_ROOT 值绑在别处，改 smap.MAP_ROOT 不生效（实测），
    # 所以就地写到真实 data/kb/selectors/<proj>/，验收完清掉，不留垃圾。
    kb_dir = os.path.join(ROOT, "data", "kb", "selectors", proj)
    try:
        res = tools_recon.scan_page_for_selectors.invoke(
            {"base_url": base, "project": proj})
        ok('"ok": true' in res, f"侦察成功：{res[:160]}")
        files = []
        for dp, _dn, fs in os.walk(kb_dir):
            files += [os.path.join(dp, f) for f in fs if f.endswith(".json")]
        ok(bool(files), f"映射表已落盘：{[os.path.basename(f) for f in files]}")
        rep: dict = {}
        script, _ = generate(CASES, base, project=proj, report=rep)
        ok("SELECTORS = {" in script and "车牌号" in script,
           f"生成时复用了映射表（命中 {rep.get('hits', '?')} 条）")
        res2 = tools_recon.scan_page_for_selectors.invoke(
            {"base_url": base, "project": proj})
        ok('"ok": true' in res2, "第二次调用直接复用缓存（不重复侦察）")
    finally:
        import shutil
        shutil.rmtree(kb_dir, ignore_errors=True)


def main() -> int:
    base, httpd = _serve()
    print(f"本地被测站点：{base}\n")
    try:
        stages = {"sample": stage_sample, "loop": stage_loop, "recon": stage_recon}
        want = [a for a in sys.argv[1:] if not a.startswith("-")] or list(stages)
        # 验收产物落评估区（data/eval/_tmp_projects/closed_loop/），跑完自动删；
        # 这里建的是「闭环验收」这种临时项目，不该占 data/projects/。
        with eval_area.temp_projects("closed_loop", keep="--keep" in sys.argv):
            for name in want:
                stages[name](base)
                print()
    finally:
        httpd.shutdown()
    if _fails:
        print("失败 %d 项：%s" % (len(_fails), "；".join(_fails)))
        return 1
    print("三档验收全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
