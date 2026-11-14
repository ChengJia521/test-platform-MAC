"""修3：menu_hints 只改走页顺序，不改采什么、不放宽 MAX_MENU/MAX_PAGES 上限。

回归锁：无 hints 时 _walk_site 的行为必须与改动前一致（按菜单发现顺序入队）。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.ui import recon as R


def _menus():
    return [
        {"name": "资源概览", "href": "/a"},
        {"name": "目标登记", "href": "/b"},
        {"name": "账号维护", "href": "/c"},
        {"name": "角色配置", "href": "/d"},
        {"name": "导出中心", "href": "/e"},
    ]


def test_hint_first_puts_matching_menu_first():
    got = R._hint_first(_menus(), ["目标登记"])
    assert got[0]["name"] == "目标登记"
    assert [m["name"] for m in got[1:]] == [
        "资源概览", "账号维护", "角色配置", "导出中心"]


def test_hint_first_bidirectional_contains():
    # 提示词比菜单名长（提示含菜单名）也要命中
    assert R._hint_first(_menus(), ["平台 > 目标登记 页面"])[0]["name"] == "目标登记"


def test_hint_first_no_match_keeps_order():
    got = R._hint_first(_menus(), ["完全不相干"])
    assert [m["name"] for m in got] == [m["name"] for m in _menus()]


def test_hint_first_empty_hints_returns_new_list():
    src = _menus()
    got = R._hint_first(src, [])
    assert got == src and got is not src


class _FakePage:
    url = "http://x/index"

    def goto(self, url, **kw):
        self.url = url


def _patch_walk(monkeypatch, visited):
    monkeypatch.setattr(R, "_targets", lambda landing, paths: ["/index"])

    def fake_scan(page, project, path, url):
        visited.append(path)
        return {"path": path, "menus": _menus() if path == "/index" else [],
                "count": 0}

    monkeypatch.setattr(R, "_scan_path", fake_scan)
    monkeypatch.setattr(R.rc, "path_of", lambda u: "/index")
    monkeypatch.setattr(R.rc, "abs_url", lambda base, p: "http://x" + p)
    monkeypatch.setattr(R.entries_mod, "href_path", lambda h: h)


def test_walk_site_hinted_page_enters_queue_first(monkeypatch):
    visited = []
    _patch_walk(monkeypatch, visited)
    R._walk_site(_FakePage(), "p", "http://x", None, True, ["目标登记"])
    assert visited[0] == "/index"
    assert visited[1] == "/b", visited   # 命中项排到队首，不是发现顺序的 /a


def test_walk_site_no_hints_unchanged(monkeypatch):
    visited = []
    _patch_walk(monkeypatch, visited)
    R._walk_site(_FakePage(), "p", "http://x", None, True)
    assert visited[1] == "/a", visited   # 回归锁：默认行为不变
