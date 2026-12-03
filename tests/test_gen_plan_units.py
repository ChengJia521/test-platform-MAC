"""`--units` 选单元：数字章节号不许用子串匹配。

2026-11-16 真机踩到：`--units "4.2"` 命中 4.2、4.27、4.28、4.29（后几章没名字，
name 就是章节号），测试平台一口气起 234 块、跑了四倍的钱。
"""

from __future__ import annotations

from core.generator import gen_plan

UNITS = [
    {"key": "4.2", "name": "基础管理-运踪授权", "keys": ["4.2.1", "4.2.2"]},
    {"key": "4.22", "name": "运踪通知", "keys": ["4.22.1"]},
    {"key": "4.27", "name": "4.27", "keys": ["4.27.1"]},
    {"key": "4.3", "name": "用户管理", "keys": ["4.3.1"]},
]


def test_numeric_token_matches_only_its_own_unit():
    picked = [u["key"] for u in gen_plan.pick_units(UNITS, ["4.2"])]
    assert picked == ["4.2"]


def test_numeric_token_accepts_child_chapter():
    assert [u["key"] for u in gen_plan.pick_units(UNITS, ["4.2.2"])] == ["4.2"]


def test_text_token_still_substring_on_name():
    assert [u["key"] for u in gen_plan.pick_units(UNITS, ["运踪"])] == ["4.2", "4.22"]


def test_unknown_token_selects_nothing():
    assert gen_plan.pick_units(UNITS, ["9.9"]) == []


# ---- 入口名抽取：两种语序 + 中文书名号（2026-11-17）------------------------
# 旧正则只认「菜单"X"」这一种语序，也只认 ASCII/弯引号；PRD 里更常见的
# 「门户导航「X」→ 「Y」入口」整句漏掉，43 个单元里 15 个名字退化成章节号，
# 交付稿模块对齐率卡在 63%。下面锁住两种语序都能取到名字。


def test_entry_names_keyword_first_with_cjk_quotes():
    assert gen_plan._entry_names('经左侧菜单「冷链企业」进入列表页') == ["冷链企业"]


def test_entry_names_keyword_last():
    """反语序：引号在前、菜单/入口在后——原先整个漏掉的那一半。"""
    assert gen_plan._entry_names('底部看板导航「冷库资源」入口，点击进入') == ["冷库资源"]


def test_entry_names_ascii_quotes_still_work():
    assert gen_plan._entry_names('左侧菜单"用户个人中心-基础信息"进入页面') == [
        "用户个人中心-基础信息"]


def test_entry_names_ignores_prose_without_marker():
    """没有「菜单/入口/页面/页签」结构标记的引号内容不算入口名。"""
    assert gen_plan._entry_names('提示「暂无字典数据」，请稍后再试') == []


# ---- 单元名：候选优先贴合真机菜单末段 --------------------------------------
# 一页里常先提导航父项再提本页，盲取第一个候选会拿到父项，模块名与交付稿
# 对不上（4.29 曾取「资源可视化」，而菜单末段是「装卸点热度」）。


def _chapters(body):
    # 标题用结构节名：`sections.short_title` 对它返回空，才会走到入口名分支
    # （真实数据里功能组的标题就是结构节，页面名只在正文入口路径里）。
    return {"4.1": {"title": "字段与业务规则", "text": body}}


def test_unit_name_prefers_menu_tail_match():
    chapters = _chapters('页面「资源可视化」→ 入口「装卸点热度」')
    assert gen_plan._unit_name("4.1", chapters, ["4.1"], "冷链一张图 > 装卸点热度") == "装卸点热度"


def test_unit_name_without_menu_keeps_first_candidate():
    chapters = _chapters('页面「资源可视化」→ 入口「装卸点热度」')
    assert gen_plan._unit_name("4.1", chapters, ["4.1"], "") == "资源可视化"


def test_unit_name_falls_back_to_chapter_number():
    """正文没入口名、也没有菜单出处 → 仍是章节号（不许编名字）。"""
    chapters = _chapters("本页只描述权限点，不给导航。")
    assert gen_plan._unit_name("4.1", chapters, ["4.1"], "") == "4.1"


# ---- 功能层深度：深度不齐时浅叶子本身即功能层 ------------------------------
# 商数章节库只存叶子节、深度不齐（3/4/5），旧逻辑 min-1=2 把车辆 3.1.1 与
# 船舶 3.1.2 并进 3.1 一个单元，船舶/地图组件永远生成不出来（2026-11-23）。


def test_level_even_depth_uses_parent():
    """深度齐（如冷链全 3 段）→ 功能层仍是父层 D-1，行为不变。"""
    assert gen_plan._level({"4.1.1": {}, "4.2.1": {}, "4.3.1": {}}) == 2


def test_level_uneven_depth_uses_shallowest_leaf():
    """深度不齐（商数 3/4/5）→ 功能层=最浅叶子，车辆/船舶/组件各自成单元。"""
    chapters = {
        "3.1.1.1": {}, "3.1.2.1": {},   # 车辆/船舶（4 段）
        "3.2.1": {}, "3.3.1.1.1": {},   # 地图组件/更深子节（3/5 段）
    }
    assert gen_plan._level(chapters) == 3


