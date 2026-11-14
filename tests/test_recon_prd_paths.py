"""按 PRD 原文菜单路径定向补采：路径只从需求原文取，hints 空 → 行为不变。

回归锁两条：① 没写菜单路径的项目返回空（侦察与改造前逐字一致）；
② 路径命中后才点进去，且受 MAX_PAGES 上限约束。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.ui import prd_pages, recon as R, recon_path


def test_paths_from_prd_quoted_menu(monkeypatch):
    monkeypatch.setattr(prd_pages, "paths", lambda p: ["甲 > 乙 > 丙"])
    assert recon_path.targets("x", ["丙"]) == ["甲 > 乙 > 丙"]
    assert recon_path.targets("x", ["丙类"]) == ["甲 > 乙 > 丙"]   # 提示含叶子


def test_targets_empty_hints_returns_nothing():
    # hints 空 = 调用方没点目标页，不许自作主张跑登录点菜单
    assert recon_path.targets("冷链物流综合平台", []) == []
    assert recon_path.targets("冷链物流综合平台", ["社会主体"]) != []


def test_paths_without_prd_returns_empty():
    assert prd_pages.paths("这个项目没有需求章节") == []


def test_walk_skips_unreachable_path(monkeypatch):
    """点不动的路径只跳过，不抛异常——目标页采不到不该拖垮整轮侦察。"""
    class _P:
        url = "http://x/index"

    def boom(*a, **k):
        raise AssertionError("进不去")

    monkeypatch.setattr(recon_path.scan, "click_ns",
                        lambda: {"_nav_menu": boom})
    assert recon_path.walk(_P(), ["甲 > 乙"]) == []


class _FakePage:
    url = "http://x/index"

    def goto(self, url, **kw):
        self.url = url


def _patch(monkeypatch, visited, prd_hits):
    monkeypatch.setattr(R, "_targets", lambda landing, paths: ["/index"])
    monkeypatch.setattr(R.rc, "path_of", lambda u: "/index")
    monkeypatch.setattr(R.rc, "abs_url", lambda base, p: "http://x" + p)

    def fake_scan(page, project, path, url):
        visited.append(path)
        return {"path": path, "menus": [], "count": 0}

    monkeypatch.setattr(R, "_scan_path", fake_scan)
    monkeypatch.setattr(recon_path, "targets", lambda p, h: ["甲 > 乙"])
    monkeypatch.setattr(recon_path, "walk", lambda page, paths: list(prd_hits))


def test_walk_site_scans_prd_targets_once(monkeypatch):
    visited = []
    _patch(monkeypatch, visited, ["/target"])
    R._walk_site(_FakePage(), "p", "http://x", None, True, ["乙"])
    assert visited == ["/index", "/target"], visited


def test_walk_site_no_hits_unchanged(monkeypatch):
    visited = []
    _patch(monkeypatch, visited, [])
    R._walk_site(_FakePage(), "p", "http://x", None, True, ["乙"])
    assert visited == ["/index"], visited
