"""侦察支撑层：环境档案读取 + 登录辅助命名空间（从 recon.py 拆出，控体量）。

通用性红线：env_profile 只按约定路径读配置，绝不写死任何项目名 / 地址 / 账号。
任何项目只要把 data/projects/<项目>/config/env_profile.json 配好，侦察即可零代码
改动地跑起来（与 ego 同原则：换环境改配置，不改代码）。
"""
from __future__ import annotations

import json
import os
import time

from core.ui.login_template import LOGIN_HELPERS


class _Skip(Exception):
    """登录辅助里 pytest.skip 的替身：侦察阶段直接把原因抛上来。"""


class _PytestStub:
    """只提供 `pytest.skip`——LOGIN_HELPERS 里唯一的 pytest 依赖。"""

    @staticmethod
    def skip(msg=""):
        raise _Skip(str(msg))


def _login_ns(base_url: str, user: str, pwd: str, login_cfg: dict | None = None) -> dict:
    """把生成脚本里那份登录辅助 exec 进独立命名空间，返回可直接调 `_goto` 的字典。

    注意执行顺序：CORE 段的头两行就是
    `TEST_USER = os.environ.get("TEST_USER", "").strip()`，
    exec 会把我预置的值**覆盖**掉——所以凭据必须在 exec **之后**写进去
    （2026-10-27 踩过：预置的话登录辅助读到空账号，直接判「未提供账号」）。
    login_cfg 来自 env_profile.login 的选择器字段（username_selector /
    password_selector / submit_selector），供 _fill_login 走配置驱动显式登录。
    """
    ns = {"__name__": "recon_login", "os": os, "time": time,
          "BASE_URL": base_url, "pytest": _PytestStub}
    exec(compile(LOGIN_HELPERS, "<login_helpers>", "exec"), ns)  # noqa: S102
    # 登录态复用：FLOW 里的 _save_storage/_drop_storage/_STORAGE_LOADED 都在这块。
    from core.ui.storage_state import STORAGE_HELPERS as _ST
    exec(compile(_ST, "<storage_helpers>", "exec"), ns)  # noqa: S102
    ns["BASE_URL"] = base_url
    ns["TEST_USER"] = user
    ns["TEST_PASS"] = pwd
    ns["LOGIN_CFG"] = login_cfg or {}
    return ns


def _env_profile(project: str) -> dict:
    """读项目的 env_profile.json（配置，非代码）：被测地址 / 账号 / 登录入口。

    文件缺失或损坏返回 {}，由调用方降级处理（走 CLI 参数 / 语义登录兜底）。
    """
    try:
        from core.ui import selector_map
        safe = selector_map.safe_project(project)
        p = os.path.join(os.getcwd(), "data", "projects", safe,
                         "config", "env_profile.json")
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as f:
                return json.load(f)
    except Exception:                       # noqa: BLE001  配置缺失不拦侦察
        pass
    return {}


def load_login_cfg(project: str) -> dict:
    """生成脚本要注入的 LOGIN_CFG：登录入口 + 选择器（剔掉 note/密码等非渲染字段）。

    为什么必须带 url：有的站点根地址会被重定向到 SSO/IDAAS 门户，门户与业务站是
    两套账号体系——拿业务账号去填门户，只会得到「用户名或密码错误」并触发限流
    （2026-11-13 冷链真机：18/20 条都卡在门户回环页）。配了 url 就直接走应用
    自己的登录页；没配则行为与改造前一致（跟随跳转、按语义登录）。
    """
    try:
        login = _env_profile(project).get("login") or {}
    except Exception:                       # noqa: BLE001
        return {}
    drop = {"note", "password"}
    return {k: v for k, v in login.items()
            if k not in drop and str(v or "").strip()}
