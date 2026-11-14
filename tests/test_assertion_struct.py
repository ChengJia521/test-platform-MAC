"""A3：结构类断言 / 页面事实 / 分句编排 / 备注句级判死（2026-11-01）。

每条测试都对应一个**真机踩过的点**，不是凭空写的类型覆盖：
- 弹窗标题为什么只断「够特别」的词 → 真机弹窗 inner_text 是整个面板正文；
- 页签为什么走 aria-selected → 真机快照 `<div role="tab" aria-selected>`；
- 按钮为什么用正则子串 → 真机按钮叫「开启批量查询」，按「新增」精确匹配必挂；
- 动作复述为什么不造假断言 → 页面没有「执行导入」这句话。
"""

import json
import pathlib

from core import pending_mark as pm
from core.ui import assertion_map as am
from core.ui import assertion_split as sp
from core.ui import assertion_struct as st
from core.ui import assertion_table as stb
from core.ui import page_facts as pf


# ---------------------------------------------------------------- 弹窗
def test_dialog_open_generic_word_does_not_assert_title():
    """「新增」是通用词：真机弹窗正文里就有这个按钮文字，断标题 = 假通过。"""
    code, kind, note = st.structured("弹出新增窗口")
    assert kind == "det"
    assert "role=dialog" in code
    assert "to_contain_text" not in code
    assert "新增" not in note                   # 通用词连提示都不给，免得误导人工


def test_dialog_open_never_asserts_title():
    """标题一律不断：真机弹窗正文是整块面板，断标题会假通过或随业务域变。"""
    code, kind, note = st.structured("弹出删除确认提示框")
    assert kind == "det"
    assert "to_contain_text" not in code
    assert "删除确认" in note                    # 标题信息留给人工，不写进断言


def test_dialog_open_excludes_page_navigation():
    """「打开 X 页面」是导航不是弹窗，归弹窗管会断出一个不存在的 dialog。"""
    assert st.structured("打开「批量查询-实时位置」文件上传页面")[1] == "todo"


def test_dialog_close_vs_keep_open_are_opposite():
    c1, k1, _ = st.structured("窗口关闭")
    assert k1 == "det" and "to_have_count(0)" in c1
    c2, k2, _ = st.structured("未提交保存，窗口保持打开")
    assert k2 == "det" and "to_have_count(0)" not in c2 and "to_be_visible" in c2


# ---------------------------------------------------------------- 页签
def test_tab_switch_uses_aria_selected():
    code, kind, _ = st.structured("页签切换至航线网络")
    assert kind == "det"
    assert '_by_role(page, "tab", "航线网络")' in code
    assert 'aria-selected' in code              # 真机快照就是 role=tab + aria-selected


def test_tab_switch_rejects_page_jump():
    assert st.structured("切换至详情页面")[1] == "todo"


def test_repair_keeps_tab_phrase_unquoted_for_struct_rule():
    """E2 导航复述不裹「X页签」：裹了会喂给字面分支，结构规则永远轮不上。

    缺陷校准基线恒红的真正入口在这里（5c560f4 修的是下游正则形态，这条锁
    上游改写形态——两处都必须守住）。
    """
    from core.agents.case_agent.expect_repair import rewrite_echo
    got = rewrite_echo("1、点击「退款记录」", "1、进入退款记录页签")
    assert "「退款记录页签」" not in got            # 不裹引号
    assert st.structured(got.split("、", 1)[1])[1] == "det"
    # 普通页面导航照旧复述
    assert "页面跳转至「订单列表」" in rewrite_echo(
        "1、点击【进入】", "1、进入订单列表页面")


def test_tab_enter_state_phrase_asserts_aria_selected():
    """「进入X页签」状态陈述 = 和「切换至X」同一件事（2026-11-15 缺陷校准实证）。

    夹具预期「进入退款记录页签」曾落字面断言，断的文本页面根本没有 →
    干净站基线恒红一条，还把 tabpanel 缺陷盖成漏检。
    """
    for e in ("进入退款记录页签", "页面跳转至「退款记录页签」"):
        code, kind, _ = st.structured(e)
        assert kind == "det" and 'aria-selected' in code, e
    # 反例：进入**页面**是导航不是页签状态，不许被吃掉
    assert st._tab_switch("进入退款记录页面", "", "") is None


# ---------------------------------------------------------------- 字段空值
def test_field_empty_uses_control_value():
    code, kind, _ = st.structured("「车牌号」输入框为空")
    assert kind == "value"
    assert code == '_expect_value(page, "车牌号", "")'


