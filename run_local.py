# -*- coding: utf-8 -*-
"""本地起平台：先按 .env 注入环境变量，再拉 server2（平台自身不读 .env）。

用法：.venv/Scripts/python.exe run_local.py [端口]
"""
import os
import runpy
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))


def load_env() -> int:
    p = os.path.join(ROOT, ".env")
    if not os.path.isfile(p):
        return 0
    n = 0
    for raw in open(p, encoding="utf-8", errors="replace"):
        line = raw.strip().lstrip("\ufeff").replace("\r", "")
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and k not in os.environ:      # 已显式设置的不覆盖
            os.environ[k] = v
            n += 1
    return n


if __name__ == "__main__":
    n = load_env()
    print(f"[run_local] 已注入 {n} 个环境变量")
    port = sys.argv[1] if len(sys.argv) > 1 else "8932"
    sys.argv = ["web/server2.py", port]
    os.chdir(ROOT)
    sys.path.insert(0, ROOT)
    runpy.run_path(os.path.join(ROOT, "web", "server2.py"), run_name="__main__")
