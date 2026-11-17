"""改造后的「跑对」能力测试：断言转写、静态审计、步骤模块化、失败现场。

对应 2026-10-27 的 7 条执行约束（等待/语义定位/超时与现场/独立断言/干扰项/
步骤模块化/可独立运行），每条都要有可机判的证据，不能只写在文档里。
"""

from __future__ import annotations

import ast
import re

import pytest

from core.ui import assertion_map as am
from core.ui import step_guard as guard
from core.ui.script_generator import generate


# ------------------------------------------------------------------ 断言转写
def test_tokens_skip_element_names_and_pick_values():
    """「车牌号」显示陕YH0009 → 真值取 陕YH0009，字段名不能拿来断言（恒真）。"""
    text = "「车牌号」显示陕YH0009，「车牌颜色」显示蓝色"
    toks = am.tokens(text)
    assert "陕YH0009" in toks
    assert "车牌号" not in toks


def test_tokens_reject_ui_verbs():
    """「查询」「返回」这类动作词做 to_contain_text 恒为真，必须丢掉。"""
    assert "查询" not in am.tokens("点击查询后展示结果")
    assert am.tokens("查询") == []


def test_expected_negative_and_url_and_todo():
    """三类模板：否定期 / 登录页 URL / 无法转写留 TODO。

    2026-10-29 起「「X」table为选中态」不再落 TODO：真机快照里页签是
    role="tab" + aria-selected，确定性规则直接断这个属性（下方单列断言）。
    """
    neg, kind, _ = am.one("4、轨迹概要区不出现「总里程」字段")
    assert kind == "neg" and "not_to_contain_text" in neg and "总里程" in neg
    url, kind2, _ = am.one("3、页面跳转至登录页，不展示任何结果")
    assert kind2 == "url" and "to_have_url" in url and "login" in url
    todo, kind3, _ = am.one("3、1秒内连续点击🔍三次，只发起1次查询请求")
    assert kind3 == "todo" and todo.startswith("# TODO")


def test_tab_selected_expectation_is_deterministic():
    """「「历史轨迹」table为选中态」→ 断 tab 的 aria-selected（快照有 role=tab 证据）。"""
    code, kind, note = am.one("1、「历史轨迹」table为选中态")
    assert kind == "text", (code, kind, note)
    assert '_by_role(page, "tab", "历史轨迹")' in code
    assert 'to_have_attribute("aria-selected", "true")' in code


def test_per_step_alignment_by_index():
    """预期条数与步数一致 → 按序号一一对应；不一致 → 统一挂末尾。"""
    steps = ["点击菜单「车辆查询」", "输入车牌号陕YH0009"]
    rows = am.per_step(steps, "1、进入车辆查询页面\n2、输入框显示陕YH0009")
    assert [r["step_no"] for r in rows] == [1, 2]
    rows2 = am.per_step(steps, "1、进入车辆查询页面")
    assert [r["step_no"] for r in rows2] == [0]        # 不硬凑对应


# ------------------------------------------------------------------ 静态审计
def test_guard_flags_bare_action_and_allows_ready():
    bad = '    page.get_by_role("button", name="查询").click()\n'
    assert guard.audit_body(bad)[0]["kind"] == "bare-action"
    good = '    _ready(page.get_by_role("button", name="查询")).click()\n'
    assert guard.audit_body(good) == []


def test_guard_flags_long_function():
    body = "\n".join("    _x(%d)" % i for i in range(35))
    assert guard.audit_function(body, "test_a")[0]["kind"] == "too-long"


def test_guard_ignores_helper_definition_and_comments():
    body = ('    # page.get_by_role("x").click() 只是注释\n'
            '    _fill(page, "车牌号", "陕YH0009")\n')
    assert guard.audit_body(body) == []


# ------------------------------------------------------------------ 生成结构
_CASES = [
    {"用例标题": "【正向】日常查询", "页面菜单": "车辆查询",
     "测试步骤": "1、点击菜单「车辆查询」\n2、在「车牌号」输入框输入陕YH0009",
     "预期结果": "1、进入车辆查询页面\n2、「车牌号」输入框显示陕YH0009"},
    {"用例标题": "【异常】查询无结果", "页面菜单": "车辆查询",
     "测试步骤": "1、点击菜单「车辆查询」\n2、点击【查询】",
     "预期结果": "1、进入车辆查询页面\n2、列表展示无数据提示"},
]


@pytest.fixture(scope="module")
def script() -> str:
    text, _ = generate(_CASES, "http://127.0.0.1:9", project="")
    ast.parse(text)
    return text


