"""`core/generator/page_fields` 与 `tools_fields.page_fields` 的回归。

守的是四件事：
1. **只吐字段**——按钮/页签/分页混进来，模型会把按钮当字段写；
2. **字段名不被剥坏**——「查询时段」的「查询」是名字的一部分，不是提示语；
3. **规格只补缺口**——占位符与字段名重复时丢掉，带区间时留下；
4. **没侦察就退化成空**——不许抛异常、不许挡生成，这是通用性的底线。
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.generator import page_fields as pf          # noqa: E402
from core.ui import selector_map as sm               # noqa: E402

TABLE = {
    # 无 label，name 是 recon 拿 placeholder 兜的 → 名字要剥成「车牌号」
    "请输入车牌号": {"role": "textbox", "name": "请输入车牌号",
                "placeholder": "请输入车牌号", "count": 1},
    # 有真 label，「查询」是名字的一部分，不能剥
    "*查询时段": {"role": "combobox", "name": "*查询时段", "label": "*查询时段",
              "placeholder": "开始时间", "count": 1, "context": "历史轨迹"},
    # 占位符带区间 → 这是 PRD 常漏、页面写了的边界，必须留下
    "停车时长阈值(分钟)": {"role": "textbox", "name": "停车时长阈值(分钟)",
                     "label": "停车时长阈值(分钟)",
                     "placeholder": "请输入5-10000内的正整数",
                     "count": 1, "context": "历史轨迹"},
    # 非字段：一条都不许出现在清单里
    "查询": {"role": "button", "name": "查询", "count": 1, "context": "历史轨迹"},
    "历史轨迹": {"role": "tab", "name": "历史轨迹", "count": 1},
    "上一页": {"role": "listitem", "name": "上一页", "count": 1},
    "收起菜单": {"role": "menuitem", "name": "收起菜单", "count": 1},
}


@pytest.fixture
def maproot(tmp_path, monkeypatch):
    """把侦察表根目录指到临时目录，按项目名各造一份。"""
    root = str(tmp_path / "selectors")
    monkeypatch.setattr(sm, "MAP_ROOT", root)
    groups = [{"context": "历史轨迹", "label": "历史轨迹", "count": 3}]
    sm.save_page("甲项目", "/demo", TABLE, url="http://x/demo", groups=groups)
    sm.save_page("乙项目", "/other", {
        "阈值": {"role": "spinbutton", "name": "阈值", "label": "阈值",
               "placeholder": "1-100", "count": 1}}, url="http://x/other")
    return root


def _names(table=TABLE):
    return [r["name"] for r in pf._fields_of(table)]


# ---------------------------------------------------------------- 字段过滤
def test_only_form_fields_are_kept():
    names = _names()
    assert names == ["车牌号", "查询时段", "停车时长阈值(分钟)"]
    for junk in ("查询", "历史轨迹", "上一页", "收起菜单"):
        assert junk not in names


def test_required_flag_comes_from_leading_star():
    rows = {r["name"]: r for r in pf._fields_of(TABLE)}
    assert rows["查询时段"]["required"] is True
    assert rows["车牌号"]["required"] is False


def test_field_name_is_not_over_stripped():
    """「查询时段」剥成「时段」会让所有用例写错字段名。"""
    rows = {r["name"]: r for r in pf._fields_of(TABLE)}
    assert "查询时段" in rows and "时段" not in rows


def test_pagination_controls_are_not_fields():
    """列表底部的 `20条/页`、`页` 是分页控件，recon 当成了下拉/文本。

    混进字段清单，模型就会写出「对 20条/页 输入非法值」这种用例
    （2026-11-16 真机 -257 稿里确有此类噪音）。
    """
    table = {
        "20条/页": {"role": "combobox", "name": "20条/页", "count": 1},
        "页": {"role": "textbox", "name": "页", "count": 1},
        "共 13 条": {"role": "textbox", "name": "共 13 条", "count": 1},
        "页面名称": {"role": "textbox", "name": "页面名称", "label": "页面名称"},
    }
    assert _names(table) == ["页面名称"]


def test_placeholder_hint_keeps_spec_drops_echo():
    rows = {r["name"]: r for r in pf._fields_of(TABLE)}
    assert rows["停车时长阈值(分钟)"]["hint"] == "请输入5-10000内的正整数"
    assert "hint" not in rows["车牌号"]          # 与字段名重复，无信息量


def test_dom_constraints_reach_the_field_row():
    """recon 采到的 maxlength / min+max 必须进字段行。

    2026-11-17 实测：项目快照里有 maxlength 50 条、min/max 各 43 条，但生成侧
    一条没读，稿子里 37 条边界用例只能写「长度上限待真机确认」。
    """
    table = {
        "企业名称": {"role": "textbox", "name": "企业名称", "label": "企业名称",
                 "count": 1, "maxlength": "100"},
        "搜索半径": {"role": "spinbutton", "name": "搜索半径", "label": "搜索半径",
                 "count": 1, "min": "1", "max": "50"},
        "半个范围": {"role": "spinbutton", "name": "半个范围", "label": "半个范围",
                 "count": 1, "min": "0"},
        "已标注必填": {"role": "textbox", "name": "已标注必填", "label": "已标注必填",
                  "count": 1, "required": "1"},
        "脏值长度": {"role": "textbox", "name": "脏值长度", "label": "脏值长度",
                 "count": 1, "maxlength": "any"},
    }
    rows = {r["name"]: r for r in pf._fields_of(table)}
    assert rows["企业名称"]["maxlen"] == 100
    assert rows["搜索半径"]["range"] == (1, 50)
    assert "range" not in rows["半个范围"]           # 单边不记，写了就是编规则
    assert rows["已标注必填"]["required"] is True     # recon 记了 required 属性
    assert "maxlen" not in rows["脏值长度"]
    text = pf.render([rows["企业名称"], rows["搜索半径"]])
    assert "长度≤100" in text and "取值范围1~50" in text


def test_same_name_same_context_is_deduped():
    table = {"a": {"role": "textbox", "name": "备注", "label": "备注", "count": 1},
             "b": {"role": "textbox", "name": "备注", "label": "备注", "count": 1}}
    assert len(pf._fields_of(table)) == 1


# ---------------------------------------------------------------- 匹配与预算
def test_page_and_context_matching(maproot):
    whole = pf.summary("甲项目")
    assert whole["ok"] and whole["count"] == 3
    by_page = pf.summary("甲项目", "demo")
    assert by_page["count"] == 3
    # 命中页签 → 只留该页签字段 + 不带上下文的公共字段
    by_ctx = pf.summary("甲项目", "历史轨迹")
    assert by_ctx["count"] == 3 and by_ctx["contexts"] == ["历史轨迹"]
    assert pf.summary("甲项目", "查无此页")["ok"] is False


def test_page_matched_by_menu_name(maproot):
    """模型/PRD 说的是菜单名，映射表存的是 URL 路径——两者靠菜单项自身的 href 对应。

    2026-11-15 实测：`page_fields(项目, "社会主体管理")` 返回 ok=false 可用页面
    只有路径，模型于是拿不到任何字段，把整页规格全标【待确认】。
    """
    sm.save_page("丙项目", "/system/subject", {
        "主体名称": {"role": "textbox", "name": "主体名称", "label": "主体名称",
                 "count": 1},
        # 菜单项自己指回本页：名字与路径的对应关系是页面写的，不是词表
        "社会主体管理": {"role": "menuitem", "name": "社会主体管理",
                   "href": "/system/subject", "count": 1},
        "别的菜单": {"role": "menuitem", "name": "别的菜单",
                 "href": "/system/other", "count": 1}}, url="http://x/system/subject")
    by_menu = pf.summary("丙项目", "社会主体管理")
    assert by_menu["ok"] and by_menu["pages"] == ["/system/subject"]
    assert "主体名称" in by_menu["text"]
    assert pf.summary("丙项目", "/system/subject")["count"] == 1   # 老口径不变
    # 别的页面地址不得被「名字像」拉进来
    assert pf.summary("丙项目", "别的菜单")["ok"] is False


def test_context_exact_match_wins_over_substring(maproot):
    """「查询面板」不能把「开启批量查询面板」也拉进来。"""
    sm.save_page("甲项目", "/demo2", {
        "车牌": {"role": "textbox", "name": "车牌", "label": "车牌", "count": 1},
        "结束时间": {"role": "combobox", "name": "结束时间", "label": "结束时间",
                 "count": 1, "context": "查询面板"},
        "开始校验": {"role": "button", "name": "开始校验", "count": 1,
                 "context": "查询面板"}}, url="http://x/demo2",
        groups=[{"context": "查询面板", "label": "查询面板", "count": 1},
                {"context": "开启批量查询面板", "label": "开启批量查询面板",
                 "count": 1}])
    out = pf.summary("甲项目", "查询面板")
    assert out["ok"] and out["contexts"] == ["查询面板"]
    assert "结束时间" in out["text"]


def test_budget_caps_rows_and_chars(monkeypatch):
    monkeypatch.setattr(pf, "MAX_ROWS", 5)
    rows = [{"name": f"字段{i}", "kind": "文本"} for i in range(40)]
    kept, dropped = pf._cap(rows)
    assert len(kept) == 5 and dropped == 35
    monkeypatch.setattr(pf, "MAX_CHARS", 40)
    kept2, dropped2 = pf._cap(rows)
    assert len(kept2) < 5 and dropped2 > 35


def test_dropped_rows_are_reported_not_silent(maproot, monkeypatch):
    monkeypatch.setattr(pf, "MAX_ROWS", 2)
    out = pf.summary("甲项目")
    assert out["count"] == 2 and out["dropped"] == 1
    assert "超出体积上限" in out["hint"]


def test_single_page_has_no_page_header(maproot):
    out = pf.summary("甲项目")
    assert not out["text"].startswith("【")


def test_multi_page_output_is_grouped_by_page(maproot):
    """多页面平铺会让模型把 A 页字段写进 B 页用例——必须带页头分组。"""
    sm.save_page("甲项目", "/demo2", {
        "阈值": {"role": "spinbutton", "name": "阈值", "label": "阈值",
               "placeholder": "1-100", "count": 1}}, url="http://x/demo2")
    out = pf.summary("甲项目")
    assert "【/demo】" in out["text"] and "【/demo2】" in out["text"]
    assert "只用与本模块页面名一致" in out["hint"]
    # 单页筛选后页头消失，回到紧凑格式
    assert not pf.summary("甲项目", "demo2")["text"].startswith("【")


# ---------------------------------------------------------------- 降级与隔离
def test_no_recon_degrades_to_empty(maproot):
    out = pf.summary("没侦察过的项目")
    assert out["ok"] is False and out["text"] == "" and out["count"] == 0
    assert "按需求文档原文" in out["hint"]


def test_blank_project_returns_empty(maproot):
    out = pf.summary("")
    assert out["ok"] is False and out["project"] == ""


def test_projects_do_not_leak(maproot):
    """甲项目的字段绝不能出现在乙项目的清单里。"""
    other = pf.summary("乙项目")
    assert other["ok"] and "阈值" in other["text"]
    assert "车牌号" not in other["text"] and "历史轨迹" not in other["text"]


def test_expired_recon_is_flagged(maproot):
    """有效期是 7 天：老表要提示「可能已改版」，但不能因此不给字段。"""
    import json
    path = sm.map_file("甲项目", "/demo")
    raw = sm.read_json(path)
    raw["_meta"]["recon_at"] = "2020-01-01 00:00:00"   # 绕开 save_page 自动刷时间
    with open(path, "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False)
    out = pf.summary("甲项目")
    assert "已过期" in out["note"] and out["count"] == 3


# ---------------------------------------------------------------- 工具层
def test_tool_returns_degraded_json_without_context(maproot):
    from core.agents.case_agent import tools_fields as tf
    import json
    payload = json.loads(tf.page_fields.invoke({"page": ""}))
    assert payload["ok"] is False          # 未登记项目 → 空清单，不抛
    assert "按需求文档原文" in payload["hint"]


def test_tool_is_registered():
    from core.agents.case_agent import graph, tools
    assert tools.page_fields is not None
    names = [t.name for t in graph.TOOLS]
    assert "page_fields" in names


def test_prompt_mentions_page_fields_guidance(real_projects):
    from core.agents.case_agent.prompt import SYSTEM_PROMPT
    assert "page_fields" in SYSTEM_PROMPT
    # 冲突时以文档为准这条不能少，否则模型会拿界面覆盖需求口径
    assert "以文档为准" in SYSTEM_PROMPT


# ---------------------------------------------------------------- 真实素材
_REAL = "商用大数据"


@pytest.mark.skipif(not os.path.isdir(os.path.join(sm.MAP_ROOT, _REAL)),
                    reason="本机没有该项目侦察数据")
def test_real_recon_stays_within_budget():
    """真实侦察表 64 条 → 字段清单必须裁到 15 条 / 400 字符以内。"""
    out = pf.summary(_REAL)
    assert out["ok"] is True
    assert out["count"] <= 15, out["text"]
    assert out["chars"] <= 400, out["chars"]
    assert "|" in out["text"]
