"""登录相关的两个「静默坑」回归。

1. `_save_ui_env` 曾把已记住的账号密码整体写成空串——第 2 步弹窗没带回账号时
   就会发生，现象是「每条用例都超时」，完全看不出是凭据丢了；
2. 登录失败时 100 条用例各自报不同的元素找不到，看不出根因是同一个。
   `_login_hint` 负责把「登录没成」提炼成一句，结果页顶部直显。
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import web.app2 as app2  # noqa: E402


def _res(msg="", status="broken"):
    return {"status": status, "statusDetails": {"message": msg} if msg else {}}


def test_login_hint_detects_massive_login_failure():
    results = [_res("Skipped: 账号密码已提交但未通过（账号密码错误、需验证码或限流）")
               for _ in range(6)] + [_res("Timeout 30000ms", "broken")]
    hint = app2._login_hint(results)
    assert "账号密码" in hint


def test_login_hint_ignores_product_cases_mentioning_login():
    """零星几条带「登录」的是产品用例（如「会话过期跳登录页」），不当全局结论。"""
    results = [_res("Timeout 30000ms", "broken") for _ in range(9)]
    results.append(_res("expect 跳转登录页失败"))
    assert app2._login_hint(results) == ""


def test_login_hint_empty_when_all_pass():
    assert app2._login_hint([_res("", "passed") for _ in range(5)]) == ""
    assert app2._login_hint([]) == ""


def test_save_env_keeps_previous_credentials(tmp_path, monkeypatch):
    """表单只带回地址时，不能把已记住的账号密码清空。"""
    f = tmp_path / "ui_env.json"
    monkeypatch.setattr(app2, "UI_ENV_FILE", str(f))
    app2._save_ui_env("http://a/", "user_001", "pwd@123")

    app2._save_ui_env("http://b/", "", "")          # 弹窗没带账号回来
    got = json.loads(f.read_text(encoding="utf-8"))
    assert got["url"] == "http://b/"
    assert got["user"] == "user_001" and got["pass"] == "pwd@123"

    app2._save_ui_env("", "user_002", "")           # 只改账号
    got = json.loads(f.read_text(encoding="utf-8"))
    assert got["user"] == "user_002" and got["pass"] == "pwd@123"
    assert got["url"] == "http://b/"


def test_save_env_never_writes_all_blank(tmp_path, monkeypatch):
    f = tmp_path / "ui_env.json"
    monkeypatch.setattr(app2, "UI_ENV_FILE", str(f))
    app2._save_ui_env("", "", "")
    assert not f.exists()


def test_cred_hint_warns_when_missing():
    assert "未填写" in app2._cred_hint("", "")
    assert "未填写密码" in app2._cred_hint("user_001", "")
    ok = app2._cred_hint("user_001", "x" * 8)
    assert "user_001" in ok and "密码已填" in ok


def test_pytest_env_bypasses_proxy_for_target_host():
    """被测地址必须进 NO_PROXY：本机代理会把内网请求打到代理上（502/超时）。"""
    env = app2._pytest_env({"BASE_URL": "http://test-env.example.com/"})
    assert "test-env.example.com" in env["NO_PROXY"]
    assert "test-env.example.com" in env["NO_PROXY"]
    # 端口片段写错（无端口）时也不能崩
    env2 = app2._pytest_env({"BASE_URL": "http://example.com/x"})
    assert "example.com" in env2["NO_PROXY"]
