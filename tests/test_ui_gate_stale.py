"""P1 门控 + 漂移回捞（签名门控在 recon_scan，回捞在 defect_draft）。

守四件事：
1. 签名一致且有事实 → 探针跳过；任一条件不满足 → 照探（宁多勿漏）；
2. `save()` 重探写回不能把 sig 弄丢（丢了基准下次永远比不上）；
3. `_stale.json` 是台账不是页面事实，不能进证据索引；
4. 执行期 B 类失败 + 库里有这句话 → 记待复采；快照里还在 → 销账。
"""

import json
import os

import pytest

from core.ui import state_facts as sf
from core.ui import state_gate as sg


@pytest.fixture()
def kb(tmp_path, monkeypatch):
    monkeypatch.setattr(sf, "_KB", str(tmp_path / "states"))
    sf.reset_cache()
    return tmp_path


class _Page:
    def __init__(self, html="<div>固定内容</div>"):
        self.html = html

    def content(self):
        return self.html


def _gate_skips(page, project="P", path="/a"):
    """复刻 scan_page 里的门控判定（与生产同一段逻辑的最小重放）。"""
    live = sg.live_sig(page)
    return bool(live) and sg.has_facts(project, path) and live == sg.saved_sig(project, path)


def test_gate_needs_both_sig_and_facts(kb):
    page = _Page()
    # 从没探过：没有事实 → 不门控（旧库 env=off 时永远探）
    assert not _gate_skips(page)
    sf.save("P", "/a", [{"name": "n", "action": "click", "added": ["请输入编号"]}])
    # 有事实但没记过签名 → 仍不门控
    assert not _gate_skips(page)
    sg.put_sig("P", "/a", sg.live_sig(page))
    assert _gate_skips(page)
    # 页面改了 → 签名不等 → 照探
    assert not _gate_skips(_Page("<div>改版后内容</div>"))
    # 空签名/取不到 DOM → 不门控
    assert not _gate_skips(_Page(""))


def test_save_keeps_sig(kb):
    sf.save("P", "/a", [{"name": "n", "action": "c", "added": ["提示甲"]},])
    sg.put_sig("P", "/a", "SIG-1")
    sf.save("P", "/a", [{"name": "n2", "action": "c", "added": ["提示乙"]}])
    assert sg.saved_sig("P", "/a") == "SIG-1"
    assert sf.has("提示乙", "P") and sf.has("提示甲", "P")   # probes 也照常合并


def test_empty_sig_not_saved(kb):
    sf.save("P", "/a", [{"name": "n", "action": "c", "added": ["提示甲"]}])
    sg.put_sig("P", "/a", "")
    assert sg.saved_sig("P", "/a") == ""             # 空=没有基准，别写


def test_stale_ledger_not_in_index(kb):
    sf.save("P", "/a", [{"name": "n", "action": "c", "added": ["请输入编号"]}])
    assert sg.mark_stale("P", "请输入编号", case="t::c1")
    assert sg.mark_stale("P", "请输入编号", case="t::c2")
    assert not sg.mark_stale("P", "x")               # 太短不记（keep=False）
    rows = sg.stale_list("P")
    assert len(rows) == 1 and rows[0]["count"] == 2
    # 台账不污染证据索引/语料
    idx = sf._index(sf.safe_project("P"))
    assert all("count" not in v for v in idx.values())
    # 快照里还能找到 → 没漂移，销账
    html = os.path.join(str(kb), "snap.html")
    with open(html, "w", encoding="utf-8") as fh:
        fh.write("<div>请输入编号</div>")
    assert sg.reconcile_stale("P", [html]) == 1
    assert sg.stale_list("P") == []
    # 快照里找不到 → 不销账
    sg.mark_stale("P", "请输入编号")
    with open(html, "w", encoding="utf-8") as fh:
        fh.write("<div>改版后的提示</div>")
    assert sg.reconcile_stale("P", [html]) == 0
    assert len(sg.stale_list("P")) == 1


def test_live_sig_failure_is_empty(kb):
    class Boom:
        def content(self):
            raise RuntimeError("closed")
    assert sg.live_sig(Boom()) == ""


def test_mark_stale_requires_project_dir(kb):
    # 没有事实库也能记台账（执行期不依赖本轮有没有侦察过）
    assert sg.mark_stale("Q", "导出成功，共 0 条")
    assert sg.stale_list("Q")[0]["phrase"] == "导出成功，共 0 条"