def test_level_empty_chapters():
    assert gen_plan._level({}) == 1


def test_level_title_only_parent_still_wins():
    """解析器保留了父节点时仍以父节点为准，不受新分支影响。"""
    assert gen_plan._level({"3.1": {"title_only": True}, "3.1.1.1": {}}) == 2


# ---- 单元名优先取 PRD 功能标题（2026-12-01）--------------------------------
# 冷链 V1.3 的 43 个功能单元标题写在二级标题上（「FR-UCA-005 使用反馈」），
# load_chapters 深度过滤后父章节没了，只剩叶子章节的 path 末段留着它；
# 只按正文入口名取名时 11 个单元退化成 4.5/4.43 这种章节号。
def test_unit_name_prefers_prd_function_heading():
    chapters = {
        "4.5.1": {"title": "（1）功能描述", "text": "无入口名", "path": "4. 功能需求详述 > FR-UCA-005 使用反馈"},
    }
    name = gen_plan._unit_name("4.5", chapters, ["4.5.1"], "")
    assert name == "使用反馈"


def test_unit_name_keeps_entry_name_when_no_prd_heading():
    chapters = {"4.5.1": {"title": "（1）功能描述", "text": '菜单"使用反馈"入口', "path": ""}}
    assert gen_plan._unit_name("4.5", chapters, ["4.5.1"], "") != "4.5"


# ---- 单元名即真机菜单名时补页面菜单出处（2026-12-01）-------------------------
# _menu_for 只拿正文入口名去验菜单树，冷链 4.5 使用反馈/4.12 企业管理等 6 个单元
# 名字明明在菜单树里，页面菜单列却空着；其中一个菜单被别的功能组占走时（4.13 车辆
# 管理被 4.14 车辆画像占走），真正的同名单元反而没出处。
def test_fill_menus_by_unit_name(monkeypatch):
    from core.ui import menu_tree
    monkeypatch.setattr(menu_tree, "path_of",
                        lambda p, n: "个人中心 > 使用反馈" if n == "使用反馈" else "")
    units = [{"name": "使用反馈", "menu": ""}, {"name": "无此菜单", "menu": ""},
             {"name": "使用反馈", "menu": "已占"}]
    gen_plan._fill_menus_by_name("任意项目", units)
    assert units[0]["menu"] == "个人中心 > 使用反馈"
    assert units[1]["menu"] == ""
    assert units[2]["menu"] == "已占"


def test_weak_menu_needs_repeated_mention(monkeypatch):
    """正文只顺带提一次的菜单不算入口：4.40 曾被「车辆管理、仓库管理等列表页」挂错。"""
    from core.generator import gen_plan
    from core.ui import menu_tree

    chapters = {
        "4.40": {"title": "4.40 批量导出任务", "text": "", "path": ""},
        "4.40.1": {"title": "（1）功能描述", "path": "4. 功能需求详述 > FR-SYS-006 批量导出任务",
                   "text": "运营在车辆管理、仓库管理等列表页点击「导出」提交受理任务；"
                           "文件生成完成后注册到导出中心。"},
    }
    monkeypatch.setattr(menu_tree, "paths",
                        lambda p: [("仓库管理", "仓库管理"), ("导出中心", "导出中心")])
    monkeypatch.setattr(menu_tree, "path_of", lambda p, m: "")
    units = [{"key": "4.40", "keys": ["4.40", "4.40.1"], "name": "批量导出任务", "menu": ""}]
    gen_plan._assign_menus("示例项目", units, chapters)
    assert units[0]["menu"] == ""


def test_menu_falls_back_to_declared_entry(monkeypatch):
    """真机菜单树没有时，按需求自己声明的入口补「页面菜单」（2026-12-01）。

    用户口径：真机不是生成前提。需求写了「触发方式（入口）：顶部导航"导出中心"入口」，
    这本身就是入口出处，比留空强；没声明入口的单元仍留空（PRD 说无独立页面）。
    """
    from core.generator import gen_plan

    monkeypatch.setattr(gen_plan.menu_tree, "path_of", lambda *a, **k: None)
    units = [
        {"key": "1", "name": "导出中心", "keys": ["1"], "menu": ""},
        {"key": "2", "name": "系统日志", "keys": ["2"], "menu": ""},
    ]
    chapters = {
        "1": {"text": '触发方式（入口）：顶部导航"导出中心"入口（含未读提醒）。'},
        "2": {"text": "无独立页面，用户可见表现为列表。"},
    }
    __import__("core.generator.fact_names", fromlist=["x"]).fill_menus_by_entry(units, chapters)
    assert units[0]["menu"] == "导出中心"
    assert units[1]["menu"] == ""


def test_unit_name_strips_function_code_prefix():
    """PRD 功能标题带 FR-UCA-005 之类前缀时，单元名要去掉编号（与菜单闸同口径）。"""
    chapters = {"4.1": {"title": "FR-UCA-005 使用反馈", "text": "本页只描述权限点，不给导航。"}}
    assert gen_plan._unit_name("4.1", chapters, ["4.1"], "") == "使用反馈"
