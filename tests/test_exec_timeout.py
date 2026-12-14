"""执行超时与「默认无头」的护栏测试。

背景：84 条用例在 headed 模式下 30 分钟被硬超时杀掉（returncode=-1），
只跑完 11 条。处置是两件事——超时放宽到 60 分钟、无头模式作默认。

这里钉住三件事，防止以后被随手改回去：
1. `_run_pytest` 的硬超时只有 EXEC_TIMEOUT 一个真源，且为 3600；
2. 排队上限不低于单轮硬超时（否则前一个任务跑 40 分钟，排队这个先报超时）；
3. 勾选页的「执行时显示浏览器窗口」默认不勾。
"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from web import case_jobs                      # noqa: E402
from web import app2                           # noqa: E402


def test_hard_timeout_is_60_minutes():
    assert app2.EXEC_TIMEOUT == 3600
    # 超时提示文案由常量推导，不能另行写死「30 分钟」
    assert app2.EXEC_TIMEOUT_TXT == "60 分钟"


def test_queue_wait_covers_full_run():
    # 排队上限必须 >= 单轮硬超时，否则长任务排队方会先被判超时
    assert case_jobs._AGENT_WAIT >= app2.EXEC_TIMEOUT


def test_headed_checkbox_unchecked_by_default():
    """勾选页由一段长 f-string 渲染，没有可单测的接缝，只能看模板字面量。

    断言的是「headed 复选框后面紧跟的标签文本」，不依赖具体换行方式。
    """
    import glob
    src = "".join(open(p, encoding="utf-8").read()
                  for p in sorted(glob.glob(os.path.join(ROOT, "web", "app2*.py"))))
    i = src.index('name="headed"')
    seg = src[i:i + 160]
    assert "checked" not in seg, f"headed 复选框仍默认勾选：{seg!r}"
    assert "执行时显示浏览器窗口" in seg