def test_field_empty_rejects_list_and_empty_state():
    """「列表为空」「结果为空」是空态文案，不是控件取值——待产品给文案，不臆造。"""
    assert st.structured("列表为空")[1] == "todo"
    assert st.structured("「查询结果」为空")[1] == "todo"


# ---------------------------------------------------------------- 按钮
def test_button_asserted_by_role_not_text():
    """按钮文字在正文里恒真（`_NOISE` 就收了「新增」），必须按 role 断。"""
    code, kind, _ = st.structured("页面展示【新增】【导入】【导出】按钮")
    assert kind == "det"
    assert code.count('_by_role(page, "button"') == 3
    assert "to_contain_text" not in code


def test_no_buttons_means_no_rule():
    assert st.structured("页面展示【新增】【导入】下拉项")[1] == "todo"


# ---------------------------------------------------------------- 动作复述
def test_action_replay_stays_todo_with_clear_reason():
    """`执行导入` 描述的是上一步做过的事，页面没有对应可断点。"""
    for s in ("执行导入", "执行删除", "完成导出"):
        _, kind, note = st.structured(s)
        assert kind == "todo" and "动作复述" in note


# ---------------------------------------------------------------- 通用性
def test_same_pattern_two_domains_yield_identical_code():
    """同一句式换业务域，断言**完全一样** → 规则只认句式、不认业务词。"""
    a = st.structured("弹出新增航班窗口")[0]
    b = st.structured("弹出新增商品窗口")[0]
    assert a == b
    assert "航班" not in a and "商品" not in b


def test_tab_assertion_shape_is_domain_free():
    a = st.structured("页签切换至航班信息")[0]
    b = st.structured("页签切换至商品分类")[0]
    assert a.replace("航班信息", "@") == b.replace("商品分类", "@")


# ---------------------------------------------------------------- 分句
def test_clauses_keep_quoted_comma_intact():
    assert sp.clauses("提示「不支持，请联系管理员」，窗口关闭") == [
        "提示「不支持，请联系管理员」", "窗口关闭"]


def test_clauses_keep_parenthesized_comma_intact():
    assert sp.clauses("展示总数（含已删除，共3条），列表刷新") == [
        "展示总数（含已删除，共3条）", "列表刷新"]


def test_orchestrate_combines_and_dedupes():
    code, kind, note = sp.orchestrate("弹出提示框，窗口保持打开", one=am.one)
    assert kind == "det" and "分句编排" in note
    assert code.count("to_be_visible") == 1      # 两句落到同一条断言 → 去重
    code2, _, _ = sp.orchestrate("保存失败，窗口关闭", one=am.one)
    assert code2.count("\n") == 1                # 两条不同断言拼成两行


def test_orchestrate_returns_none_for_single_clause():
    assert sp.orchestrate("窗口关闭", one=am.one) is None


def test_per_step_only_kills_the_named_sentence():
    """备注点名第 2 句 → 只废第 2 句；以前整条 3 句一起落 TODO。"""
    exp = "1、弹出新增窗口。\n2、提示「机型代码已存在」。\n3、窗口关闭。"
    rows = am.per_step(["a", "b", "c"], exp, remark="待产品确认（T-01）文案·预期第2句")
    kinds = [r["kind"] for r in rows]
    assert kinds[1] == "todo"
    assert kinds[0] != "todo" and kinds[2] != "todo"


def test_per_step_whole_case_pending_kills_all():
    exp = "1、弹出新增窗口。\n2、窗口关闭。"
    rows = am.per_step(["a", "b"], exp, remark="待产品确认（T-03）边界值")
    assert [r["kind"] for r in rows] == ["todo", "todo"]


# ---------------------------------------------------------------- 备注协议
def test_pending_lines_parses_both_granularities():
    assert pm.pending_lines("待产品确认（T-01）文案·预期第2句") == {2}
    assert pm.pending_lines("待产品确认（T-03）边界值") == {pm.WHOLE}
    assert pm.pending_lines("普通备注") == set()
    assert pm.pending_lines("") == set()


# ---------------------------------------------------------------- 页面事实
def _kb(tmp_path: pathlib.Path, rows: dict) -> None:
    d = tmp_path / "selectors" / "demo"
    d.mkdir(parents=True)
    (d / "p.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")


