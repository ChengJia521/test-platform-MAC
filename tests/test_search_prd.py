"""search_prd 整本说明书跨章节检索 自验证（纯逻辑，不联网不调模型）。

背景：只有 read_chapter 时模型「不知道该读哪一节」——结果/可视化类要求
（回放倍速档位、导出、同时上图）散落在改动节之外的章节里，只在当前节找会漏。
search_prd 先按关键词召回章节号，再交给 read_chapter 精读。
"""
import inspect
import json
import sys

import pytest

sys.path.insert(0, ".")
from core.agents.case_agent import graph, tools

# 正文取自真实需求文档「轨迹可视化 / 信息导出」等节的转写，只保留验证锚点。
# 3.1.1.3.1 故意加了长前缀：关键词落在正文后半段，用来证明片段是「围绕关键词
# 截取」而不是「只截开头 160 字」——只截开头会看不到「时间轴」。
_PREFIX = "（1）地图渲染：展示起终点、方向箭头、停留点；" * 6
BASELINE = {
    "3.1.1.3.1": {
        "title": "单一车辆实时位置/轨迹可视化",
        "text": (_PREFIX + "（4）轨迹回放：a.支持播放、暂停、继续播放、"
                 "倍数播放（X1、X5、X10、X20、X50）；"
                 "b.支持时间轴拖动：拖动时显示当前拖动的日期时间节点。"),
        "table_count": 1, "body_len": 0,
    },
    "3.1.1.4.1": {
        "title": "单一车辆实时位置/轨迹信息导出",
        "text": "支持导出，导出格式为 csv；无数据时不生成文件并提示。",
        "table_count": 0, "body_len": 0,
    },
    "3.1.1.3.2": {
        "title": "批量车辆实时位置/轨迹可视化",
        "text": "至多5条轨迹同时上图，超出时给出提示。",
        "table_count": 0, "body_len": 0,
    },
    "3.1.1.2.1": {"title": "多车实时位置查询",
                  "text": "下载 Excel 模板后批量导入车牌号查询。",
                  "table_count": 1, "body_len": 0},
    # 凑够 >5 个含「车辆」的章节，验证 _MAX_HITS 截断
    "3.9.1": {"title": "车辆统计", "text": "车辆总数统计。",
              "table_count": 0, "body_len": 0},
    "3.9.2": {"title": "车辆明细", "text": "车辆明细列表。",
              "table_count": 0, "body_len": 0},
    "3.9.3": {"title": "车辆导出", "text": "车辆数据导出。",
              "table_count": 0, "body_len": 0},
}

MAIN = {"3.1.1.2": {"title": "多车实时位置查询（主需求）",
                    "text": "下载 Excel 模板，批量导入车牌号后查询。",
                    "table_count": 1, "body_len": 0}}


@pytest.fixture
def kb(tmp_path, monkeypatch):
    """把 _KB_DIR 指到 tmp：search_prd 走 _load_kb 的模块级路径。"""
    d = tmp_path / "kb"
    d.mkdir()
    (d / "prd_chapters.json").write_text(
        json.dumps(MAIN, ensure_ascii=False), encoding="utf-8")
    (d / "prd_baseline_chapters").mkdir()
    (d / "prd_baseline_chapters" / "_shared.json").write_text(
        json.dumps(BASELINE, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(tools, "_KB_DIR", str(d))
    return d


def _call(*a, **kw):
    return json.loads(tools.search_prd.func(*a, **kw))


def _snip_of(out, number):
    return next(h["match_snippet"] for h in out["hits"]
                if h["number"] == number)


def test_replay_hit_returns_number_and_keyword_centered_snippet(kb):
    """自验证 1：回放 → 命中含倍速档位 + 时间轴拖动的章节。"""
    out = _call("回放")
    assert out["ok"] is True and out["count"] >= 1
    assert "3.1.1.3.1" in [h["number"] for h in out["hits"]]
    snip = _snip_of(out, "3.1.1.3.1")
    # 关键词在正文后半段：能同时看到档位与时间轴，说明片段是围绕命中处截的
    assert "倍数播放" in snip and "时间轴" in snip
    assert "X1" in snip and "X50" in snip
    assert len(snip) <= 161


def test_export_and_simultaneous_hits(kb):
    """自验证 1：导出 → csv 导出节；同时上图 → 至多5条节。"""
    out = _call("导出")
    assert out["ok"] is True
    assert "3.1.1.4.1" in [h["number"] for h in out["hits"]]
    assert "csv" in _snip_of(out, "3.1.1.4.1")

    out2 = _call("同时上图")
    assert out2["ok"] is True
    assert "3.1.1.3.2" in [h["number"] for h in out2["hits"]]
    assert "至多5条" in _snip_of(out2, "3.1.1.3.2")


def test_source_switch_and_edge_cases(kb):
    """source 切换、坏 source、空词、无命中、_MAX_HITS 截断。"""
    # 默认 baseline；显式 main 走主需求库
    assert _call("回放")["source"] == "baseline"
    main_out = _call("模板", source="main")
    assert main_out["source"] == "main"
    assert "3.1.1.2" in [h["number"] for h in main_out["hits"]]

    bad = _call("x", source="xxx")
    assert bad["ok"] is False and "main / baseline" in bad["error"]

    empty = _call("   ")
    assert empty["ok"] is False and "keyword 为空" in empty["error"]

    none = _call("绝不可能出现的词zzz")
    assert none["ok"] is True and none["count"] == 0
    assert "无命中" in none["hint"]

    assert _call("车辆")["count"] == tools._MAX_HITS

    # 异常兜底：章节库文件被写坏时不能抛（按项目分文件后坏的是 _shared 那份）
    kb.joinpath("prd_baseline_chapters", "_shared.json").write_text(
        "{bad json", encoding="utf-8")
    out = _call("回放")
    assert out["ok"] is False


def test_registered_and_read_chapter_untouched():
    """自验证 2：已注册到 graph.TOOLS；read_chapter 签名与行为未被动过。"""
    names = [t.name for t in graph.TOOLS]
    assert "search_prd" in names
    assert names.index("search_prd") == names.index("read_chapter") + 1
    # 签名合同：read_chapter 未动过；kb_search 阶段2 增加了 project（RAG 检索）
    assert list(inspect.signature(
        tools.read_chapter.func).parameters) == ["number", "source"]
    assert list(inspect.signature(
        tools.kb_search.func).parameters) == ["keyword", "project"]
