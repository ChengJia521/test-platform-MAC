"""选择器注册表（scan → merge → 翻译器优先引用）的回归。"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ui import selector_registry as reg  # noqa: E402
from core.ui import selectors as _sel         # noqa: E402


class FakePage:
    """scan_page_dom 的最小 page：eval_on_selector_all 返回预置候选。"""

    url = "http://test-env.example.com/vehicle-query"

    def __init__(self, rows):
        self._rows = rows

    def eval_on_selector_all(self, js):
        return list(self._rows)


ROWS = [
    {"tag": "input", "id": "plate", "name": "", "ph": "请输入车牌号",
     "aria": "", "tid": "", "role": "", "type": "text", "cls": "u-input__inner",
     "t": "", "vis": True},
    {"tag": "button", "id": "", "name": "", "ph": "", "aria": "查询",
     "tid": "", "role": "button", "type": "", "cls": "u-button", "t": "查询",
     "vis": True},
    {"tag": "div", "id": "", "name": "", "ph": "", "aria": "", "tid": "",
     "role": "", "type": "", "cls": "", "t": "", "vis": True},   # 无锚点不收
]


def test_scan_page_dom_collects_semantic_anchors_only():
    out = reg.scan_page_dom(FakePage(ROWS))
    assert len(out) == 2
    fill = next(e for e in out if e["action"] == "fill")
    click = next(e for e in out if e["action"] == "click")
    assert fill["target"] == "请输入车牌号" and fill["path"] == "/vehicle-query"
    assert click["target"] == "查询"
    assert fill["id"] == "plate" and fill["cls"] == "u-input__inner"


def test_merge_is_incremental_and_source_ranked(tmp_path):
    root = str(tmp_path)
    n1 = reg.merge("P", reg.scan_page_dom(FakePage(ROWS)), source="scan", root=root)
    assert n1 == 2
    # 同键重扫（内容不变）→ 零变更
    assert reg.merge("P", reg.scan_page_dom(FakePage(ROWS)),
                     source="scan", root=root) == 0
    # manual 升级覆盖 scan；scan 再来不能把 manual 打回去
    key = reg.entry_key("/vehicle-query", "click", "查询")
    manual = dict(ROWS[1], path="/vehicle-query", action="click",
                  target="查询", id="btn-q")
    assert reg.merge("P", [manual], source="manual", root=root) == 1
    table = reg.load("P", root)
    assert table[key]["source"] == "manual" and table[key]["id"] == "btn-q"
    assert reg.merge("P", reg.scan_page_dom(FakePage(ROWS)),
                     source="scan", root=root) == 0
    # 条目带 struct 简化结构路径（L2.5 候选来源）
    assert table[reg.entry_key("/vehicle-query", "fill", "请输入车牌号")]["struct"]


def test_query_and_structs_for(tmp_path):
    root = str(tmp_path)
    reg.merge("P", reg.scan_page_dom(FakePage(ROWS)), source="scan", root=root)
    hit = reg.query("P", "/vehicle-query", "fill", "请输入车牌号", root=root)
    assert hit and hit["placeholder"] == "请输入车牌号"
    structs = {k: v for k, v in reg.load("P", root).items() if v.get("struct")}
    assert structs


def test_to_selector_table_feeds_translator(tmp_path, monkeypatch):
    root = str(tmp_path)
    reg.merge("P", reg.scan_page_dom(FakePage(ROWS)), source="scan", root=root)
    table = reg.to_selector_table("P", root)
    # 翻译器查表键 = target；注册表条目不带 context（默认上下文，不被 _ctx_ok 过滤）
    assert table["查询"]["source"] == "registry"
    assert "context" not in table["查询"]
    # selectors.use 合并后翻译器 take() 能直接命中注册表条目
    monkeypatch.chdir(tmp_path)
    with _sel.use("P", root):
        got = _sel.take("查询", "click")
    assert got and got.get("source") == "registry"


def test_use_pairs_selector_map_and_registry_under_same_root(tmp_path):
    """selector_map 与注册表必须按同一个 root 读取，不能串到 cwd/全局 MAP_ROOT。"""
    root = str(tmp_path)
    reg.merge("P", reg.scan_page_dom(FakePage(ROWS)), source="scan", root=root)
    _sel.save_page("P", "/v", {"页面按钮": {"role": "button", "name": "查询"}},
                   root=root)
    with _sel.use("P", root):
        assert _sel.take("页面按钮", "click")["name"] == "查询"
        assert _sel.take("查询", "click")["source"] == "registry"


def test_registry_warning_uses_stable_relative_path(tmp_path):
    import warnings
    root = str(tmp_path)
    path = reg.reg_file("P", root)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"bad": {"action": "click", "target": "x"}}, f)
    with warnings.catch_warnings(record=True) as got:
        warnings.simplefilter("always")
        reg.load("P", root)
    text = str(got[0].message)
    assert "data/kb/selectors/P/selector_registry.json" in text
    assert root not in text


def test_attach_snapshot_records_reference(tmp_path):
    root = str(tmp_path)
    reg.merge("P", reg.scan_page_dom(FakePage(ROWS)), source="scan", root=root)
    keys = list(reg.load("P", root))
    assert reg.attach_snapshot("P", keys, "vehicle-query.png", root=root) == len(keys)
    hit = reg.query("P", "/vehicle-query", "click", "查询", root=root)
    assert hit["snap"] == "vehicle-query.png"
    assert reg.stats("P", root)["by_source"] == {"scan": 2}
