"""C1 下拉枚举值采集（recon_options）的离线测试。

真机点开下拉的 JS 要等下周有环境才跑得通；这里锁住**可离线验证的部分**：
归一/合并/读取与映射表的一致性，以及 JS 里不许出现业务词（通用性）。
"""

from __future__ import annotations

import json
import pathlib

import pytest

from core.ui import recon_options as ro
from core.ui import selector_map as sm
from core.ui import selectors


# ---------------------------------------------------------------- 归一
def test_normalize_dedup_and_noise():
    assert ro.normalize(["蓝", "蓝", " 黄绿 ", "", "x", "a" * 25]) == ["蓝", "黄绿", "x"]


def test_normalize_keeps_order_and_caps():
    opts = ro.normalize([f"选项{i}" for i in range(50)])
    assert len(opts) == ro.MAX_OPTIONS and opts[0] == "选项0"


# ---------------------------------------------------------------- 合并
def _table():
    return {"车牌颜色@查询面板": {"role": "select-container", "name": "车牌颜色"},
            "查询": {"role": "button", "name": "查询"}}


def test_merge_into_writes_options_for_container_only():
    table = _table()
    n = ro.merge_into(table, [{"name": "车牌颜色", "options": ["蓝", "黄", "绿"]}])
    assert n == 1
    assert table["车牌颜色@查询面板"]["options"] == ["蓝", "黄", "绿"]
    # 名字对不上（宁可不写，不猜）与按钮条目都不动
    assert ro.merge_into(table, [{"name": "不认识", "options": ["a"]}]) == 0
    assert "options" not in table["查询"]


def test_merge_into_merges_without_duplicates():
    table = _table()
    table["车牌颜色@查询面板"]["options"] = ["蓝", "红"]
    ro.merge_into(table, [{"name": "车牌颜色", "options": ["蓝", "绿"]}])
    assert table["车牌颜色@查询面板"]["options"] == ["蓝", "红", "绿"]


