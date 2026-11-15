"""P3 裁决清单的守门测试。

守的是分档判据（改错一处就会把「没证据」的断言放行）与降级：
- 缺证据：text_unverified 且事实库没采到；
- 采纳：文案在事实库里有实抓（带页面/截图）；
- 待裁决：证据档位弱、或账本有而后端没证据；
- 疑似漂移：执行期回捞台账并进同一份清单；
- 报告坏了不抛（落盘失败返回空串）。
"""

import os

import pytest

from core.ui import replay_report as rr
from core.ui import state_facts as sf


@pytest.fixture()
def kb(tmp_path, monkeypatch):
    monkeypatch.setattr(sf, "_KB", str(tmp_path / "states"))
    sf.reset_cache()
    return tmp_path


def _stub(monkeypatch, rows, project="P"):
    from core.ui import assertion_cache
    monkeypatch.setattr(assertion_cache, "load", lambda p: {"rows": rows})


def test_groups_classified(kb, monkeypatch):
    sf.save("P", "/q", [{"name": "valid_query", "action": "有效查询（click 提交）",
                         "added": ["查询成功0条"], "shot": "q.png", "error": ""}])
    _stub(monkeypatch, {
        "查询成功0条": {"evidence": "text_unverified#查询成功0条"},   # 库里有 → 采纳
        "页面上没有的话": {"evidence": "text_unverified#页面上没有的话"},
        "结构断言": {"evidence": "structural#locator"},
        "弱证据": {"evidence": "field_map#车牌号", "weak": True},
    })
    rep = rr.build("P")
    g = rep["groups"]
    assert [r["text"] for r in g["采纳"]] == ["查询成功0条"]
    assert g["采纳"][0]["page"] == "/q" and g["采纳"][0]["shot"] == "q.png"
    assert {r["text"] for r in g["缺证据"]} == {"页面上没有的话"}
    assert {r["text"] for r in g["待裁决"]} == {"结构断言", "弱证据"}
    assert rep["counts"]["采纳"] == 1 and rep["counts"]["缺证据"] == 1


def test_drift_folded_in(kb, monkeypatch):
    from core.ui import state_gate
    state_gate.mark_stale("P", "导出成功，共 0 条")
    _stub(monkeypatch, {})
    rep = rr.build("P")
    assert [r["text"] for r in rep["groups"]["疑似漂移"]] == ["导出成功，共 0 条"]
    assert "疑似漂移" in rr.markdown(rep)


def test_markdown_has_how_to_use(kb, monkeypatch):
    _stub(monkeypatch, {"甲文案": {"evidence": "text_unverified#甲文案"}})
    md = rr.markdown(rr.build("P"))
    for word in ("采纳", "待裁决", "缺证据", "疑似漂移", "怎么用"):
        assert word in md
    assert "甲文案" in md


def test_write_reports_path(kb, monkeypatch, tmp_path):
    _stub(monkeypatch, {})
    dest = rr.write("P", out_dir=str(tmp_path))
    assert dest.endswith("verdict-report.md") and os.path.isfile(dest)
    assert "裁决清单" in open(dest, encoding="utf-8").read()


def test_weak_flag_absent_does_not_fall_to_review(kb, monkeypatch):
    """回归：`weak` 缺失时曾被 `str(None)` 当成真值，把所有断言都判成待裁决。"""
    sf.save("P", "/q", [{"name": "valid_query", "action": "有效查询",
                         "added": ["查询成功0条"], "shot": "q.png", "error": ""}])
    _stub(monkeypatch, {"查询成功0条": {"evidence": "text_unverified#查询成功0条"}})
    rows = rr.build("P")["groups"]
    assert [r["text"] for r in rows["采纳"]] == ["查询成功0条"]
    assert rows["待裁决"] == []


def test_broken_ledger_degrades(kb, monkeypatch):
    from core.ui import assertion_cache

    def boom(p):
        raise RuntimeError("坏账本")
    monkeypatch.setattr(assertion_cache, "load", boom)
    rep = rr.build("P")                           # 不抛
    assert rep["counts"]["采纳"] == 0
    blocker = kb / "not-a-dir"
    blocker.write_text("", encoding="utf-8")      # 父路径是文件，两个系统都建不了目录
    assert rr.write("P", out_dir=str(blocker / "sub")) == ""   # 落盘失败返回空串


def test_card_html_renders_groups(kb, monkeypatch):
    sf.save("P", "/q", [{"name": "valid_query", "action": "有效查询",
                         "added": ["查询成功0条"], "shot": "q.png", "error": ""}])
    _stub(monkeypatch, {"查询成功0条": {"evidence": "text_unverified#查询成功0条"},
                        "缺的": {"evidence": "text_unverified#缺的"}})
    html = rr.card_html("P")
    assert "裁决清单" in html and "采纳" in html and "缺证据" in html
    assert "查询成功0条" in html and "看截图" in html   # 有截图给下载链接
    assert "为什么" not in html                        # 不塞无关注释


def test_card_html_empty_returns_blank(kb, monkeypatch):
    _stub(monkeypatch, {})
    assert rr.card_html("P") == ""                     # 没数据不占版面


def test_card_html_escapes(kb, monkeypatch):
    _stub(monkeypatch, {'<script>x</script>': {"evidence": "text_unverified#x"}})
    html = rr.card_html("P")
    assert "<script>" not in html and "&lt;script&gt;" in html