def test_script_is_modular_with_step_functions(script):
    """每步一个模块级 step 函数 + 测试函数只做逐步调用（单函数 ≤30 行）。"""
    assert script.count("def _step_") >= 4
    assert '_run_step("01"' in script and '_run_step("02"' in script
    assert guard.audit(script)["ok"], guard.audit(script)["violations"]


def test_script_has_per_step_assertions_and_expected_comments(script):
    """断言落在步骤内，且预期原文注释保留。

    「「车牌号」输入框显示陕YH0009」→ 断字段 value（input 的值不在页面文本里，
    用 to_contain_text 必假失败——2026-10-27 闭环实测）。
    """
    # 2026-10-28 起字段取值断言走 _expect_value（容忍 maxlength 截断/控件格式化）
    assert '_expect_value(page, "车牌号", "陕YH0009")' in script
    assert "# 预期: 「车牌号」输入框显示陕YH0009" in script
    assert "_run_step" in script


def test_script_carries_failure_artifacts_and_timeout(script):
    """失败自动截图 + console 捕获 + 统一超时，都必须在脚本里。"""
    assert "def _artifacts(request, page)" in script
    assert 'page.on("console"' in script
    assert "page.screenshot(path=path, full_page=True)" in script
    assert "set_default_timeout(30000)" in script          # session page fixture
    assert "_TIMEOUT_ACTION = 30000" in script              # helpers 常量
    assert "def _dismiss_overlays(page)" in script
    assert "def _ready(loc, state: str =" in script


def test_script_never_bare_clicks_or_guesses_role(script):
    """A2：不得再出现 `page.get_by_role('button', …).click()` 裸猜。"""
    assert not re.search(r"get_by_role\([^)]*\)\.click\(", script)
    assert "page.get_by_role('button', name=" not in script


def test_semantic_order_before_css_in_click_named(script):
    """A2：role → label → text → title/aria → CSS，CSS 只在最后。"""
    body = script[script.index("def _click_named"):]
    body = body[:body.index("\ndef ", 10)]
    order = [body.index('"role"'), body.index('"label"'), body.index('"text"'),
             body.index('"title"'), body.index('"css"')]
    assert order == sorted(order)


def test_zero_assert_case_gets_visibility_fallback():
    """整条用例转不出断言时，至少留一条可见性兜底——不许零断言。"""
    cases = [{"用例标题": "【异常】会话过期", "页面菜单": "车辆查询",
              "测试步骤": "1、点击菜单「车辆查询」",
              "预期结果": "1、布局无重叠遮挡且无横向滚动条"}]
    text, _ = generate(cases, "http://127.0.0.1:9", project="")
    assert 'expect(page.locator("body")).to_be_visible()' in text
    assert "该用例预期均无法确定性转断言" in text


# -------------------------------------------------- 零断言硬拦（2026-10-27 新增）
_STEP_ONLY_TODO = '''
def _step_01(page: Page):
    """步骤 01：点击查询"""
    _click_named(page, "查询")
    # TODO: 需人工补断言（请求次数）｜待补原因：请求次数


def test_01_查询(page: Page):
    _goto(page)
    _dismiss_overlays(page)
    _run_step("01", "点击查询", _step_01, page)
'''


def test_guard_flags_zero_assert_case():
    """整条用例所有步骤都没有可判定断言（只有 TODO 注释）→ zero-assert 违规。"""
    rep = guard.audit(_STEP_ONLY_TODO)
    assert rep["counts"].get("zero-assert") == 1
    assert rep["violations"][0]["fn"] == "test_01_查询"
    assert not rep["ok"]


def test_weak_visibility_fallback_does_not_satisfy_zero_assert():
    """可见性兜底（zero-assert-fallback 标记）是占位，不算验证，仍要拦。"""
    script = _STEP_ONLY_TODO.replace(
        '    # TODO: 需人工补断言（请求次数）｜待补原因：请求次数',
        '    expect(page.locator("body")).to_be_visible()  # zero-assert-fallback')
    assert guard.audit(script)["counts"].get("zero-assert") == 1


def test_guard_passes_when_any_step_has_real_assertion():
    """只要有一个 step 有真断言，就不算零断言（不要求每步都断）。"""
    script = _STEP_ONLY_TODO.replace(
        '    # TODO: 需人工补断言（请求次数）｜待补原因：请求次数',
        '    expect(page.locator("body")).to_contain_text("查询成功")')
    assert guard.audit(script)["ok"]


def test_any_expect_helper_counts_as_assertion():
    """任意 `_expect_*` helper 都算真断言：不许靠逐个列名字认（漏登记就误报）。"""
    for call in ("_expect_validation_tip(page)",
                 "_expect_query_ok(page)",
                 "_expect_error_region(page)",
                 "_expect_new_one_added_tomorrow(page)"):
        script = _STEP_ONLY_TODO.replace(
            '    # TODO: 需人工补断言（请求次数）｜待补原因：请求次数', "    " + call)
        assert guard.audit(script)["ok"], call


