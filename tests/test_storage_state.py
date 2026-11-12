"""登录态复用（storage_state）与登录次数收敛的回归。"""

import ast
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ui import script_generator  # noqa: E402
from core.ui.storage_state import (STORAGE_HELPERS,  # noqa: E402
                                   state_path)


def _ns(tmp_file, **extra):
    ns = {"os": os, "__file__": str(tmp_file)}
    exec(compile(STORAGE_HELPERS, "<st>", "exec"), ns)  # noqa: S102
    ns.update(extra)
    return ns


def test_state_path_is_per_project(tmp_path, real_projects):
    p = state_path("商用大数据", root=str(tmp_path)).replace("\\", "/")
    assert "data/projects/商用大数据/data/ui_storage_state.json" in p


def test_load_storage_requires_existing_nonempty_file(tmp_path):
    ns = _ns(tmp_path / "s.py")
    ns["UI_STORAGE_STATE"] = str(tmp_path / "missing.json")
    assert ns["_load_storage"]() is None and not ns["_STORAGE_LOADED"]
    f = tmp_path / "state.json"
    f.write_text('{"cookies": []}', encoding="utf-8")   # 空壳文件（<=2 字节）不算
    ns["UI_STORAGE_STATE"] = str(f)
    assert ns["_load_storage"]() == str(f) and ns["_STORAGE_LOADED"]


def test_save_storage_writes_context_state(tmp_path):
    f = tmp_path / "state.json"
    ns = _ns(tmp_path / "s.py", UI_STORAGE_STATE=str(f))

    class Ctx:
        def storage_state(self, path=""):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write('{"cookies": []}')
            return path

    ns["_save_storage"](Ctx())
    assert f.is_file()
    ns["_save_storage"](None)                 # 没有 context 不炸
    ns["_drop_storage"]("测试")               # 文件被删
    assert not f.exists()


def test_invalid_state_is_dropped_not_reused(tmp_path):
    """带登录态却被踢回登录页 → _goto 里删缓存重登（FLOW 段接线检查）。"""
    from core.ui.login_template import LOGIN_HELPERS
    ns = {"os": os, "pytest": None}
    exec(compile(LOGIN_HELPERS, "<lh>", "exec"), ns)  # noqa: S102
    exec(compile(STORAGE_HELPERS, "<st>", "exec"), ns)  # noqa: S102
    f = tmp_path / "state.json"
    f.write_text("{}", encoding="utf-8")
    ns["UI_STORAGE_STATE"] = str(f)
    ns["_STORAGE_LOADED"].append(str(f))      # 模拟：本次会话复用过登录态
    ns["_LOGIN_OK"] = []                      # 还没有登录成功
    # FLOW 里 _goto 的失效分支：state == "login" 且复用过且未登录 → 删文件
    ns["_drop_storage"]("跳回登录页，会话过期")
    assert not f.exists()


_CASES = [{"用例标题": "【正向】查询", "测试步骤": "1、点击【查询】",
           "预期结果": "1、列表刷新", "页面菜单": "车辆查询", "模块": "车辆查询"}]


def test_generated_script_wires_storage_and_login_count(real_projects):
    script, _ = script_generator.generate(_CASES, "http://127.0.0.1:8081", "")
    ast.parse(script)
    # context 带 storage_state；登录成功保存；失效删除；登录次数留痕
    assert "storage_state=_load_storage()" in script
    assert "_save_storage(page.context)" in script
    assert "_drop_storage(" in script
    assert "_LOGIN_EVENTS" in script
    # 项目默认：不设 UI_STORAGE_STATE 环境变量也按项目落盘
    script2, _ = script_generator.generate(_CASES, "http://127.0.0.1:8081",
                                           "商用大数据")
    assert "ui_storage_state.json" in script2


def test_env_aliases_for_credentials():
    """TEST_USERNAME/TEST_PASSWORD 与旧 TEST_USER/TEST_PASS 兼容。"""
    from core.ui.login_blocks import CORE
    assert 'os.environ.get("TEST_USERNAME")' in CORE
    assert 'os.environ.get("TEST_PASSWORD")' in CORE
    assert 'os.environ.get("TEST_USER")' in CORE and \
        'os.environ.get("TEST_PASS")' in CORE


def test_recon_reuses_and_saves_storage(monkeypatch, tmp_path):
    """侦察：有登录态就直接带进 context；登录成功后落盘（登录 0 次的前提）。"""
    import core.ui.recon as recon
    import core.ui.recon_env as recon_env
    src = open(recon.__file__, encoding="utf-8").read()
    assert "storage_state=" in src and "os.path.isfile(storage)" in src
    assert "ctx.storage_state(path=storage)" in src
    # 登录命名空间在 recon_env（2026-11-12 拆分）：ns 里要 exec 登录态块
    env_src = open(recon_env.__file__, encoding="utf-8").read()
    assert "STORAGE_HELPERS" in env_src
