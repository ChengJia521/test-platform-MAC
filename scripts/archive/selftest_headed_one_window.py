"""headed 模式自测：整套用例只开一个浏览器窗口（不再每例开关）。

做法：用真实生成器产出一份 headed 脚本（3 条最轻的用例，指向本机 8932 平台页，
不依赖业务环境），再往脚本末尾追加一条断言「全部用例共用同一个 page 实例」，
最后真跑一次 pytest（会真的开一个 Chromium 窗口，约 5 秒）。

page 实例只有一个 ⇒ context 只建了一次 ⇒ 桌面只开一个窗口。
如果夹具退回插件默认（function 作用域），这条断言会数到 N 个实例。

跑法：.venv\\Scripts\\python.exe scripts\\selftest_headed_one_window.py
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.ui.script_generator import generate  # noqa: E402

BASE = "http://127.0.0.1:8932/ui"

# 只做导航、不点具体元素的用例：自测不依赖任何业务环境
CASES = [
    {"用例标题": f"【正向】打开平台页面-{i}", "测试步骤": "1、打开页面",
     "预期结果": "页面加载成功"} for i in range(1, 4)
]

IDENTITY_TEST = '''

_SEEN_PAGES = set()


@pytest.fixture(autouse=True)
def _record_page(page):
    _SEEN_PAGES.add(id(page))


def test_zz_只应存在一个_page_实例(page):
    assert len(_SEEN_PAGES) == 1, f"共用到 {len(_SEEN_PAGES)} 个 page 实例"
'''


def main() -> int:
    script, skipped = generate(CASES, BASE, project="", headed=True)
    assert 'scope="session"' in script, "headed 脚本里没有 session 作用域夹具"
    assert "def context(" in script and "def page(" in script, "夹具未注入"

    tmp = tempfile.mkdtemp(prefix="headed-selftest-")
    path = os.path.join(tmp, "test_ui_generated.py")
    with open(path, "w", encoding="utf-8") as f:
        f.write(script + IDENTITY_TEST)

    env = dict(os.environ, PYTHONIOENCODING="utf-8", TEST_USER="", TEST_PASS="",
               BASE_URL=BASE, NO_PROXY="127.0.0.1,localhost")
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", path, "-v", "--no-header", "--noconftest",
         "--browser=chromium", "-p", "no:cacheprovider"],
        capture_output=True, env=env, cwd=ROOT)
    out = (proc.stdout or b"").decode("utf-8", "replace") + \
          (proc.stderr or b"").decode("utf-8", "replace")

    checks = [
        ("pytest 正常结束（rc=0）", proc.returncode == 0),
        ("没有夹具作用域冲突", "ScopeMismatch" not in out),
        ("4 条用例全部通过", len(re.findall(r"PASSED", out)) == 4),
        ("全局只用一个 page 实例",
         re.search(r"test_zz_只应存在一个_page_实例.*PASSED", out) is not None),
    ]
    for name, ok in checks:
        print(("  [OK]   " if ok else "  [FAIL] ") + name)
    if not all(ok for _, ok in checks):
        print("\n---- pytest 输出（末 25 行）----")
        for ln in out.strip().splitlines()[-25:]:
            print("  " + ln[:150])
        return 1
    print("\nheaded 单窗口自测通过：3 条用例 + 1 条身份校验，只开了 1 个窗口。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
