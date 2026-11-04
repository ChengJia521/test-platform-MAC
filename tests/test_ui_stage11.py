"""阶段11（2026-10-29 晚）：A 组行级断言 6 条 + B 组定位收窄 2 条。

A 组真机结论（scripts/probe_stage10_rows.py / probe_stage10b_rows.py）：
- 「未通过列表没有这一行」不是造数缺行 —— `各数据异常.xlsx` 17 行全在，
  但弹窗**分页每页 6 行**，目标行在页 2/3；
- 文档措辞 ≠ 产品文案（「开始时间在6个月之前」→「查询时段回溯超180天」等 6 条全对不上）；
- 目标行车牌若与某个合法行重复，产品**按车牌去重**把整行丢掉（未通过 0 条）。

B 组：52 的 get_by_text 命中 3 个同文本节点（strict violation）；84 查的车
云F07017D 近 24H 无轨迹，页面上没有「轨迹点数量」→ 换 云F03786D。

这里只锁「纯函数 + 生成物形态」，真机证据在 data/projects/商用大数据/data/probe_*.json。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest                                                    # noqa: E402

from core.ui import action_map_visual as amv                      # noqa: E402
from core.ui import assertion_map as am                           # noqa: E402
from core.ui import data_files as df                              # noqa: E402
from core.ui import locator_assert as las                        # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT = "商用大数据"
DATA = os.path.join(ROOT, "data", "projects", PROJECT, "data")

# 文档措辞 → 产品文案（probe_stage10b.json 逐条取证）
ALIAS_CASES = [
    ("开始时间在6个月之前", "查询时段回溯超180天"),
    ("查询时间跨度>7天", "查询时段跨度大于7天"),
    ("停车时长阈值<5", "阈值需在 5~10000 分钟之间"),
    ("停车时长阈值>10000", "阈值需在 5~10000 分钟之间"),
    ("停车时长阈值非正整数", "阈值非正整数"),
]


@pytest.fixture(autouse=True)
def _real_templates(real_projects):
    """本组用例核对真机归档的模板产物（data/projects/商用大数据/data/），
    而默认夹具把项目区隔离到临时目录，所以这里显式要真实路径（只读）。"""
    return real_projects


def _ns() -> dict:
    """把 ASSERT_HELPERS 字符串 exec 成命名空间（生成脚本里就是这段源码）。"""
    ns: dict = {}
    exec(las.ASSERT_HELPERS, ns)                   # noqa: S102  可信本地源码
    return ns


@pytest.mark.parametrize("doc,product", ALIAS_CASES)
def test_row_cands_maps_doc_wording_to_product(doc, product):
    cands = _ns()["_row_cands"](doc)
    assert product in cands, (doc, cands)


def test_row_cands_keeps_original_first():
    """原话必须排第一：文档与产品一致的场景（车牌号为空）零成本命中。"""
    cands = _ns()["_row_cands"]("车牌号为空")
    assert cands[0] == "车牌号为空"
    assert "车牌号不能为空" in cands


def test_row_cands_unknown_reason_only_original():
    """没取过证的措辞不许瞎猜 —— 只返回原话，失败时人工补证据。"""
    assert _ns()["_row_cands"]("某某未取证的原因") == ["某某未取证的原因"]


def test_row_cands_empty_and_blank_reason():
    assert _ns()["_row_cands"]("") == []
    assert _ns()["_row_cands"](None) == []


def test_row_cands_dedup():
    """「阈值非正整数」不在别名表里带前缀时不该出现重复项。"""
    cands = _ns()["_row_cands"]("阈值需在 5~10000 分钟之间")
    assert len(cands) == len(set(cands))


def test_expect_row_accepts_also_param():
    """阈值两条产品文案相同，靠值锚点（4分钟 / 10001分钟）区分 → 签名必须带 also。"""
    src = las.ASSERT_HELPERS
    assert "def _expect_row(page, reason, row_no: int = 0, also: str = \"\")" in src
    assert 'str(also).split("|")' in src


def test_assertion_map_threshold_row_adds_anchor():
    """预期「停车时长阈值（分钟）显示4，校验失败原因「停车时长阈值<5」」→ also="4分钟"。"""
    exp = ("该行行号为9，停车时长阈值（分钟）显示4，"
           "校验失败原因「停车时长阈值<5」")
    code, kind, note = am._deterministic(exp, module="批量查询-历史轨迹")
    assert kind == "det", (code, kind)
    assert 'also="4分钟"' in code, code
    assert "停车时长阈值<5" in code


def test_assertion_map_non_threshold_row_has_no_anchor():
    exp = "该行行号为5，结束时间显示为空，校验失败原因「结束时间为空」"
    code, kind, _ = am._deterministic(exp, module="批量查询-历史轨迹")
    assert kind == "det"
    assert "also=" not in code, code


# ------------------------------------------------------------ 地图断言（52 步骤 8）
def test_map_box_uses_visible_selector():
    """页面无 canvas（瓦片是 img），`locator("canvas").first` 实测 element(s) not found。"""
    assert ":visible" in amv._MAP_SEL
    assert "tianditu-map" in amv._MAP_SEL
    # 生成物是一段缩进 4 的函数体：套一层 def 才能验语法（含转义后的引号）
    import ast
    body = "\n".join("    " + ln for ln in amv._MAP_BOX.splitlines())
    ast.parse("def _t(page):\n" + body)


def test_map_box_keeps_empty_state_fallback():
    assert "暂无轨迹数据" in amv._MAP_BOX


# ------------------------------------------------------------ 造数挑文件（A 组）
ROW_TPL = [
    ("开始时间在6个月之前", "批量历史轨迹查询模板-开始时间6个月前-异常.xlsx"),
    ("结束时间为空展示失败原因", "批量历史轨迹查询模板-结束时间为空-异常.xlsx"),
    ("查询时间跨度超过7天", "批量历史轨迹查询模板-时间跨度7天-异常.xlsx"),
    ("停车时长阈值小于5", "批量历史轨迹查询模板-阈值小于5-异常.xlsx"),
    ("停车时长阈值大于10000", "批量历史轨迹查询模板-阈值大于10000-异常.xlsx"),
    ("停车时长阈值非正整数", "批量历史轨迹查询模板-阈值非正整数-异常.xlsx"),
]
STEP = "在「批量查询-历史轨迹」页面上传该模板"


@pytest.mark.parametrize("title_key,want", ROW_TPL)
def test_pick_hits_one_case_one_template(title_key, want):
    files = df.scan_files(PROJECT)
    if want not in files:
        pytest.skip("模板未生成（先跑 scripts/make_row_templates.py）")
    rows = {f: df.rows_of(os.path.join(DATA, f)) for f in files}
    mod = df.plan(["批量查询-历史轨迹"], PROJECT)["批量查询-历史轨迹"]["files"]
    got = df.pick(mod, "【异常】模板" + title_key + "展示失败原因", rows,
                  "批量查询-历史轨迹", step=STEP, extra=files)
    assert got == want, got


@pytest.mark.parametrize("title", [
    "【异常】模板结束时间等于开始时间展示失败原因",
    "【异常】模板结束时间早于开始时间展示失败原因",
])
def test_pick_not_stolen_by_month_template(title):
    """67/68 都含「开始时间」，曾被「开始时间6个月前」模板抢走（公共子串 4 字达标）。"""
    files = df.scan_files(PROJECT)
    rows = {f: df.rows_of(os.path.join(DATA, f)) for f in files}
    mod = df.plan(["批量查询-历史轨迹"], PROJECT)["批量查询-历史轨迹"]["files"]
    got = df.pick(mod, title, rows, "批量查询-历史轨迹", step=STEP, extra=files)
    assert "6个月前" not in got, got


def test_strict_states_cover_six_scenarios():
    for w in ("个月", "跨度", "非正整数", "小于", "大于"):
        assert w in df._STRICT


def test_row_templates_shape_if_present():
    """模板形状：第 N 行（Excel 行号）是唯一异常行，且目标车牌不与合法行重复。"""
    want = {"批量历史轨迹查询模板-开始时间6个月前-异常.xlsx": 4,
            "批量历史轨迹查询模板-阈值非正整数-异常.xlsx": 11}
    import openpyxl
    for name, row_no in want.items():
        path = os.path.join(DATA, name)
        if not os.path.isfile(path):
            pytest.skip("模板未生成：" + name)
        ws = openpyxl.load_workbook(path, data_only=True).worksheets[0]
        rows = [list(r) for r in ws.iter_rows(min_row=2, values_only=True)]
        assert len(rows) == row_no - 1, (name, len(rows))
        target = rows[-1][0]
        assert all(str(r[0]).strip() != str(target).strip() for r in rows[:-1]), name


# ---- 阶段12（全量 224405 之后的 3 条新红：都是本轮改动自己带出来的）----

ALL_PASS_TPL = "批量实时位置查询模板-全部行校验未通过.xlsx"


def test_scenario_recognizes_weiyutongguo():
    """「未通过」必须进 invalid 词表：模板名与用例措辞共用这个词才能对上号。

    不加的后果（run 20261029-224405 test_45）：模块里 4 个一案一模板全都
    「点名了用例没提的字段」被判冲突，`clean` 为空退回全部候选 → 多候选收敛不了
    → pick 返回空 → 整条用例变 skip（它不是没数据，是**没有全行都不过的数据**）。
    """
    from core.ui.data_files import scenario

    assert scenario(ALL_PASS_TPL) == "invalid"
    assert scenario("【异常】全部行字段校验未通过时【开始查询】置灰") == "invalid"


def test_pick_all_rows_invalid_template():
    """全部行都不过的用例只认这个模板，不能被另 5 个「单行异常」模板抢走。"""
    files = df.scan_files(PROJECT)
    if ALL_PASS_TPL not in files:
        pytest.skip("模板未生成：" + ALL_PASS_TPL)
    rows = {f: df.rows_of(os.path.join(DATA, f)) for f in files}
    mod = df.plan(["批量查询-实时位置"], PROJECT)["批量查询-实时位置"]["files"]
    got = df.pick(mod, "【异常】全部行字段校验未通过时【开始查询】置灰", rows,
                  "批量查询-实时位置", step="在「批量查询-实时位置」上传该模板",
                  extra=files)
    assert got == ALL_PASS_TPL, got


def test_all_rows_invalid_template_shape():
    """形状：6 行**每行都不过**（空车牌/非法车牌/位数不足/颜色空/颜色非中文/颜色非法）。

    只有 1 行异常时【开始查询】本来就该可点，用它验「全部未通过→置灰」是假绿。
    """
    path = os.path.join(DATA, ALL_PASS_TPL)
    if not os.path.isfile(path):
        pytest.skip("模板未生成：" + ALL_PASS_TPL)
    import openpyxl

    ws = openpyxl.load_workbook(path, data_only=True).worksheets[0]
    rows = [list(r) for r in ws.iter_rows(min_row=2, values_only=True)]
    assert len(rows) == 6, len(rows)
    legal_color = ("黄色", "蓝色", "黄绿色")
    for plate, color in rows:
        bad = (not str(plate or "").strip() or len(str(plate).strip()) != 7
               or not str(plate).startswith("云")
               or str(color or "").strip() not in legal_color)
        assert bad, (plate, color)          # 每行都必须是不合法的那一类


def test_skip_if_done_waits_query_then_clicks():
    """【查看结果】闸门两件事：结果是**等按钮可用**，不是「找不到就报错」。

    run 20261029-224405 test_54 截图停在「数据结果查询中，请稍后...」，按钮
    disabled，`_ready()` 判禁用态直接抛 → 报「找不到可点击的查看结果」。
    """
    from core.ui import locator_try as lt

    body = lt.TRY_HELPERS
    assert "is_enabled()" in body and "_result_list_up" in body
    assert "120" in body                       # 最多等 120 秒
    # 等待必须在开定位预算之前，否则等待吃掉预算、后面每一步只剩 0ms
    from core.ui import locator_click as lc
    src = open(lc.__file__, encoding="utf-8").read()
    wait_at = src.index("_skip_if_done(page, name)")
    begin_at = src.index("    _loc_budget_begin()", wait_at)
    assert wait_at < begin_at


def test_select_label_not_polluted_by_value():
    """「选择」前的字段名不许把**值**吃进来。

    run 20261029-231129 test_07：「输入车牌号云F07017D，选择车牌颜色蓝色」被翻成
    `_select_value(page, "入车牌号云F07017D", "蓝色")` → 侦察表查不到该字段 →
    整条用例 skip（不是缺数据，是翻译把前半句的输入当成了字段名）。
    """
    from core.ui.field_patterns import translate_field

    at, code, _tail = translate_field("输入车牌号云F07017D，选择车牌颜色蓝色")
    assert '_select_value(page, "车牌颜色", "蓝色")' in code, code
    assert at == 14                      # 前半句「输入车牌号云F07017D」留给上层继续翻
    # 正常写法不能被误伤
    assert '_select_value(page, "车牌颜色", "蓝色")' in \
        translate_field("「车牌颜色」下拉框选择蓝色")[1]
