"""登录辅助块的行为回归（不联网、不开浏览器）。

钉住 2026-10-26 在真实 Casdoor 登录页上踩到的两个坑：

1. **选错账号框**：那页有 4 个 input，其中 `#normal_login_application`（预填
   HighwayVisualization）、`#normal_login_organization`（预填 ErpPlus）的 id 都含
   "login"，用 `input[id*="login"]` 会先命中它们，把用户名写进「应用」框；真正的
   账号框是 `#input`（placeholder=请输入用户名）。`_find_user_box` 必须按语义打分
   并排除 应用/组织。
2. **反复重登被限流**：服务端同账号第 4 次起返回「登录尝试次数过多，请 12 分钟后
   重试」。所以登录失败只能报一次、后续用例直接跳过（`_abort_page` 只记首条原因），
   绝不能让 100 多条用例各试一次。
"""

import os

import pytest

from core.ui.login_template import LOGIN_HELPERS


class Skip(Exception):
    pass


class FakePytest:
    @staticmethod
    def skip(msg):
        raise Skip(msg)


def _ns(**extra):
    """把登录辅助块 exec 进一个独立命名空间（等同生成脚本里的运行环境）。"""
    from core.ui.storage_state import STORAGE_HELPERS as _ST
    ns = {"os": os, "pytest": FakePytest, "BASE_URL": "http://test-env.example.com/"}
    exec(compile(LOGIN_HELPERS, "<login_helpers>", "exec"), ns)
    exec(compile(_ST, "<storage_helpers>", "exec"), ns)
    ns.update(extra)
    return ns


class El:
    def __init__(self, itype="text", val="", **attrs):
        self.type, self.value, self.attrs = itype, val, attrs

    def get_attribute(self, name):
        if name == "type":
            return self.type
        return self.attrs.get(name)

    def input_value(self):
        return self.value

    def fill(self, v):
        self.value = v


class Loc:
    def __init__(self, els):
        self.els = els

    def count(self):
        return len(self.els)

    def nth(self, i):
        return self.els[i]

    def first(self):
        return self.els[0]


class Page:
    def __init__(self, els):
        self.els = els
        self.context = None      # _save_storage(None) 应静默不拦

    def locator(self, _selector):
        return Loc(self.els)


# 真实 Casdoor 授权页的 input 布局（2026-10-26 抓取，顺序与 id 原样）
CASDOOR = [
    El(id="normal_login_application", val="HighwayVisualization"),   # 预填、只读
    El(id="normal_login_organization", val="ErpPlus"),               # 预填、只读
    El(id="input", placeholder="请输入用户名"),                       # ← 真正的账号框
    El(itype="password", id="normal_login_password", placeholder="请输入密码"),
]


def test_find_user_box_picks_real_username_not_application():
    """账号框必须选中 placeholder=请输入用户名 的那个，不能是「应用」「组织」。"""
    box = _ns()["_find_user_box"](Page(CASDOOR))
    assert box is not None
    assert box.get_attribute("id") == "input"
    assert box.get_attribute("placeholder") == "请输入用户名"


def test_find_user_box_skips_password_and_noise():
    """密码框、应用框、组织框都不该被选成账号框（只留一个合法候选时也能选对）。"""
    ns = _ns()
    only_noise = [CASDOOR[0], CASDOOR[1], CASDOOR[3]]
    assert ns["_find_user_box"](Page(only_noise)) is None
    # 中文 placeholder 优先于英文 id：即便顺序颠倒也要选带「账号」的那个
    swapped = [El(id="some_field"), El(id="x", placeholder="请输入账号")]
    assert ns["_find_user_box"](Page(swapped)).get_attribute("placeholder") == "请输入账号"


def test_login_url_hints_cover_real_chain():
    """真实跳转链上的每一跳都要被认成「还没到业务页」。"""
    ns = _ns()
    for url in (
        "http://test-env.example.com/login?redirect=/vehicle-query",
        "https://sso.example.com/login/oauth/authorize?client_id=d1c492&state=abc",
        "http://test-env.example.com/login/callback?code=xyz&state=abc",
    ):
        assert ns["_is_login_url"](url), url
    # 业务页不能误判
    assert not ns["_is_login_url"]("http://test-env.example.com/vehicle-query")


def test_abort_page_reports_first_reason_only():
    """登录失败只报一次原因：100 条用例共用同一份说明，而不是各记一条。"""
    ns = _ns()
    with pytest.raises(Skip, match="第一次"):
        ns["_abort_page"]("第一次失败的原因")
    with pytest.raises(Skip, match="第一次"):
        ns["_abort_page"]("第二次失败的原因")       # 仍报第一条
    assert ns["_LOGIN_ABORT"] == ["第一次失败的原因"]


def test_login_circuit_breaker_after_three_attempts():
    """重登成功过也可能会话过期快——第 4 次起必须熔断（真机 99 次登录的教训）。

    `_abort_page` 挡的是「登录失败」；「登录成功但每条用例都要重登」不经过它，
    以前没有闸。现在 _LOGIN_EVENTS≥3 直接 skip，把系统性失效暴露在第一分钟。
    """
    ns = _ns(TEST_USER="u", TEST_PASS="p")
    ns["_LOGIN_EVENTS"].extend(["a", "b", "c"])
    with pytest.raises(Skip, match="熔断"):
        ns["_ensure_login"](Page(CASDOOR))
    # 未到上限不熔断（正常一轮 ≤1 次绝不误伤）
    ns2 = _ns(TEST_USER="u", TEST_PASS="p")
    ns2["_LOGIN_EVENTS"].append("x")
    ns2["_abort_page"] = lambda *a, **k: None
    ns2["_fill_login"] = lambda page: "ok"
    ns2["_save_storage"] = lambda ctx: None
    ns2["_ensure_login"](Page(CASDOOR))          # 不抛 = 放行


def test_ensure_login_short_circuits_after_abort():
    """已经失败过就不再碰登录表单（这是不被服务端限流的关键）。"""
    ns = _ns(TEST_USER="u", TEST_PASS="p")
    ns["_LOGIN_ABORT"].append("前面已经失败")
    with pytest.raises(Skip, match="前面已经失败"):
        ns["_ensure_login"](Page(CASDOOR))


def test_login_url_ignores_business_page_with_login_substring():
    """路由名含 login 子串的业务页不许判成登录页（2026-11-16 全站侦察实测：
    /system/log/logininfor=登录日志页被 _wait_landing 当登录链死等 30 秒，
    侦察整轮 _Skip）。判据只看完整路径段：logininfor ≠ login 段。"""
    ns = _ns()
    for url in (
        "https://x.test/system/log/logininfor",
        "https://x.test/system/log/logininfor?tab=1",
        "https://x.test/app/logout-history",   # logout 段 ≠ login
        "https://x.test/system/logon-log",     # 整段是 logon-log？段前缀规则不误伤
    ):
        assert not ns["_is_login_url"](url), url
    # 真登录链路仍然全认
    for url in ("https://x.test/login", "https://x.test/signin",
                "https://x.test/oauth/authorize", "https://x.test/cas/login?service=y"):
        assert ns["_is_login_url"](url), url
