"""验证「测试地址会跳到另一个域名的登录页」这种场景能被自动登录穿过。

真实站点 `http://172.16.41.212:8086/` 的跳转链（2026-10-26 实测）：

    8086/  →  8086/login?redirect=/vehicle-query  →  erpplus-auth.zgslwl.com/login/oauth/authorize
           →  8086/login/callback?code=…  →  8086/vehicle-query

本自测不看代码只看结果：用**真实生成器**产出多条用例，真开 Chromium 跑 pytest，断言
① 没有一条被 skip（每条都进了业务页）② 整轮只发生 **1 次** `/api/login`（CASdoor
第 4 次起会限流，所以登录必须只做一次）③ 耗时远小于「每例重登」。

用法：.venv/Scripts/python.exe scripts/selftest_login_flow.py
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.ui.script_generator import generate  # noqa: E402

N = 5
CASES = [
    {"用例标题": f"【正向】第{i}条：打开车辆查询页面",
     "测试步骤": "1、打开车辆查询页面\n2、查看页面顶部显示的登录用户",
     "预期结果": "1、页面正常加载\n2、页面顶部显示当前登录账号"}
    for i in range(1, N + 1)
]
# 第 N+1 条专门压定位器：走脚本里的 _fill()（placeholder → id/name → label），
# 旧的 get_by_label("车牌号") 在真实页面上是 30 秒超时（2026-10-27 实测 78/103）。
CASES.append({"用例标题": "【正向】输入车牌号",
              "测试步骤": "1、打开车辆查询页面\n2、在「车牌号」输入框输入陕YH0009",
              "预期结果": "1、车牌号填入成功"})

# 统计真实发出的 /api/login 次数：CASdoor 同账号第 4 次起返回「登录尝试次数过多」，
# 所以「登录只发生一次」是这个方案能否跑满 100 多条用例的硬指标。
PROBE = '''

_LOGIN_CALLS = []


@pytest.fixture(scope="session", autouse=True)
def _count_login(page):
    page.on("request",
            lambda r: _LOGIN_CALLS.append(r.url) if "/api/login" in r.url else None)
    yield


def test_zz_整轮只登录一次(page: Page):
    print(f"\\n[selftest] /api/login 次数 = {len(_LOGIN_CALLS)}")
    assert not _pwd_visible(page), f"仍在登录页：{page.url}"
    assert page.get_by_text("车辆查询").count() > 0 or "vehicle-query" in page.url, \\
        f"没进到业务页：{page.url}"
    assert len(_LOGIN_CALLS) <= 1, f"登录了 {len(_LOGIN_CALLS)} 次，账号会被限流"


def test_zz2_定位器命中真实页面(page: Page):
    """_field() 必须能在真实页面上定位到「车牌号」——这是本轮修复的核心。

    命中不了会抛带「试过哪些」的 AssertionError，不会像 get_by_label 那样
    白等 30 秒才报一句 Timeout。
    """
    box = _field(page, "车牌号")
    assert box.count() > 0
    html = box.evaluate("el => el.outerHTML")[:160]
    print(f"\\n[selftest] 车牌号命中 -> {html}")
'''


def main() -> int:
    env = json.load(open(os.path.join(ROOT, "data/ui_env.json"), encoding="utf-8"))
    url, user, pwd = env["url"], env["user"], env["pass"]
    print(f"被测地址：{url}")
    print(f"测试账号：{user}（{N} 条用例）\n")

    script, _ = generate(CASES, url, project="", headed=False)
    script += PROBE

    tmp = tempfile.mkdtemp(prefix="loginflow_")
    path = os.path.join(tmp, "test_login_flow.py")
    with open(path, "w", encoding="utf-8") as f:
        f.write(script)

    run_env = {k: ("" if v is None else str(v)) for k, v in os.environ.items()}
    run_env.update({"BASE_URL": url, "TEST_USER": user, "TEST_PASS": pwd,
                    "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
    t0 = time.time()
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", path, "-q", "-rs", "-s", "--no-header",
         "-p", "no:cacheprovider", "--tb=line"],
        capture_output=True, env=run_env, cwd=ROOT, timeout=900)
    dur = time.time() - t0
    out = (proc.stdout or b"").decode("utf-8", "replace") + \
          (proc.stderr or b"").decode("utf-8", "replace")

    m = re.search(r"/api/login 次数 = (\d+)", out)
    calls = int(m.group(1)) if m else -1
    checks = [
        ("pytest 正常结束（rc=0）", proc.returncode == 0),
        # 生成用例 N+1 条（含输入车牌号）+ 2 条探针
        (f"{len(CASES) + 2} 条用例全部 passed", f"{len(CASES) + 2} passed" in out),
        ("没有任何 skip（说明每条都进了业务页）", "skipped" not in out),
        ("整轮只登录 1 次（不会被 CASdoor 限流）", calls == 1),
        ("没出现「登录尝试次数过多」", "登录尝试次数过多" not in out),
        ("耗时 < 60s（不是每例重登）", dur < 60),
    ]

    for name, ok in checks:
        print(f"[{'OK' if ok else 'FAIL'}] {name}")

    # 探针打在 pytest 内部，只有失败时才会整体回显；这里把关键几行捞出来，
    # 让「车牌号命中成什么样」在成功时也看得见（定位器是本轮修复的核心）。
    for ln in out.splitlines():
        if "[selftest]" in ln:
            print("  " + ln.strip()[:180])
    print(f"\n实际耗时 {dur:.1f}s，/api/login 次数 = {calls}")
    if any(not ok for _, ok in checks):
        print("\n--- pytest 输出（末 40 行）---")
        for ln in [x for x in out.strip().splitlines() if x.strip()][-40:]:
            print("  ", ln[:150])
        shutil.rmtree(tmp, ignore_errors=True)
        return 1
    shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
