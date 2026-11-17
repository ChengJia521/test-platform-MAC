"""登录入口 / 进页前置 / 角色定位歧义 —— 2026-11-13 冷链真机打出来的三处通用缺陷。

三个坑的共同形状：**环境一变，脚本就整体失效，但报错指向的却是无关的东西**。

1. **根地址被重定向到 SSO/IDAAS 门户**（门户是另一套账号体系）：
   业务账号填进门户只会「用户名或密码错误」，还会被限流。解法是配置驱动：
   `env_profile.login.url` 指到应用自己的登录页，脚本按它登录。
2. **认证回环错误页被误判成业务页**（URL 稳定 + 有内容）：
   `_wait_landing` 判成 app，于是整轮都在错误页上打转。要能认出「认证回环」。
3. **同名元素多义**（aria-label="导出" 与 aria-label="导出中心" 同为 role=button）：
   `get_by_role(name=...)` 非精确匹配命中 2 个 → strict 模式报错 → 断言假失败。
   解法：统一走 `_by_role`（同名优先，否则首个可见的包含匹配）。
"""

import os

from core.ui import nav_prelude
from core.ui.locator_blocks import LOCATOR_HELPERS
from core.ui.login_template import LOGIN_HELPERS
from core.ui.script_templates import build_header


# ------------------------------------------------------- 进页前置（页面菜单列）
def test_page_lines_navigates_by_page_menu_column():
    case = {"页面菜单": "某平台 > 系统管理 > 用户管理", "用例标题": "【正向】新增用户",
            "测试步骤": "1、在「姓名」输入框输入「张三」"}
    lines = nav_prelude.page_lines(case)
    assert len(lines) == 1
    # 必须带 page：_nav_menu(page, top, name)
    assert "_nav_menu(page, '系统管理', '用户管理')" in lines[0]


def test_page_lines_skips_when_step_already_navigates():
    case = {"页面菜单": "某平台 > 系统管理 > 用户管理", "用例标题": "【正向】新增用户",
            "测试步骤": "1、进入「用户管理」页面\n2、在「姓名」输入框输入「张三」"}
    assert nav_prelude.page_lines(case) == []


def test_page_lines_skips_noauth_cases():
    """未登录/会话过期类的目标态就是「被踢回登录页」，补进页导航会破坏前提。"""
    case = {"页面菜单": "某平台 > 系统管理 > 用户管理", "用例标题": "【异常】未登录访问用户管理",
            "测试步骤": "1、未登录状态下直接访问用户管理地址\n2、查看跳转后的浏览器地址"}
    assert nav_prelude.page_lines(case) == []


def test_page_lines_accepts_hyphen_separator():
    """「页面菜单」列也可能用连字符分层，不能只认 `>`（否则整条导航丢失）。"""
    case = {"页面菜单": "某平台-系统管理-用户管理", "用例标题": "【正向】新增用户",
            "测试步骤": "1、在「姓名」输入框输入「张三」"}
    lines = nav_prelude.page_lines(case)
    assert len(lines) == 1
    assert "_nav_menu(page, '系统管理', '用户管理')" in lines[0]


def test_page_lines_ignores_single_level_menu():
    assert nav_prelude.page_lines({"页面菜单": "仅一级菜单"}) == []
    assert nav_prelude.page_lines({}) == []


# ------------------------------------------------------- 认证回环识别
def _ns(**extra):
    ns = {"os": os}
    exec(compile(LOGIN_HELPERS, "<login_helpers>", "exec"), ns)  # noqa: S102
    ns.update(extra)
    return ns


class _Page:
    def __init__(self, url):
        self.url = url

    def locator(self, _sel):
        raise AssertionError("不该走到 locator")


def test_auth_loop_page_is_recognized():
    ns = _ns()
    loop = _Page("https://x.example.com/idaas/error?idaas_error=loop&redirect=%2Fpage")
    assert ns["_looks_auth_error"](loop) is True
    normal = _Page("https://x.example.com/operation/user")
    assert ns["_looks_auth_error"](normal) is False


def test_sso_portal_words_are_excluded_from_submit():
    """「使用 IDAAS 统一登录」这类门户入口不能被当成提交按钮点。"""
    ns = _ns()
    assert any("统一登录" in w for w in ns["_SSO_WORDS"])
    assert "sso" in ns["_SSO_WORDS"]


# ------------------------------------------------------- 同名多义的角色定位
def test_by_role_helper_prefers_exact_match():
    helper = LOCATOR_HELPERS
    assert "def _by_role(" in helper
    # 同名优先，其次包含匹配取首个可见
    assert 'name=name, exact=True' in helper
    assert "_vis_first" in helper


# ------------------------------------------------------- 脚本头注入登录配置
def test_build_header_injects_login_cfg():
    header = build_header("https://x.example.com/", "test_ui_generated.py",
                           "{'url': 'https://x.example.com/login'}",
                           "LOC_HELPERS", "HEAD")
    assert "LOGIN_CFG = {'url': 'https://x.example.com/login'}" in header
    assert 'BASE_URL = "https://x.example.com/"' in header


# ------------------------------------------------------- 断言归类（真机打出来的两类错断）
def test_selector_display_is_asserted_as_field_value():
    """「「X」选择器显示「V」标签」要断**字段取值**，不是断「X」这四个字出现一次。

    真机实测（2026-11-13 冷链）：旧口径断成 visible_text「页面出现『能源类型』」，
    而查询区与表头同名 → 命中 2 个 → 断言假失败；断错对象比假失败更糟。
    """
    from core.ui import assertion_rules as rules
    code, kind, note = rules._deterministic("「能源类型」选择器显示「柴油」标签",
                                           module="用例明细", step="")
    assert kind == "value"
    assert '_expect_value(page, "能源类型", "柴油")' in code


