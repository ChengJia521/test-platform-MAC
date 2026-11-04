# -*- coding: utf-8 -*-
"""PRD 行内删除（✕ 按钮 + POST JSON）回归测试。

注意：删除语义里包含「清掉章节缓存 prd_chapters.json」。本测试用 autouse
fixture 把 store.ROOT 指到 tmp——**绝不能在真实 data/uploads 与 data/kb 上跑**，
否则会把用户已上传解析的需求文档真删掉（踩过一次）。
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import web.app2 as app
from core import kb_store


@pytest.fixture(autouse=True)
def tmp_root(tmp_path, monkeypatch):
    """把所有落盘路径隔离到 tmp：store.ROOT 一改，uploads/kb 都跟着走。"""
    monkeypatch.setattr(app.store, "ROOT", str(tmp_path))
    os.makedirs(os.path.join(tmp_path, "data", "kb"), exist_ok=True)
    os.makedirs(os.path.join(tmp_path, "data", "uploads"), exist_ok=True)
    return tmp_path


def KB():
    return os.path.join(app.store.ROOT, "data", "kb", "prd_chapters.json")


def UP():
    return os.path.join(app.store.ROOT, "data", "uploads")


class _Form:
    """最小 form 替身：只实现 view_cases_prd_del 用到的 getfirst。"""

    def __init__(self, f):
        self.f = f

    def getfirst(self, k, d=None):
        return {("f"): self.f}.get(k, d)


def test_page_has_inline_delete_button():
    """上传列表每行渲染 ✕ 按钮（fetch 调用），不再有跳转链接。"""
    fp = os.path.join(UP(), "_pytest_inline.md")
    os.makedirs(UP(), exist_ok=True)
    open(fp, "w", encoding="utf-8").write("x")
    try:
        h = str(app.view_cases({"step": ["1"], "project": ["x"]}))
        assert "function delPrd" in h          # 行内删除 JS
        assert 'id="prdList"' in h             # 列表容器（删完据此判断是否为空）
        assert "delPrd(this)" in h             # ✕ 按钮
        assert f'data-f="{fp}"' in h           # 按钮带文件路径
        assert "prd-del?f" not in h            # 旧的跳转链接已移除
        assert "fetch('/cases/prd-del'" in h   # 走 POST，不刷新页面
    finally:
        if os.path.exists(fp):
            os.remove(fp)


def test_delete_endpoint_returns_json_and_removes_file():
    """POST 删除：真删文件、清章节缓存、返回 JSON（页面靠它就地移除该行）。"""
    kb_bak = open(KB(), encoding="utf-8").read() if os.path.exists(KB()) else None
    fp = os.path.join(UP(), "_pytest_del_check.md")
    os.makedirs(UP(), exist_ok=True)
    open(fp, "w", encoding="utf-8").write("x")
    try:
        r = app.view_cases_prd_del(_Form(fp))
        assert r == {"ok": True, "msg": "已删除 _pytest_del_check.md，可重新上传"}, r
        assert not os.path.exists(fp), "文件未删除"
        assert not os.path.exists(KB()), "章节缓存未清（会导致 step=2 用旧章节放行）"
        json.dumps(r, ensure_ascii=False)          # 必须可 JSON 序列化
    finally:
        if os.path.exists(fp):
            os.remove(fp)
        # 还原真实知识库：测试不得破坏已上传解析结果。
        if kb_bak is not None:
            open(KB(), "w", encoding="utf-8").write(kb_bak)


def test_delete_endpoint_rejects_outside_path():
    """越界路径 / 不存在的文件：返回 ok=False，不抛异常。"""
    r = app.view_cases_prd_del(_Form("C:/Windows/win.ini"))
    assert r["ok"] is False, r
    assert "不存在" in r["msg"] or "允许目录" in r["msg"], r

    r2 = app.view_cases_prd_del(_Form(""))
    assert r2["ok"] is False, r2


def test_delete_clears_doc_registry():
    """删文件时同步清 prd_docs 登记，避免页面残留读不到的「本次变更」。"""
    # 按项目分文件后，项目名为空的登记与章节落在 _shared 那份
    docs_p = kb_store.path_for("prd_docs", "")
    bch_p = kb_store.path_for("prd_baseline_chapters", "")
    bak = {p: (open(p, encoding="utf-8").read() if os.path.exists(p) else None)
           for p in (docs_p, bch_p, KB())}
    fp = os.path.join(UP(), "_pytest_registry.md")
    os.makedirs(UP(), exist_ok=True)
    open(fp, "w", encoding="utf-8").write("x")
    try:
        kb_store.save_kb("prd_baseline_chapters", "",
                         {"9.9": {"title": "哨兵章节", "text": "x"}})
        app._save_prd_docs({"change": {"name": "_pytest_registry.md", "path": fp}}, "")
        assert app.view_cases_prd_del(_Form(fp))["ok"]
        assert "change" not in app._prd_docs()      # 登记已清
        assert not os.path.exists(bch_p)            # 基线也没了 → 章节缓存清掉
    finally:
        if os.path.exists(fp):
            os.remove(fp)
        for p, content in bak.items():              # 还原真实数据
            if content is None:
                if os.path.exists(p):
                    os.remove(p)
            else:
                open(p, "w", encoding="utf-8").write(content)
