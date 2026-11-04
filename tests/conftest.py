"""单测公共夹具：把「真实项目区/报告区」在测试期间隔离掉。

为什么需要（2026-10-31 实测）：`case_jobs` 的生成任务跑在后台线程里，测试结束
后线程可能还在收尾，于是它带着上一个用例的项目名（如 `验证项目`）往
`data/projects/` 写一份 xlsx —— 每跑一次全量单测，真实项目区就多几个壳，
而且极难定位（写入发生在别的用例的 teardown 阶段）。

所以这里做平台级兜底：**整个测试会话期间**把 `store.PROJECTS_DIR` /
`store.REPORTS_DIR` 指到临时目录，任何用例（含后台线程）都不可能写进
`data/projects/`。需要读真实数据的用例自己 `monkeypatch.setattr(store, ...)`
指回去即可（临时值会被自动还原成本夹具的临时目录）。

刻意不做的事：不动 `data/uploads`、`data/kb` —— 那些是只读素材，测试要读真文件。
"""

import os
import tempfile

import pytest

from core import store


@pytest.fixture(scope="session", autouse=True)
def isolate_real_projects():
    """会话级隔离：真实项目区只读，写操作全部落临时目录。"""
    tmp = tempfile.mkdtemp(prefix="pytest_projects_")
    old = (store.PROJECTS_DIR, store.REPORTS_DIR)
    store.PROJECTS_DIR = os.path.join(tmp, "projects")
    store.REPORTS_DIR = os.path.join(tmp, "reports")
    os.makedirs(store.PROJECTS_DIR, exist_ok=True)
    os.makedirs(store.REPORTS_DIR, exist_ok=True)
    try:
        yield tmp
    finally:
        store.PROJECTS_DIR, store.REPORTS_DIR = old


@pytest.fixture
def real_projects():
    """要读**真实项目素材**（如商用大数据 data/ 下的模板）的用例显式声明它。

    默认隔离是为了防后台线程把壳写进真实项目区；只读场景用它把路径指回来，
    用例结束自动还原成隔离目录，不会影响别的用例。真实数据不随仓库分发：
    本机没有 data/projects 时属于部署差异不是代码错，声明本 fixture 即整组 skip。
    """
    real = (os.path.join(store.ROOT, "data", "projects"),
            os.path.join(store.ROOT, "data", "reports"))
    if not os.path.isdir(real[0]) or not os.listdir(real[0]):
        pytest.skip("本机无真实项目数据（data/projects 不随仓库分发）")
    old = (store.PROJECTS_DIR, store.REPORTS_DIR)
    store.PROJECTS_DIR, store.REPORTS_DIR = real
    try:
        yield store.PROJECTS_DIR
    finally:
        store.PROJECTS_DIR, store.REPORTS_DIR = old


@pytest.fixture(autouse=True)
def reset_model_breaker():
    """熔断状态是进程级内存，用例之间会互相串联（A 用例撞了超时，B 用例就跳过该模型）。

    默认每条用例前清空。要测熔断行为的用例自己调 note_fail/is_open 即可。
    """
    from core import model_breaker

    model_breaker.reset()
    try:
        yield
    finally:
        model_breaker.reset()