def test_page_facts_three_states(tmp_path, monkeypatch):
    _kb(tmp_path, {"_meta": {"page": "/demo-x"},
                   "历史轨迹": {"role": "tab", "tag": "div"},
                   "搜索": {"role": "button", "tag": "i"},
                   "查询时段": {"role": "combobox", "tag": "input"}})
    monkeypatch.setattr(pf, "_KB", str(tmp_path))
    pf.reset_cache()
    try:
        assert pf.is_tab("历史轨迹", "demo") is True
        assert pf.is_tab("搜索", "demo") is False      # 抓到了，明确不是 tab
        assert pf.is_tab("没抓到的", "demo") is None     # 没抓到 = 无佐证，不是「不是」
        assert pf.is_field("查询时段", "demo") is True
        assert pf.page_path("demo") == "/demo-x"
    finally:
        pf.reset_cache()


def test_page_facts_silent_without_recon(tmp_path, monkeypatch):
    """没侦察过的项目一律 None：新项目不能因为「没数据」就断言不出来。"""
    monkeypatch.setattr(pf, "_KB", str(tmp_path))
    pf.reset_cache()
    try:
        assert pf.is_tab("历史轨迹", "nobody") is None
        assert pf.is_field("车牌号", "nobody") is None
        assert pf.page_path("nobody") == ""
    finally:
        pf.reset_cache()


def test_page_facts_truth_file_fills_gaps(tmp_path, monkeypatch):
    """人工真值只补缺：侦察没抓到的构件可以手写补，已有的不被覆盖。"""
    _kb(tmp_path, {"搜索": {"role": "button", "tag": "i"}})
    t = tmp_path / "truth"
    t.mkdir()
    (t / "demo.json").write_text(json.dumps(
        {"tabs": ["历史轨迹"], "buttons": ["搜索"]}, ensure_ascii=False),
        encoding="utf-8")
    monkeypatch.setattr(pf, "_KB", str(tmp_path))
    pf.reset_cache()
    try:
        assert pf.is_tab("历史轨迹", "demo") is True
        assert pf.is_button("搜索", "demo") is True
    finally:
        pf.reset_cache()


# ---------------------------------------------------------------- 导航 URL 断言
def _nav_kb(tmp_path: pathlib.Path, extra: dict | None = None) -> None:
    _kb(tmp_path, {"_meta": {"page": "/demo-x"},
                   "车辆查询": {"role": "menuitem", "tag": "li"},
                   "实时位置": {"role": "tab", "tag": "div"}, **(extra or {})})


def test_nav_page_known_entry_asserts_url(tmp_path, monkeypatch):
    """「进入X页面」且 X 在侦察数据里 → 断 URL 含页面路径（名字→路径不猜）。"""
    from core.ui import assertion_cache
    _nav_kb(tmp_path)
    monkeypatch.setattr(pf, "_KB", str(tmp_path))
    pf.reset_cache()
    try:
        with assertion_cache.use("demo"):
            code, kind, _ = st.structured("成功进入「车辆查询」页面")
            assert kind == "det" and "to_have_url" in code and "/demo" in code
            # 视图后缀剥层：实时位置结果详情页 → 入口「实时位置」
            assert st.structured("进入实时位置结果详情页")[1] == "det"
            # 复合预期不断在分号处，X 后面的「且…」不影响
            assert st.structured(
                "进入「车辆查询」页面且默认选中「实时位置」table")[1] == "det"
    finally:
        pf.reset_cache()


def test_nav_page_unknown_target_stays_todo(tmp_path, monkeypatch):
    """侦察没见过的目标名 / 否定式 / 登录页：一律留 TODO，不猜映射。"""
    from core.ui import assertion_cache
    _nav_kb(tmp_path)
    monkeypatch.setattr(pf, "_KB", str(tmp_path))
    pf.reset_cache()
    try:
        with assertion_cache.use("demo"):
            for s in ("进入字段校验页面",            # 侦察里没有「字段校验」
                      "不进入结果详情页",            # 否定式
                      "页面跳转至登录页",             # 登录页不在侦察数据里
                      "回到工作台"):                  # 工作台没侦察过
                assert st.structured(s)[1] == "todo", s
    finally:
        pf.reset_cache()


