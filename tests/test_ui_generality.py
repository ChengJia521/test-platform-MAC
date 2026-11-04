# -*- coding: utf-8 -*-
"""换域通用性四例（2026-11-01，从电商/支付两个参考项目实测里抽出来的判据）。

这四个洞都不是「某项目特有」，而是**通用层默认了某个域的形态**：
  ① 侦察按 URL 路径命名映射表（首页 index.json），生成按「页面菜单」取名 →
     单页应用永远对不上（实测：侦察成功但命中 0 条）；
  ② 预期写「输入框显示X」却没写控件名 → 直接 TODO，白白丢掉步骤里已有的主语；
  ③ 可断言真值长度卡 10 字 → 订单号/交易号这类 13~24 位编号全被判「无字面量」；
  ④ 用例语境出现「结果列表页」就补批量上传流程 → 别的域的单条查询列表被误补。

判据只认语言/形态，不认领域：编号形态、步骤与预期一一对应、批量语境。
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ui import assertion_rules as ar            # noqa: E402
from core.ui import assertion_tokens as at          # noqa: E402
from core.ui import nav_prelude as np               # noqa: E402
from core.ui import selector_map as sm              # noqa: E402


# ------------------------------------------------ ① 单页应用的映射表兜底

def test_load_page_falls_back_to_only_map(tmp_path, monkeypatch):
    """精确路径没有、项目只有一张表 → 用那一张（单页应用的唯一合理解）。"""
    monkeypatch.setattr(sm, "MAP_ROOT", str(tmp_path))
    base = os.path.join(str(tmp_path), "P")
    os.makedirs(base)
    with open(os.path.join(base, "index.json"), "w", encoding="utf-8") as fh:
        json.dump({"_meta": {}, "查询": {"role": "button"}}, fh, ensure_ascii=False)
    assert "查询" in sm.load_page("P", "订单查询")


def test_load_page_does_not_guess_between_maps(tmp_path, monkeypatch):
    """两张表以上 → 不做任何猜测（拿错页的表比没有更糟）。"""
    monkeypatch.setattr(sm, "MAP_ROOT", str(tmp_path))
    base = os.path.join(str(tmp_path), "P")
    os.makedirs(base)
    for name in ("a", "b"):
        with open(os.path.join(base, name + ".json"), "w", encoding="utf-8") as fh:
            json.dump({"_meta": {}, name: {"role": "button"}}, fh, ensure_ascii=False)
    assert sm.load_page("P", "订单查询") == {}


# ------------------------------------------------ ② 借配对步骤的控件主语

def test_expected_borrows_field_from_paired_step():
    """步骤写了「在「订单号」输入框输入…」→ 预期「输入框显示X」可以断该控件。"""
    from core.ui import assertion_map as amap
    code, kind, why = amap.one(
        "输入框显示TB20261101001",
        step="在「订单号」输入框输入TB20261101001")
    assert kind == "value" and "_expect_value" in code and "订单号" in code
    assert "TB20261101001" in code


def test_expected_without_field_still_todo():
    """步骤里也没有控件名 → 仍留 TODO（不猜）。"""
    from core.ui import assertion_map as amap
    code, kind, _why = amap.one("输入框显示A1", step="查看页面")
    assert kind == "todo" and "TODO" in code


def test_cache_outranks_borrowed_field(tmp_path, monkeypatch):
    """缓存里有定稿断言时，借主语不许顶掉它（真机 test_28 的回归点）。

    真机现场：预期「输入框显示abc（若限制非数字则显示为空【待确认】）」+ 步骤
    「在「阈值」输入框中输入abc」——借主语会断 value="abc"，而缓存里是看过截图的
    `value=""`（控件拒绝字母）。文本推断不能推翻证据。
    """
    from core.ui import assertion_cache as ac
    from core.ui import assertion_map as amap
    monkeypatch.setattr(ac, "ROOT", str(tmp_path))
    text = "输入框显示abc"
    os.makedirs(str(tmp_path), exist_ok=True)
    with open(os.path.join(str(tmp_path), "p.json"), "w", encoding="utf-8") as fh:
        json.dump({"rows": {ac.key(text): {
            "code": 'expect(_field(page, "阈值")).to_have_value("")',
            "kind": "llm", "note": "真机截图：非法输入被置空",
            "evidence": "probe.json#a"}}}, fh, ensure_ascii=False)
    with ac.use("p"):
        code, kind, _note = amap.one(text, step="在「阈值」输入框中输入abc")
    # 缓存行会被 _sanitize 归一成 `_expect_value(..., "")`：关键是它断空值，
    # 不是借主语断出来的 "abc"。
    assert kind == "llm" and '"abc"' not in code and '""' in code


# ------------------------------------------------ ③ 长编号可当真值

def test_long_ascii_identifier_counts_as_value():
    assert at.tokens("页面展示ALI2026110100001") == ["ALI2026110100001"]
    assert at.tokens("页面展示TB20261101001")


def test_long_chinese_phrase_is_not_a_value():
    """含中文的长串（>10 字）是半句描述，不能拿去 to_contain_text（必假失败）。"""
    assert at.tokens("页面展示查询结果反馈明细列表项") == []


# ------------------------------------------------ ④ 批量流程的护栏是「没有模板只留提示」

def test_batch_prelude_only_hints_when_no_template():
    """别的域的单条查询列表页也会写「结果列表页」——没模板时只补一行 TODO，
    不补任何动作（换域误判也只多一行提示，不会点到不存在的按钮）。"""
    single = {"用例标题": "【正向】查看订单结果列表页状态",
              "前置条件": "订单结果列表页已查询成功", "测试步骤": "1、查看第1行"}
    got = np.batch_lines(single, "不存在的项目")
    assert got, "应给出提示行"
    assert not [ln for ln in got if ln.strip() and not ln.strip().startswith("#")]
