    #!/usr/bin/env python3
"""启动测试可视化平台（Windows / macOS / Linux 通用）。

用法：
    python start.py [端口]        # 端口省略则默认 8932

启动器负责三件事：
  1. 优先用项目自带的 .venv（install.bat 创建），没有就退回当前 python；
  2. 把 .env 里的 API Key 读进环境变量——平台代码本身不读 .env，
     少了这一步「生成用例」等 AI 功能会直接失败；
  3. 固定 PYTEST_PY 指向同一个解释器，保证页面上的「执行」按钮能跑起来。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_PORT = "8932"


def venv_python() -> Path | None:
    """项目自带虚拟环境的解释器路径。"""
    for rel in (".venv/Scripts/python.exe", ".venv/bin/python"):
        p = ROOT / rel
        if p.exists():
            return p
    return None


def load_dotenv() -> None:
    """.env → os.environ（不覆盖外部已设置的值）。"""
    env_file = ROOT / ".env"
    if not env_file.exists():
        print("[warn] 未找到 .env，AI 相关功能不可用。"
              "请复制 .env.example 为 .env 并填入 API Key。")
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def auto_clean(py: Path) -> None:
    """启动时清一次再生垃圾（缓存/旧日志/调试产物，7 天一次）。失败不影响启动。"""
    try:
        subprocess.run([str(py), str(ROOT / "scripts" / "clean_junk.py"),
                        "--apply", "--if-stale", "7"],
                       cwd=str(ROOT), timeout=120, check=False)
    except Exception:                                  # noqa: BLE001
        pass


def main() -> int:
    port = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_PORT
    py = venv_python() or Path(sys.executable)
    load_dotenv()
    auto_clean(py)
    os.environ["PYTEST_PY"] = str(py)
    # 本机配了 HTTP 代理时，打向 127.0.0.1 的接口用例也会被送进代理并返回
    # 502（实测踩过）。接口用例几乎都指向本地服务，这里统一放行本地地址。
    no_proxy = os.environ.get("NO_PROXY", "").strip(",")
    os.environ["NO_PROXY"] = f"{no_proxy},localhost,127.0.0.1".strip(",")
    os.environ["no_proxy"] = os.environ["NO_PROXY"]
    print(f"python : {py}")
    print(f"url    : http://127.0.0.1:{port}/")
    print("stop   : Ctrl+C / 关闭窗口")
    print("-" * 46)
    return subprocess.run([str(py), str(ROOT / "web" / "server2.py"), port],
                          cwd=str(ROOT)).returncode


if __name__ == "__main__":
    sys.exit(main())