# ---------------------------------------------------------------- 读取
def test_options_of_reads_from_kb(tmp_path, monkeypatch):
    d = tmp_path / "甲项目"           # 映射表结构：MAP_ROOT/<项目>/*.json
    d.mkdir(parents=True)
    (d / "p.json").write_text(json.dumps(
        {"_meta": {"page": "/x"},
         "车牌颜色@查询面板": {"role": "select-container",
                               "name": "车牌颜色", "options": ["蓝", "黄"]}},
        ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(sm, "MAP_ROOT", str(tmp_path))
    assert ro.options_of("车牌颜色", "甲项目") == ["蓝", "黄"]
    assert ro.options_of("没这字段", "甲项目") == []
    assert ro.options_of("车牌颜色", "") == []       # 没项目名不读


# ---------------------------------------------------------------- 通用性
def test_collect_js_has_no_business_words():
    """JS 里只准出现框架类/结构特征，出现业务词就是针对性改动。"""
    js = ro.COLLECT_JS
    for banned in ("车辆", "车牌", "轨迹", "查询时段", "黄绿"):
        assert banned not in js


def test_container_selector_shared_with_main_recon():
    """容器判定必须与主侦察同一份常量——两处漂移会导致「有容器没选项」。"""
    assert ro.CONT_SEL == __import__(
        "core.ui.recon_collect", fromlist=["CONT_SEL"]).CONT_SEL


def test_collect_tolerates_broken_page():
    """evaluate 抛异常（页面跳转中/被销毁）→ 返回空列表，不抛。"""

    class Boom:
        def evaluate(self, *a, **k):
            raise RuntimeError("Execution context was destroyed")

    assert ro.collect(Boom(), _table()) == []


# ---------------------------------------------------------------- 落盘不被洗掉
def test_save_page_keeps_options(tmp_path, monkeypatch):
    """merge 成功的 options 必须活着落盘（2026-11-01 真机踩坑：ENTRY_KEYS
    白名单漏了 options、clean_entry 只收 str/int/bool，合并成功也被洗掉，
    真机侦察后映射表里 options 全空）。读回走 load_page 同一条路。"""
    monkeypatch.setattr(sm, "MAP_ROOT", str(tmp_path))
    table = _table()
    assert ro.merge_into(table, [{"name": "车牌颜色",
                                  "options": ["蓝", "黄", "绿"]}]) == 1
    dest = sm.save_page("甲项目", "/p", table, url="http://x/p")
    assert dest
    back = sm.load_page("甲项目", "/p")
    assert back["车牌颜色@查询面板"]["options"] == ["蓝", "黄", "绿"]
    assert ro.options_of("车牌颜色", "甲项目") == ["蓝", "黄", "绿"]


def test_clean_entry_drops_bad_options_shape():
    """options 非列表（手改坏）→ 整键丢弃，不写坏 JSON 结构。"""
    out = sm.clean_entry({"role": "select-container", "name": "某字段",
                          "options": "蓝,黄"})
    assert "options" not in out


# ---------------------------------------------------------------- 上下文归属
def _ctx_table():
    """同一页两个 tab 各一套面板：同名下拉必须分开存（真机 vehicle-query）。"""
    return {
        "颜色甲": {"role": "select-container", "name": "*颜色甲", "context": ""},
        "颜色甲@页签乙": {"role": "select-container", "name": "*颜色甲",
                          "context": "页签乙"},
    }


def test_merge_isolates_same_name_across_contexts():
    """页签乙采到的选项不许盖到默认上下文的同名条目上（真机：两个 tab 一套面板）。"""
    table = _ctx_table()
    n = ro.merge_into(table, [{"name": "颜色甲", "options": ["乙一", "乙二"],
                               "context": "页签乙"}], context="页签乙")
    assert n == 1
    assert table["颜色甲@页签乙"]["options"] == ["乙一", "乙二"]
    assert not table["颜色甲"].get("options")          # 默认上下文没被动过


def test_merge_explicit_context_beats_item_context():
    """显式传 context 时以现场为准：采集现场只知道当前 tab，条目自带值可被覆盖。"""
    table = _ctx_table()
    ro.merge_into(table, [{"name": "颜色甲", "options": ["甲一"], "context": ""}],
                  context="页签乙")
    assert table["颜色甲@页签乙"]["options"] == ["甲一"]
    assert not table["颜色甲"].get("options")


def test_merge_skips_when_context_has_no_entry():
    """上下文对不上就不写（宁可不写，不猜）——不能顺手写进另一个 tab 的条目。"""
    table = _ctx_table()
    assert ro.merge_into(table, [{"name": "颜色甲", "options": ["丙一"]}],
                         context="不存在的页签") == 0
    assert not table["颜色甲"].get("options")
    assert not table["颜色甲@页签乙"].get("options")


def test_merge_shares_options_with_alias_entries():
    """同一控件的两种叫法（标题/placeholder）共用枚举——只写命中的那个会留裂缝。"""
    table = {
        "颜色甲": {"role": "select-container", "name": "*颜色甲与编号",
                   "context": ""},
        "颜色甲与编号": {"role": "select-container", "name": "*颜色甲与编号",
                         "context": ""},
        "颜色甲@页签乙": {"role": "select-container", "name": "*颜色甲与编号",
                          "context": "页签乙"},
    }
    assert ro.merge_into(table, [{"name": "颜色甲", "options": ["甲一", "甲二"]}]) == 1
    assert table["颜色甲"]["options"] == ["甲一", "甲二"]
    assert table["颜色甲与编号"]["options"] == ["甲一", "甲二"]   # 别名同步
    assert not table["颜色甲@页签乙"].get("options")             # 别跨上下文


def test_options_of_context_semantics(tmp_path, monkeypatch):
    """上下文不跨着顶替：点名错了给空；不点名只认默认上下文。"""
    d = tmp_path / "甲项目"
    d.mkdir(parents=True)
    (d / "p.json").write_text(json.dumps(
        {"_meta": {"page": "/x"},
         "颜色甲": {"role": "select-container", "name": "*颜色甲", "context": ""},
         "颜色甲@页签乙": {"role": "select-container", "name": "*颜色甲",
                           "context": "页签乙", "options": ["乙一"]}},
        ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(sm, "MAP_ROOT", str(tmp_path))
    assert ro.options_of("颜色甲", "甲项目", "页签乙") == ["乙一"]
    assert ro.options_of("颜色甲", "甲项目", "页签丙") == []      # 点名错了不顶替
    # 不点名 = 默认上下文；它没有枚举就返回空，不拿页签乙的值去填（那就是猜）
    assert ro.options_of("颜色甲", "甲项目") == []


def test_module_has_no_business_words():
    """通用性红线：模块源码（含注释）不许出现业务词——机械拦，不靠自觉。"""
    src = pathlib.Path(ro.__file__).read_text(encoding="utf-8")
    for banned in ("车辆", "车牌", "轨迹", "查询时段", "蓝色", "黄绿", "商用"):
        assert banned not in src, f"业务词「{banned}」混进了 recon_options"
