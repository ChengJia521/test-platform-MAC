# -*- coding: utf-8 -*-
"""路由发现与 BSK 枚举绑定的纯逻辑测试（不启浏览器）。

覆盖两个真机踩出来的判据：
1. 路由表规范化——动态段/结构页/父容器路由都不能当页面采；
2. 枚举绑定——必须挂到**同一个控件**上（ctl 优先），别名条目共用一份取值，
   对不上宁可不写（写错字段比没写更糟：会产出无法成立的断言）。
"""
from __future__ import annotations

import json
import os

from core.ui import recon_bsk_options as ro_bsk
from core.ui import recon_routes as rr


def test_normalize_drops_dynamic_and_structural():
    raw = [
        {"path": "/a/list", "title": "列表"},
        {"path": "/a/detail/:id", "title": "详情"},
        {"path": "/a/*", "title": "通配"},
        {"path": "/login", "title": ""},
        {"path": "/redirect/:path(.*)", "title": ""},
        {"path": "/401", "title": ""},
        {"path": "/", "title": "首页"},
        {"path": "/a/list", "title": "重复"},
    ]
    got = [x["path"] for x in rr.normalize(raw)]
    assert got == ["/a/list"]


def test_normalize_drops_parent_of_another_route():
    """有子路由的父路由没有独立页面内容，采它只会拿到空壳。"""
    raw = [{"path": "/sys"}, {"path": "/sys/user"}, {"path": "/ops/board"}]
    got = [x["path"] for x in rr.normalize(raw)]
    assert got == ["/sys/user", "/ops/board"]


def test_normalize_keeps_prefix_lookalike():
    """/a/b 与 /a/bc 是两页，别按字符串前缀误判成父子。"""
    raw = [{"path": "/a/b"}, {"path": "/a/bc"}]
    assert len(rr.normalize(raw)) == 2


def test_save_and_paths_roundtrip(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rr.save("P", "https://x.test/", [{"path": "/a", "title": "甲"},
                                     {"path": "/b", "title": ""}], source="router")
    f = os.path.join("data", "kb", "selectors", "P", "bsk_routes.json")
    assert os.path.isfile(f)
    data = json.load(open(f, encoding="utf-8"))
    assert data["routes"][0]["menu"] == "甲"
    assert rr.paths_of("P") == ["/a", "/b"]


def _entry(**kw):
    base = {"role": "select-container", "name": "X", "label": "X",
            "placeholder": "请选择", "cls": "u-select"}
    base.update(kw)
    return base


def test_merge_binds_by_ctl_and_shares_alias():
    table = {
        "状态": _entry(ctl="c1", dom_seq="0"),
        "请选择": _entry(ctl="c1", dom_seq="0"),      # 同一控件的别名条目
        "类型": _entry(ctl="c2", dom_seq="1"),
    }
    got = [{"seq": 0, "ctl": "c1", "ph": "请选择", "options": ["正常", "停用"]}]
    n = ro_bsk.merge_into(table, got)
    assert n == 2
    assert table["状态"]["options"] == ["正常", "停用"]
    assert table["请选择"]["options"] == ["正常", "停用"]   # 别名共用一份
    assert "options" not in table["类型"]                  # 不串到别的字段


def test_merge_by_ctl_survives_seq_shift():
    """采集与枚举是两次枚举，页面可见性变化会让序位错位；ctl 不受影响。"""
    table = {"状态": _entry(ctl="c1", dom_seq="3")}
    got = [{"seq": 1, "ctl": "c1", "ph": "请选择", "options": ["正常"]}]
    assert ro_bsk.merge_into(table, got) == 1
    assert table["状态"]["options"] == ["正常"]


def test_merge_refuses_unknown_control():
    """对不上任何控件的取值一律丢弃：宁可这条字段没枚举，也不能写错字段。"""
    table = {"状态": _entry(ctl="c1", dom_seq="0")}
    got = [{"seq": 9, "ctl": "cX", "ph": "另一个占位", "options": ["值"]}]
    assert ro_bsk.merge_into(table, got) == 0
    assert "options" not in table["状态"]


def test_merge_old_table_falls_back_to_placeholder():
    """老映射表没有 ctl/dom_seq 时按占位文本兜底（行为与改造前一致）。"""
    table = {"协议类型": _entry(placeholder="请选择协议类型", cls="u-select")}
    got = [{"seq": 0, "ctl": "", "ph": "请选择协议类型", "options": ["甲", "乙"]}]
    assert ro_bsk.merge_into(table, got) == 2
    assert table["协议类型"]["options"] == ["甲", "乙"]


class _FakePage:
    def __init__(self, val=None, boom=""):
        self.val, self.boom = val, boom

    def evaluate(self, js):
        if self.boom:
            raise RuntimeError(self.boom)
        return self.val


def test_fetch_pw_shape_and_fallback():
    got = rr.fetch_pw(_FakePage({"source": "vue3",
                                 "routes": [{"path": "/a", "title": "甲"}],
                                 "errs": []}))
    assert got["source"] == "vue3" and got["routes"][0]["path"] == "/a"
    # evaluate 抛异常 / 返回非 dict：都是空手回来带原因，不抛
    bad = rr.fetch_pw(_FakePage(boom="SecurityError"))
    assert bad["routes"] == [] and "SecurityError" in bad["errs"][0]
    none = rr.fetch_pw(_FakePage(val=None))
    assert none["routes"] == [] and none["errs"]