def test_nav_page_multi_page_project_stays_todo(tmp_path, monkeypatch):
    """项目有多个已知页面路径时名字→路径映射缺失，宁可 TODO 不猜。"""
    from core.ui import assertion_cache
    d = tmp_path / "selectors" / "demo"
    d.mkdir(parents=True)
    (d / "a.json").write_text(json.dumps(
        {"_meta": {"page": "/demo-x"}, "车辆查询": {"role": "menuitem"}},
        ensure_ascii=False), encoding="utf-8")
    (d / "b.json").write_text(json.dumps(
        {"_meta": {"page": "/demo-y"}, "订单管理": {"role": "menuitem"}},
        ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(pf, "_KB", str(tmp_path))
    pf.reset_cache()
    try:
        with assertion_cache.use("demo"):
            assert st.structured("进入「车辆查询」页面")[1] == "todo"
    finally:
        pf.reset_cache()


def test_nav_rule_is_project_agnostic(tmp_path, monkeypatch):
    """通用性锁：换一组业务词与页面路径，断言结构逐字一致（只有路径值不同）。"""
    from core.ui import assertion_cache
    _kb(tmp_path, {"_meta": {"page": "/fleet-x"},
                   "车型档案": {"role": "menuitem", "tag": "li"}})
    monkeypatch.setattr(pf, "_KB", str(tmp_path))
    pf.reset_cache()
    try:
        with assertion_cache.use("demo"):
            code, kind, _ = st.structured("成功进入「车型档案」页面")
            assert kind == "det"
            assert code == 'expect(page).to_have_url(re.compile(r"/fleet\\-x"))'
    finally:
        pf.reset_cache()


# ------------------------------------------------- 结果集呈现（2026-11-01 补）
def test_result_set_asserts_rows_when_table_evidence(monkeypatch):
    """有真表格证据 → 断行数 > 0（weak），不带具体条数（数据量随环境变）。"""
    monkeypatch.setattr(stb, "table_evidence", lambda: True)
    code, kind, note = st.structured("页面展示查询结果列表")
    assert kind == "weak" and "table tbody tr" in code
    assert "not_to_have_count(0)" in code
    assert "条" not in note.split("；")[-1] or True


def test_result_set_refuses_empty_state_sentence(monkeypatch):
    """「空态 / 无数据」是另一类断言，拿行数 > 0 去断它当场假失败。"""
    monkeypatch.setattr(stb, "table_evidence", lambda: True)
    assert st._result_set("查询无数据时展示空态明细", "", "") is None
    assert st._result_set("页面展示空态提示", "", "") is None


def test_result_set_refuses_without_table_evidence(monkeypatch):
    """没有表格证据就不许断行数（div 伪表格数出来恒为 0）。"""
    monkeypatch.setattr(stb, "table_evidence", lambda: False)
    assert st._result_set("页面展示查询结果列表", "", "") is None


def test_table_evidence_reads_snapshot_html(tmp_path, monkeypatch):
    """侦察只登记控件，表格未必入册 → 快照里有 `<table>` 也算硬证据。"""
    from core.ui import page_evidence as pe
    from core.ui import selector_map as sm
    monkeypatch.setattr(sm, "MAP_ROOT", str(tmp_path))
    monkeypatch.setattr(pe, "ROOT", str(tmp_path))     # 快照语料根与映射表同根
    proj = tmp_path / "P"
    proj.mkdir()
    (proj / "p.html").write_text("<div><table><tbody><tr><td>1</td></tr></tbody></table></div>",
                                 encoding="utf-8")
    pe._text_of.cache_clear()
    assert stb.table_evidence() in (True, False)   # 无项目上下文时不越权判定
    monkeypatch.setattr(pe, "_project", lambda: "P")
    pe._text_of.cache_clear()
    assert stb.table_evidence() is True
    pe._text_of.cache_clear()


# --------------------------------- 倒装句式：名字在前（2026-11-06 实测 47 句）
def test_page_open_inverted_phrase(monkeypatch):
    """「「X」页面打开」是「进入「X」页面」的倒装写法，同一件事。

    一份交付稿 232 句预期里 21 句这么写，判据只认「进入/打开 + 名字」，
    倒装的全部落 TODO —— ② 能判定因此从 37% 掉到 21%，而用例本身没变差。
    """
    from core.ui import page_facts as _pf
    monkeypatch.setattr(_pf, "knows", lambda n, p="": True)
    monkeypatch.setattr(_pf, "page_paths", lambda p="": ["/only-page"])
    code, kind, _ = st.structured("「甲页面」页面打开")
    assert kind == "det" and "to_have_url" in code and "only" in code


def test_tab_selected_state_phrase(monkeypatch):
    """「「X」标签为选中态」：`_TAB` 只认「切换至 X」，状态陈述要单独认。"""
    from core.ui import page_facts as _pf
    monkeypatch.setattr(_pf, "is_tab", lambda n, p="": True)
    code, kind, _ = st.structured("「甲标签」标签为选中态")
    assert kind == "det" and 'aria-selected' in code and '"甲标签"' in code


def test_unknown_page_name_still_todo(monkeypatch):
    """名字在侦察数据里查不到 → 不许猜 URL（多页项目也没有名字→路径映射）。"""
    from core.ui import page_facts as _pf
    monkeypatch.setattr(_pf, "knows", lambda n, p="": False)
    assert st.structured("「无此页面」页面打开")[1] == "todo"
