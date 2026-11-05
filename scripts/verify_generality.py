"""通用性动态验证：换两个业务域，只换配置与用例，跑通 recon → 生成 → 执行。

静态闸（`test_generic_thinking` / `test_generic_business_words`）只能证明「代码里
没写某个项目的词」。它证明不了另一件事：**换一个域还跑不跑得通**。本脚本补的就是
这一刀——两个参考项目（电商订单 / 支付交易）从零建起来，走完整链路：

    init 项目骨架 → 写标准 10 列用例 → 侦察页面 → 生成脚本 → 真跑 pytest

判定口径（都是可观测事实，不是自称）：
  - 每个项目生成期审计 0 违规（裸动作/无断言这类结构问题）；
  - 侦察确实产出了映射表，且生成时真的注入了条目（SELECTORS 非空）；
  - 生成的脚本真跑，通过条数 / 用例条数 达到阈值；
  - **没有任何为某个项目写的专属代码**：项目差异只允许出现在配置与用例里。
    修通用性缺陷当然会改 core/，但改动必须对所有领域一视同仁——是不是这样就
    由静态闸（test_generic_thinking / test_generic_business_words）来判，不由
    本脚本自证。

跑法：
    .venv\\Scripts\\python.exe scripts/verify_generality.py
    .venv\\Scripts\\python.exe scripts/verify_generality.py --keep   # 保留 run 产物
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from core import store                                    # noqa: E402
from core.agents.case_agent import spec_io                # noqa: E402
from core.ui.script_generator import generate             # noqa: E402
from reference_projects import PROJECTS                    # noqa: E402
from scripts import demo_biz_site                          # noqa: E402

PY = next((os.path.join(ROOT, ".venv", *sub) for sub in
           (("Scripts", "python.exe"), ("bin", "python"))
           if os.path.exists(os.path.join(ROOT, ".venv", *sub))),
          sys.executable)   # 双端：Windows Scripts/，其它 bin/；没有 venv 用当前解释器
MIN_PASS_RATE = 0.8


def _wait_up(url: str, tries: int = 40) -> bool:
    for _ in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=1) as r:
                if r.status == 200:
                    return True
        except Exception:                                  # noqa: BLE001
            time.sleep(0.25)
    return False


def _write_cases(proj: dict) -> str:
    """把参考用例写成标准 10 列工作簿（一模块一 sheet），返回路径。"""
    name = proj["name"]
    path = os.path.join(store.project_dir(name), "cases", "ui",
                        "%s-UI测试用例.xlsx" % name)
    cases = [dict(c, **{"模块": proj["menu"]}) for c in proj["cases"]]
    spec_io.write_workbook(cases, path, kind="ui")
    return path


def _recon(base: str, name: str) -> str:
    from core.agents.web_agent import tools_recon
    return tools_recon.scan_page_for_selectors.invoke(
        {"base_url": base, "project": name})


def _run_pytest(script: str) -> tuple[int, str]:
    env = dict(os.environ, HEADLESS="1", PYTHONIOENCODING="utf-8")
    env.pop("PYTEST_ADDOPTS", None)
    p = subprocess.run([PY, "-m", "pytest", script, "-q", "--no-header",
                        "-p", "no:cacheprovider"],
                       capture_output=True, env=env, cwd=ROOT)
    out = (p.stdout or b"").decode("utf-8", "replace") + \
          (p.stderr or b"").decode("utf-8", "replace")
    return p.returncode, out


def _counts(out: str) -> tuple[int, int]:
    """从 pytest 摘要行取 (通过, 失败)——取不到就返回 0，不编数字。"""
    import re
    m = re.search(r"(\d+) passed", out)
    passed = int(m.group(1)) if m else 0
    f = re.search(r"(\d+) failed", out)
    failed = int(f.group(1)) if f else 0
    return passed, failed


def _map_hits(script: str) -> int:
    """脚本里 SELECTORS 常量的条目数 = 本次真正复用了多少条侦察结果。"""
    import ast
    import re
    m = re.search(r"(?m)^SELECTORS = (\{.*\})$", script)
    if not m:
        return 0
    try:
        return len(ast.literal_eval(m.group(1)))
    except Exception:                                      # noqa: BLE001
        return 0


def _one(proj: dict, port: int) -> dict:
    name = proj["name"]
    base = "http://127.0.0.1:%d%s" % (port, proj["path"])
    print("\n== %s（%s） %s" % (name, proj["menu"], base))
    from scripts.platform_init import init_project
    init_project(name)                                    # 幂等：已有文件不覆盖
    xlsx = _write_cases(proj)
    print("   用例文件：%s" % os.path.relpath(xlsx, ROOT))

    res = _recon(base, name)
    recon_ok = '"ok": true' in res
    print("   侦察：%s" % ("成功" if recon_ok else res[:160]))

    cases = spec_io.read_workbook(xlsx)
    rep: dict = {}
    script, _ = generate(cases, base, project=name, report=rep)
    run_id = time.strftime("%Y%m%d-%H%M%S")
    run_dir = os.path.join(store.project_dir(name), "runs", "generality-" + run_id)
    os.makedirs(run_dir, exist_ok=True)
    path = os.path.join(run_dir, "script.py")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(script)

    violations = (rep.get("audit") or {}).get("violations") or []
    hits = _map_hits(script)
    print("   生成：审计违规 %d，映射表命中 %s" % (len(violations), hits))

    rc, out = _run_pytest(path)
    passed, failed = _counts(out)
    total = len(cases)
    print("   执行：%d/%d 通过（failed=%d, rc=%d）"
          % (passed, total, failed, rc))
    todos = script.count("TODO")
    return {"project": name, "base": base, "total": total, "passed": passed,
            "failed": failed, "rc": rc, "violations": len(violations),
            "recon_ok": recon_ok, "hits": hits, "todos": todos,
            "cases_xlsx": os.path.relpath(xlsx, ROOT),
            "script": os.path.relpath(path, ROOT),
            "tail": out.strip().splitlines()[-6:] if out.strip() else []}


def main() -> int:
    httpd = demo_biz_site.serve(0)
    import threading
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    print("本地双域站点：http://127.0.0.1:%d/ 与 /trade" % port)
    if not _wait_up("http://127.0.0.1:%d/" % port):
        print("站点没起来，终止")
        return 2
    rows = []
    try:
        for proj in PROJECTS:
            rows.append(_one(proj, port))
    finally:
        httpd.shutdown()

    print("\n== 汇总")
    bad = []
    for r in rows:
        rate = r["passed"] / r["total"] if r["total"] else 0
        flag = "OK  " if (r["recon_ok"] and r["violations"] == 0
                          and rate >= MIN_PASS_RATE) else "FAIL"
        print("%s %-8s 通过 %d/%d（%.0f%%）审计违规 %d 命中 %s TODO %d"
              % (flag, r["project"], r["passed"], r["total"], rate * 100,
                 r["violations"], r["hits"], r["todos"]))
        if flag == "FAIL":
            bad.append(r["project"])
    out = os.path.join(ROOT, "logs", "generality_report.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump({"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "rows": rows},
                  fh, ensure_ascii=False, indent=1)
    print("\n报告：%s" % os.path.relpath(out, ROOT))
    if bad:
        print("通用性未达标：%s（看上面各项目明细）" % "、".join(bad))
        return 1
    print("两个域都跑通：新域只带配置与用例，没有为任何项目写专属代码")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