def test_synthetic_batch_is_zero_violation_including_zero_assert(tmp_path, monkeypatch):
    """合成项目整批审计 0 违规——含 zero-assert 规则（防悄悄放宽）。

    项目数据现场用 tmp_path 造，不读任何真实项目：真实项目改名/删数据/更模板，
    本断言都不受影响（以前绑真实项目，换项目就等于白测）。
    """
    from core import store
    from core.ui.script_generator import generate
    from scripts import platform_init
    monkeypatch.setattr(store, "PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setattr(store, "REPORTS_DIR", str(tmp_path / "reports"))
    assert platform_init.init_project("合成项目", kb_dir=str(tmp_path / "kb")) == 0
    cases = _CASES + [
        {"用例标题": "【异常】条件录入成功", "页面菜单": "车辆查询",
         "测试步骤": "1、点击菜单「车辆查询」\n2、点击【查询】",
         "预期结果": "1、进入车辆查询页面\n2、列表展示无数据提示"},
    ]
    text, _ = generate(cases, "http://127.0.0.1:9", project="合成项目")
    rep = guard.audit(text)
    assert rep["ok"], rep["violations"]


# -------------------------------------------------- 断言四类口径 / LLM 缓存
def test_assert_stats_four_categories_add_up():
    """四类口径必须能自证：total=det+llm+todo，expect 行数=det+llm+兜底+场景。"""
    rep: dict = {}
    generate(_CASES, "http://127.0.0.1:9", project="", report=rep)
    st = rep["assert_stats"]
    assert st["total"] == st["det"] + st["llm"] + st["weak"] + st["todo"]
    assert st["expect_lines"] == (st["det"] + st["llm"] + st["weak"]
                                  + st["weak_fallback"] + st["scenario"])
    assert "total=det+llm+weak+todo" in st["note"]


def test_assertion_cache_hit_turns_todo_into_llm_assertion(tmp_path, monkeypatch):
    """确定性转不出时查 LLM 缓存；命中即 kind='llm'，不再留 TODO。"""
    from core.ui import assertion_cache as ac
    text = "3、1秒内连续点击🔍三次，只发起1次查询请求"   # 确定性转不出（请求计数）
    assert am.one(text)[1] == "todo"          # 无缓存时是 TODO
    monkeypatch.setattr(ac, "ROOT", str(tmp_path))
    cache = ac.Cache("p")
    cache.put(text, 'expect(page.get_by_text("历史轨迹")).to_have_attribute('
                     '"aria-selected", "true")', note="通用选中属性")
    cache.save()
    with ac.use("p"):
        code, kind, _note = am.one(text)
        skipped = am.one("只发起1次查询请求")
    assert kind == "llm" and "aria-selected" in code
    assert skipped[1] == "todo" and "待补原因" in skipped[0]


# -------------------------------------------------- 断言四类口径 / LLM 缓存
def test_assert_stats_four_categories_add_up():
    """四类口径必须能自证：total=det+llm+todo，expect 行数=det+llm+兜底+场景。"""
    rep: dict = {}
    generate(_CASES, "http://127.0.0.1:9", project="", report=rep)
    st = rep["assert_stats"]
    assert st["total"] == st["det"] + st["llm"] + st["weak"] + st["todo"]
    assert st["expect_lines"] == (st["det"] + st["llm"] + st["weak"]
                                  + st["weak_fallback"] + st["scenario"])
    assert "total=det+llm+weak+todo" in st["note"]


def test_assertion_cache_hit_turns_todo_into_llm_assertion(tmp_path, monkeypatch):
    """确定性转不出时查 LLM 缓存；命中即 kind='llm'，不再留 TODO。"""
    from core.ui import assertion_cache as ac
    text = "3、1秒内连续点击🔍三次，只发起1次查询请求"   # 确定性转不出（请求计数）
    assert am.one(text)[1] == "todo"          # 无缓存时是 TODO
    monkeypatch.setattr(ac, "ROOT", str(tmp_path))
    cache = ac.Cache("p")
    cache.put(text, 'expect(page.get_by_text("历史轨迹")).to_have_attribute('
                     '"aria-selected", "true")', note="通用选中属性")
    cache.save()
    with ac.use("p"):
        code, kind, _note = am.one(text)
        skipped = am.one("只发起1次查询请求")
    assert kind == "llm" and "aria-selected" in code
    assert skipped[1] == "todo" and "待补原因" in skipped[0]
