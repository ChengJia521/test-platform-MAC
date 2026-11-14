"""生成期「不可判定断言」降级锁（2026-11-01 全量 98 条真机归因）。

改动动机：真机 19 条失败里有一类是「上游步骤根本没实现，断言照跑」——
「等待会话过期」翻译为空步（pass），下一步却断 URL 跳登录页，永远不可能通过。
原则：这类断言不能算是断言，也不能算通过，只能降级成 TODO 进「不可判定」统计。

三条反例锁住误降（98 条里 37 条含空步，一刀切会让通过率砍半）：
- 空步不是「等待/模拟/构造」这类状态构造 → 不降级；
- 断言不是状态类（URL 跳转 / 元素消失 / 计数归零）→ 不降级；
- 上游没有空步 → 不降级。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.ui import script_steps as ss        # noqa: E402


def _units(*specs):
    """(步骤文本, 语句列表) → translate_units 同构的单元列表。"""
    out = []
    for i, (text, lines) in enumerate(specs, 1):
        out.append({"no": "%02d" % i, "text": text, "raw": text,
                    "lines": list(lines), "step_no": i})
    return out


def _rows(units):
    got = []
    for u in units:
        got.extend(u.get("asserts") or [])
    return got


URL_CODE = 'expect(page).to_have_url(re.compile("login", re.I))'
CTX = ['a', 'b', '跳转登录页后再输入']          # 每步一条预期，保持序号对齐


def test_state_assert_after_dead_setup_becomes_todo():
    units = _units(("进入查询页", ['_click_named(page, "查询")']),
                   ("等待会话过期", []),
                   ("输入后点击查询", ['_fill(page, "车牌号", "X")']))
    ss.attach_asserts(units, ["进入查询页", "会话过期生效", "页面跳转至登录页"], module="")
    row = _rows(units)[0]
    assert row["kind"] == "todo"
    assert "无可执行语句" in row["code"] and "等待会话过期" in row["code"]
    assert "状态构造" in row["note"]


def test_plain_dead_step_does_not_downgrade():
    """空步只是普通漏翻（不是构造状态）→ 保留原断言，别把能跑的判成 TODO。"""
    units = _units(("进入查询页", ['_click_named(page, "查询")']),
                   ("查看布局", []),
                   ("输入后点击查询", ['_fill(page, "车牌号", "X")']))
    ss.attach_asserts(units, ["进入查询页", "布局完整", "页面跳转至登录页"], module="")
    row = _rows(units)[0]
    assert row["kind"] != "todo"
    assert "to_have_url" in row["code"]


def test_non_state_assert_after_dead_setup_kept():
    """状态构造空步只影响状态类断言：文本类强断言照旧判，不连坐。"""
    units = _units(("进入查询页", ['_click_named(page, "查询")']),
                   ("模拟超时", []),
                   ("输入后点击查询", ['_fill(page, "车牌号", "X")']))
    ss.attach_asserts(units, ["进入查询页", "超时生效",
                              "结果区展示「车牌号」字段"], module="")
    row = _rows(units)[0]
    assert row["kind"] != "todo"


def test_setup_pattern_covers_common_cases():
    """构造状步骤的判据只认语言模式（不认业务词）。"""
    for text in ("等待登录会话过期", "等 10 分钟后重试", "模拟接口超时",
                 "构造脏数据", "使令牌失效"):
        assert ss._SETUP_RE.search(text), text
    for text in ("查看布局是否完整", "点击查询按钮", "刷新页面"):
        assert not ss._SETUP_RE.search(text), text


# --------------------------------------------------- 呈现层护栏（canvas / 控件）
def _snap(tmp_path, monkeypatch, body: str):
    """造一份页面快照，让证据闸有据可查（不依赖任何真实项目数据）。"""
    from core.ui import page_evidence as ev

    root = tmp_path / "selroot"
    (root / "甲项目").mkdir(parents=True)
    (root / "甲项目" / "v.html").write_text(body, encoding="utf-8")
    monkeypatch.setattr(ev, "ROOT", str(root))
    ev._text_of.cache_clear()
    return ev


def test_canvas_ops_blocked_when_absent_from_snapshot(tmp_path, monkeypatch):
    """画布内元素：名词 + 视觉动作，快照里查无此词 → 拦（4 条真机失败的根因）。"""
    from core.ui import canvas_guard as cg
    _snap(tmp_path, monkeypatch, "<html><body>蓝色 黄色</body></html>")
    for text in ("将鼠标悬浮至地图车辆图标上方", "拖动时间轴至某个日期节点",
                 "点击【播放】按钮开始回放"):
        assert cg.reason(text, "甲项目"), text


def test_canvas_ops_allowed_when_page_really_has_them(tmp_path, monkeypatch):
    """页面真写着「播放」这张按钮 → 是普通元素，不能因名字像画布就拦。"""
    from core.ui import canvas_guard as cg
    _snap(tmp_path, monkeypatch, "<html><body>播放 暂停 时间轴</body></html>")
    assert cg.reason("点击【播放】按钮开始回放", "甲项目") == ""
    assert cg.reason("拖动时间轴至某个日期节点", "甲项目") == ""


def test_canvas_guard_ignores_plain_elements(tmp_path, monkeypatch):
    """无视觉动作的图标点击、普通表单输入 → 一律放行，别扩大打击面。"""
    from core.ui import canvas_guard as cg
    _snap(tmp_path, monkeypatch, "<html><body>导出</body></html>")
    for text in ("点击导出图标", "点击【导出】按钮", "在「车牌号」输入框输入值"):
        assert cg.reason(text, "甲项目") == "", text


def test_canvas_expect_blocked_when_noun_absent(tmp_path, monkeypatch):
    """断言侧：预期句出现呈现层名词且快照查无 → 降级 TODO（无须动作动词配对）。"""
    from core.ui import canvas_guard as cg
    _snap(tmp_path, monkeypatch, "<html><body>蓝色 黄色</body></html>")
    assert cg.expect_reason("浮窗展示关键字段与在线状态", "甲项目")
    assert cg.expect_reason("回放支持5档倍数切换", "甲项目")


def test_canvas_expect_allows_dom_nouns(tmp_path, monkeypatch):
    """断言侧：页面真有该名词（DOM 可断言）→ 放行。"""
    from core.ui import canvas_guard as cg
    _snap(tmp_path, monkeypatch, "<html><body>播放 暂停 时间轴</body></html>")
    assert cg.expect_reason("点击【播放】后回放开始", "甲项目") == ""
    assert cg.expect_reason("查询成功，结果列表展示每条记录", "甲项目") == ""


def test_canvas_only_case_skipped_despite_container_assert():
    """纯呈现层用例只有「容器渲染」一条结构断言 → 仍判未实现（不许假绿）。

    真机教训（2026-11-02 run 180102）：动作全落 TODO 时容器断言照样绿，
    而页面还停在默认视图 —— 那种绿证明不了用例要验的交互。
    """
    from core.ui import script_steps as ss
    units = [{"step_no": 1, "asserts": [
        {"kind": "canvas", "code": "_expect_visual_rendered(page)"},
        {"kind": "todo", "code": "pass"}]}]
    assert ss.canvas_only_reason(units, [{"handling": "canvas"}])


def test_canvas_mixed_case_keeps_running():
    """混血用例有 DOM 断言 → 不受容器断言影响，照常执行。"""
    from core.ui import script_steps as ss
    units = [{"step_no": 1, "asserts": [
        {"kind": "canvas", "code": "_expect_visual_rendered(page)"},
        {"kind": "text", "code": "expect(page.get_by_text('x')).to_be_visible()"}]}]
    assert ss.canvas_only_reason(units, [{"handling": "canvas"}]) == ""


# ------------------------------------------------- 拼合名（菜单-页签）拆分点击
def test_composite_click_splits_only_with_evidence(tmp_path, monkeypatch):
    """「A-B」整名查无、两半都有据 → 拆成两次点击（真机 test_39 的修法）。"""
    from core.ui import step_click as sc
    _snap(tmp_path, monkeypatch, "<html><body>批量查询 实时位置</body></html>")
    assert sc._composite_parts("批量查询-实时位置", "甲项目") == ["批量查询", "实时位置"]


def test_composite_click_keeps_name_when_half_missing(tmp_path, monkeypatch):
    """有一半查无此词就不拆——拆了等于瞎猜，宁可让它在原处失败。"""
    from core.ui import step_click as sc
    _snap(tmp_path, monkeypatch, "<html><body>批量查询</body></html>")
    assert sc._composite_parts("批量查询-实时位置", "甲项目") == []


def test_composite_click_keeps_whole_name_when_present(tmp_path, monkeypatch):
    """页面真有这个整名 → 正常点整名，别拆成两下。"""
    from core.ui import step_click as sc
    _snap(tmp_path, monkeypatch,
          "<html><body>批量查询-实时位置 批量查询 实时位置</body></html>")
    assert sc._composite_parts("批量查询-实时位置", "甲项目") == []


def test_composite_click_no_project_no_split():
    """无项目上下文（离线/单测）→ 不分拆，保持旧行为。"""
    from core.ui import step_click as sc
    assert sc._composite_parts("任意菜单-任意页签", "") == []

# ------------------------------------------------ href 导航直达（2026-11-15 真机）

def _href_table(tmp_path, monkeypatch):
    """造一份「折叠菜单站点」的侦察表：入口带 href，目标页另存一表。"""
    from core.ui import selector_map as sm
    monkeypatch.setattr(sm, "MAP_ROOT", str(tmp_path / "selectors"))
    sm.save_page("甲项目", "/index", {
        "社会主体管理": {"role": "link", "name": "社会主体管理",
                    "href": "/system/socialSubject", "count": 1},
        "查询": {"role": "button", "name": "查询", "count": 1}},
        url="http://x/index")
    sm.save_page("甲项目", "/system/socialSubject", {
        "主体名称": {"role": "textbox", "name": "主体名称", "count": 1}},
        url="http://x/system/socialSubject")


def test_nav_entry_with_href_goes_direct(monkeypatch, tmp_path):
    """折叠分组里的菜单项 display:none，可见性点击全灭（真机 70 条实证）；
    侦察实测过「点它 → 路由去 href」，导航句就该直达。"""
    from core.ui import step_click as sc, selectors as _sel
    _href_table(tmp_path, monkeypatch)
    with _sel.use("甲项目"):
        line = sc.click_line("社会主体管理", force=True, step="进入「社会主体管理」页面")
    assert "_goto_href(page, \"/system/socialSubject\")" in line
    assert "_click_named" not in line


def test_button_with_href_still_clicks(monkeypatch, tmp_path):
    """页内 a 标签（带 href 的按钮）不许被直达劫持——点击语义不变。"""
    from core.ui import step_click as sc, selectors as _sel
    _href_table(tmp_path, monkeypatch)
    with _sel.use("甲项目"):
        line = sc.click_line("查询", step="点击【查询】")
    assert "_click_named(page, \"查询\")" in line


def test_menuitem_entry_without_href_unchanged(monkeypatch, tmp_path):
    """没记 href 的条目行为与改造前逐字一致（回归锁）。"""
    from core.ui import step_click as sc, selectors as _sel
    from core.ui import selector_map as sm
    _href_table(tmp_path, monkeypatch)
    sm.save_page("甲项目", "/index", {
        "车辆查询": {"role": "menuitem", "name": "车辆查询", "count": 1}},
        url="http://x/index")
    with _sel.use("甲项目"):
        line = sc.click_line("车辆查询", force=True, step="进入车辆查询页面")
    assert "_click_named(page, \"车辆查询\")" in line