def test_multi_items_list_asserts_every_item():
    """「展示「A」「B」…共 N 项」→ 逐项断可见（只断第一项等于没断全）。"""
    from core.ui import assertion_rules as rules
    src = ("查询区展示「追踪号」「车辆」「授权主体」共 3 项条件")
    code, kind, note = rules._deterministic(src, module="用例明细", step="")
    assert kind == "det"
    for item in ("追踪号", "车辆", "授权主体"):
        assert 'get_by_text("%s", exact=True).first' % item in code


def test_multi_items_rule_does_not_steal_negative_states():
    """「为空/不可用」类否定态不被逐项可见规则抢走。"""
    from core.ui import assertion_rules as rules
    _code, kind, _note = rules._deterministic("「姓名」和「手机号」都显示为空",
                                              module="用例明细", step="")
    assert kind != "det" or "to_be_visible" not in _code


# ------------------------------------------------------- 通用同义词（查→搜）
def test_generic_synonyms_are_wired():
    """用例写「查询」而页面按钮叫「搜索」是通病：同义词表要有，且能进运行时表。"""
    from core.ui import element_names as en
    assert "搜索" in en.SYNONYMS["查询"]
    assert "查询" in en.SYNONYMS["搜索"]
    # 运行时表（生成脚本真正用的那份）也要带上
    en.use("")
    assert "搜索" in en.ALIASES["查询"]


def test_single_level_page_menu_opens_by_name_when_step_has_no_target():
    """「打开下载记录列表」没引号 → 步骤翻译器解析不出目标名，落 TODO，页面永远没开。
    单级「页面菜单」的页面名本身可点（真机：页头按钮「导出中心」→ /exportCenter），
    用它兜底；页面名已写进步骤就不重复点。"""
    case = {"页面菜单": "导出中心", "用例标题": "【边界】下载记录仅保留近 3 个月",
            "测试步骤": "1、打开下载记录列表。\n2、逐条核对列表中的生成日期。"}
    lines = nav_prelude.page_lines(case)
    assert len(lines) == 1 and "_click_named(page, '导出中心')" in lines[0]
    assert nav_prelude.page_lines({"页面菜单": "导出中心", "测试步骤": "1、打开导出中心页面"}) == []
    assert nav_prelude.page_lines({"页面菜单": "导出中心", "测试步骤": "1、点击【导出】"}) == []


def test_page_lines_prefers_route_deeplink(monkeypatch):
    """路由表里有这个页面 → 深链直达，不点菜单。

    2026-11-17 冷认真机：「个人中心 > 基础信息」的「个人中心」是右上角头像下拉项，
    「基础信息」进页后才渲染，_nav_menu 真实点击与事件派发全落空，整批首步失败；
    而 bsk_routes.json 记着 `/userbase/basicInfo`（侦察就是 goto 进去采的）。
    """
    from core.ui import menu_tree

    monkeypatch.setattr(menu_tree, "route_path",
                        lambda project, name: "/userbase/basicInfo"
                        if name == "基础信息" else "")
    case = {"页面菜单": "个人中心 > 基础信息", "用例标题": "【正向】绑定仓库",
            "测试步骤": "1、点击【绑定仓库】"}
    lines = nav_prelude.page_lines(case, "冷链物流综合平台")
    assert len(lines) == 1
    assert "_goto_href(page, '/userbase/basicInfo')" in lines[0]
    assert "_nav_menu" not in lines[0]
    # 没挂项目上下文（老调用方）→ 行为与改造前逐字一致
    assert "_nav_menu(page, '个人中心', '基础信息')" in nav_prelude.page_lines(case)[0]


def test_route_path_reads_bsk_routes(tmp_path, monkeypatch):
    """route_path 只搬路由表事实：菜单名精确匹配，取不到返回空串。"""
    import json

    from core.ui import menu_tree

    sel = tmp_path / "sel" / "proj"
    sel.mkdir(parents=True)
    (sel / "bsk_routes.json").write_text(json.dumps(
        {"routes": [{"menu": "基础信息", "path": "/userbase/basicInfo"},
                    {"menu": "坏条目", "path": "no-slash"}]}, ensure_ascii=False),
        encoding="utf-8")
    monkeypatch.setattr(menu_tree, "_dir", lambda project: str(sel))
    monkeypatch.setattr(menu_tree.selector_map, "safe_project", lambda p: "proj")
    menu_tree._CACHE.pop("proj|routepath", None)
    assert menu_tree.route_path("proj", "基础信息") == "/userbase/basicInfo"
    assert menu_tree.route_path("proj", "坏条目") == ""
    assert menu_tree.route_path("proj", "不存在") == ""


def test_nav_menu_splits_two_level_path():
    """「个人中心 > 基础信息」这类整条路径当叶子名传进来时，要逐级取最后一段。

    2026-11-17 冷认真机：步骤写「进入『个人中心 > 基础信息』页面」，翻译层把
    整个引号内容当菜单名，DOM 里查不到 → 首步必败（与 page_lines 的深链修复
    不是同一处）。
    """
    from core.ui import menu_nav

    text = menu_nav.MENU_HELPERS
    assert '"＞"' in text and '"→"' in text and '"/"' in text
    assert "逐级分隔符都取最后一段做候选" in text
    compile(text, "menu_helpers", "exec")
