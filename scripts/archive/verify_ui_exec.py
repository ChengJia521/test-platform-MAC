"""端到端验证 /ui/exec 的异步链路：真实脚本 + 真实环境。

改造后 /ui/exec 不再同步等 pytest，而是 302 到进度页，由页面轮询
/ui/progress 拿「已完成 / 总数」。本脚本按页面同样的顺序走一遍，
确认「提交不阻塞 → 进度在涨 → 结束跳结果页」三步都成立。

用法（平台已在 8932 端口运行时）：
    .venv\\Scripts\\python.exe scripts\\verify_ui_exec.py [run_id]
不给 run_id 就执行上次真实失败的那次运行（runs/<run_id>/script.py）。
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = "http://127.0.0.1:8932"
PROJECT = "商用大数据"
DEFAULT_RUN = "20261026-172116"


def _ui_env() -> dict:
    with open(os.path.join(ROOT, "data", "ui_env.json"), encoding="utf-8") as f:
        return json.load(f)


def _opener():
    # 本机有代理，localhost 必须绕过，否则 502
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _get(op, url: str, timeout: int = 60) -> str:
    return op.open(url, timeout=timeout).read().decode("utf-8", "replace")


def main() -> int:
    run_id = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_RUN
    script = os.path.join(ROOT, "data", "projects", PROJECT, "runs",
                          run_id, "script.py")
    if not os.path.isfile(script):
        print("脚本不存在：", script)
        return 1
    env = _ui_env()
    body = urllib.parse.urlencode({
        "run": "",                       # 空 → 现开一个干净归档目录
        "project": PROJECT,
        "script": script,
        "url": env["url"], "user": env["user"], "pass": env["pass"],
        "browser": "chromium",
    }).encode()
    op = _opener()
    req = urllib.request.Request(BASE + "/ui/exec", data=body,
                                 headers={"Content-Type":
                                          "application/x-www-form-urlencoded"})
    t0 = time.time()
    # 客户端等待只需要「提交 + 跳转」这点时间，不再像同步版那样等 3700 秒。
    html = op.open(req, timeout=60).read().decode("utf-8", "replace")
    cost = time.time() - t0
    m = re.search(r"Run ([0-9]{8}-[0-9]{6}(?:-\d+)?)", html)
    rid = m.group(1) if m else ""
    print(f"提交耗时：{cost:.2f}s（改造前这里是十几分钟）")
    print("进度页标题：", "正在执行" in html)
    print("run_id：", rid or "(未解析到)")

    # 轮询到结束。间隔 2 秒与页面一致；总时长不超过服务端硬超时。
    last = ""
    deadline = time.time() + 3700
    while rid and time.time() < deadline:
        raw = _get(op, f"{BASE}/ui/progress?run={urllib.parse.quote(rid)}")
        p = json.loads(raw)
        line = (f"已完成 {p.get('done', 0)} / {p.get('total', 0)} 条 · "
                f"通过 {p.get('passed', 0)} · 失败 {p.get('failed', 0)} · "
                f"{p.get('elapsed', 0)}s")
        if line != last:
            print("  ", line)
            last = line
        if not p.get("running"):
            print("report_url：", p.get("report_url", ""))
            break
        time.sleep(2)

    if rid:
        page = _get(op, f"{BASE}/ui/result?run={urllib.parse.quote(rid)}")
        h1 = re.search(r"<h1>([^<]*)", page)
        print("结果页标题：", h1.group(1) if h1 else "(未匹配)")
        print("有报告链接：", "/report/view" in page)
        log = re.search(r'class="sample"[^>]*>(.*?)</div>', page, re.S)
        print("---- 执行输出（末 12 行）----")
        for ln in [l for l in (log.group(1) if log else "").splitlines() if l.strip()][-12:]:
            print("  ", ln[:150])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
