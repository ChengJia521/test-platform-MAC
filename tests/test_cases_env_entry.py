"""用例生成页的环境快照入口（/cases/env）。

守三件事：
1. 卡片在「没有快照」时也要出现——它是可选增强，不该因为还没采过就藏起来；
2. 采集失败必须把原因说清楚并**不挡生成**（快照只是增强，不是前置条件）；
3. 入口与 `/ui` 共用同一套底层，不另写一份侦察逻辑。

不真起浏览器：`engine.recon` 一律 monkeypatch。
"""

from __future__ import annotations

import web.case_env_views as cev


class _Form:
    """最小 form 替身：server2 用 getfirst，测试只实现它。"""

    def __init__(self, **kw):
        self._d = kw

    def getfirst(self, k, default=""):
        return self._d.get(k, default)


def _no_save(monkeypatch):
    """别让测试把真实 data/ui_env.json 改掉。"""
    from web import app2
    monkeypatch.setattr(app2, "_save_ui_env", lambda *a, **k: None)


def test_card_shows_when_no_snapshot(tmp_path, monkeypatch):
    card = cev.env_card("样本项目")
    assert 'action="/cases/env"' in card
    assert "暂无快照" in card
    assert 'name="url"' in card and 'name="pwd"' in card     # 地址与密码都有入口


def test_card_hides_password_value(monkeypatch):
    """密码框不回填：只回填地址和账号，密码始终要求重填或用已保存的。"""
    card = cev.env_card("样本项目", "http://甲:8080", "tester")
    assert 'value="http://甲:8080"' in card and 'value="tester"' in card
    assert 'type="password" name="pwd" size="18"\n' in card


def test_missing_project_is_rejected(monkeypatch):
    page = cev.view_cases_env(_Form(project=""))
    assert "缺少项目名称" in page
    assert "/cases?step=2" in page


def test_missing_url_is_rejected(monkeypatch):
    from web import app2
    monkeypatch.setattr(app2, "_load_ui_env",
                        lambda *a, **k: {"url": "", "user": "", "pass": ""})
    page = cev.view_cases_env(_Form(project="样本项目", url=""))
    assert "缺少被测地址" in page


def test_recon_failure_explains_and_does_not_block(monkeypatch):
    """采不到就说原因，并明确「不影响生成」——不能把可选步骤做成阻断。"""
    from web import app2
    monkeypatch.setattr(app2, "_load_ui_env",
                        lambda *a, **k: {"url": "http://甲:1", "user": "u", "pass": "p"})
    monkeypatch.setattr(cev.engine, "recon",
                        lambda *a, **k: {"ok": False, "error": "登录未完成：验证码"})
    page = cev.view_cases_env(_Form(project="样本项目"))
    assert "验证码" in page
    assert "不影响生成用例" in page
    assert "继续生成" not in page          # 失败时不假装能继续看快照


def test_recon_success_remembers_env_and_links_back(monkeypatch):
    from web import app2
    monkeypatch.setattr(app2, "_load_ui_env",
                        lambda *a, **k: {"url": "", "user": "", "pass": ""})
    saved = {}
    monkeypatch.setattr(app2, "_save_ui_env",
                        lambda u, n, p: saved.update(url=u, user=n, pwd=p))
    monkeypatch.setattr(cev.engine, "recon", lambda *a, **k: {
        "ok": True, "cached": False,
        "pages": [{"path": "/甲", "count": 7,
                   "groups": [{"label": "默认"}, {"label": "页签乙"}]}],
    })
    page = cev.view_cases_env(_Form(project="样本项目", url="http://甲:1",
                                    user="u", pwd="p"))
    assert "采集完成" in page and "7 条" in page and "页签乙" in page
    assert "/cases?step=2" in page
    assert saved.get("url") == "http://甲:1"        # 记住环境，下次不用重填


def test_cached_recon_says_no_login(monkeypatch):
    """有效期内复用要明说「本次没有登录」，否则用户以为白跑一趟。"""
    from web import app2
    monkeypatch.setattr(app2, "_load_ui_env",
                        lambda *a, **k: {"url": "http://甲:1", "user": "u", "pass": "p"})
    _no_save(monkeypatch)
    monkeypatch.setattr(cev.engine, "recon",
                        lambda *a, **k: {"ok": True, "cached": True, "pages": []})
    page = cev.view_cases_env(_Form(project="样本项目"))
    assert "没有登录" in page

def test_card_prefills_menu_hints_from_prd_paths(monkeypatch):
    """需求原文写了菜单路径，就把叶子名预填进 hints。

    2026-11-14 冷链的教训：hints 只影响「已发现的菜单怎么排」，落地页侧边栏
    没有目标页链接时永远匹配不上；预填叶子名才能让侦察按名字逐级点进去。
    """
    monkeypatch.setattr(cev, "_prd_leaves", lambda project: ["甲菜单", "乙菜单"])
    card = cev.env_card("样本项目")
    assert 'value="甲菜单，乙菜单"' in card
    assert 'name="menu_hints"' in card
    assert "已按需求原文写明的菜单路径" in card


def test_card_without_prd_paths_keeps_hints_empty(monkeypatch):
    """需求没写路径就不预填、不提示——不替项目猜菜单名。"""
    monkeypatch.setattr(cev, "_prd_leaves", lambda project: [])
    card = cev.env_card("样本项目")
    assert 'name="menu_hints" size="42" value=""' in card
    assert "已按需求原文写明的菜单路径" not in card


def test_hints_accepts_full_width_comma(monkeypatch):
    """预填用的是中文逗号，解析也得认，否则一次填 11 个名字会当成一个。"""
    from web import app2
    monkeypatch.setattr(app2, "_load_ui_env",
                        lambda *a, **k: {"url": "http://甲:1", "user": "u", "pass": "p"})
    _no_save(monkeypatch)
    seen = {}

    def _fake(project, url, paths, user, pwd, **kw):
        seen.update(kw)
        return {"ok": True, "cached": True, "pages": []}

    monkeypatch.setattr(cev.engine, "recon", _fake)
    cev.view_cases_env(_Form(project="样本项目", menu_hints="甲菜单，乙菜单"))
    assert seen.get("menu_hints") == ["甲菜单", "乙菜单"]
