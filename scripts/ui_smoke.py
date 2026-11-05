#!/usr/bin/env python3
"""UI 冒烟入口：登录态有效 / 目标页可打开 / 关键按钮可点（Day-1 连通性检查）。

跑法：
  .venv/Scripts/python.exe scripts/ui_smoke.py --project 商用大数据 \
      [--url http://test-env.example.com/]

地址/账号/登录态一律环境变量（不硬编码）：
  TEST_BASE_URL / TEST_USERNAME / TEST_PASSWORD / UI_STORAGE_STATE
命令行没给的参数按项目 data/ui_env.json 与默认落盘路径兜底。
**冒烟结果不作发版唯一门禁**——标准回归走 verify_batch_fix.py 全流水线。
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.ui import smoke as _smoke  # noqa: E402


def _creds() -> tuple[str, str]:
    env_user = os.environ.get("TEST_USERNAME") or os.environ.get("TEST_USER") or ""
    env_pass = os.environ.get("TEST_PASSWORD") or os.environ.get("TEST_PASS") or ""
    if env_user and env_pass:
        return env_user, env_pass
    env_file = os.path.join(ROOT, "data", "ui_env.json")
    if os.path.isfile(env_file):
        d = json.load(open(env_file, encoding="utf-8"))
        return str(d.get("user") or ""), str(d.get("pass") or "")
    return "", ""


def main() -> int:
    ap = argparse.ArgumentParser(description="UI 冒烟（连通性检查）")
    ap.add_argument("--project", default="商用大数据")
    ap.add_argument("--url", default=os.environ.get("TEST_BASE_URL", ""))
    args = ap.parse_args()

    base = args.url or "http://test-env.example.com/"
    user, pwd = _creds()
    from core.ui.storage_state import state_path
    storage = os.environ.get("UI_STORAGE_STATE") or state_path(args.project, ROOT)
    buttons = _smoke.key_buttons(args.project, ROOT)

    script = _smoke.smoke_script(base, args.project, buttons=buttons)
    ast.parse(script)                       # 生成后再编一次，坏脚本绝不进 pytest
    out_dir = os.path.join(ROOT, "data", "exports", "_smoke")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "ui_smoke.py")
    with open(path, "w", encoding="utf-8") as f:
        f.write(script)

    env = dict(os.environ)
    # WorkBuddy 宿主的 PYTHONPATH 指向其 CLI shim（sitecustomize 会在子进程里
    # 劫持临时目录清理并报错）：冒烟子进程用 .venv 解释器，不需要它，摘掉。
    env.pop("PYTHONPATH", None)
    env.update({"TEST_BASE_URL": base, "TEST_USERNAME": user,
                "TEST_PASSWORD": pwd, "UI_STORAGE_STATE": storage,
                "PYTHONIOENCODING": "utf-8"})
    print("[smoke] %s" % _smoke.SMOKE_NOTE)
    print("[smoke] 关键按钮：%s" % (buttons or "（注册表为空，第③条会 skip）"))
    rc = subprocess.run([sys.executable, "-m", "pytest", path, "-v", "--no-header",
                         "-p", "no:cacheprovider"], cwd=ROOT, env=env).returncode
    print("[smoke] 退出码 %s（0 = 连通正常）" % rc)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
