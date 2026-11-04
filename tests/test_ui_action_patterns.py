"""本平台真实动作（切页签/双击/右键/悬浮/滚动/拖动/缩放/导出/回放/勾选/地图）
的确定性翻译回归：不跑浏览器、不调模型，只锁「动作 → 真实语句」的映射。

真实文件的前后对比在 scripts/selftest_ui_automatable.py。
"""

import ast

from core.ui.script_generator import (
    _split_steps, _translate_steps, generate, is_automatable,
)
from core.ui import action_patterns as rich


def _one(step: str) -> str:
    return "\n".join(_translate_steps(_split_steps(step)))


def test_tab_switch_variants():
    # 页签统一走 _click_named：先 role=tab，再退到文案——后台的页签常是 div/li，
    # 只写 get_by_role("tab") 在真实页面上匹配不到（每条白等 30 秒）。
    for step in ("切换至「历史轨迹」页签", "切Tab到实时位置",
                 "点击「历史轨迹」标签页", "点击页签「历史轨迹」",
                 "切换至历史轨迹标签页"):
        body = _one(step)
        assert "_click_named(page," in body, step
        assert "TODO 手工补充" not in body, step
    assert '_click_named(page, "历史轨迹")' in _one("切换至「历史轨迹」页签")


def test_tab_name_with_two_quotes_takes_one():
    """「切换至「A」「B」table」曾把两个名字拼成一个定位（name="「A」「B」"）。"""
    body = _one("切换至「实时位置」「历史轨迹」table查看")
    assert body.count("_click_named") == 1
    assert "「" not in body and "」" not in body     # 定位串里不能再残留引号
    assert '"历史轨迹"' in body                     # 取最后一个 = 切换目标


def test_mouse_actions():
    assert "dblclick()" in _one("双击「车辆卡片」")
    assert 'click(button="right")' in _one("右键「车辆卡片」")
    assert "hover()" in _one("悬浮在「停车次数」上查看提示")
    assert "scroll_into_view_if_needed()" in _one("滚动至「查询结果」区域")
    assert "page.mouse.wheel(0, 2000)" in _one("滚动页面至底部")
    assert "page.mouse.wheel(0, -2000)" in _one("向上滚动到顶部")


def test_drag_timeline_uses_slider_box():
    body = _one("拖动时间轴滑块至中点")
    assert 'get_by_role("slider")' in body
    assert "bounding_box()" in body and "page.mouse.down()" in body
    assert body.rstrip().endswith("page.mouse.up()")


def test_zoom_uses_wheel_direction():
    assert "page.mouse.wheel(0, -300)" in _one("放大地图至 15 级")
    assert "page.mouse.wheel(0, 300)" in _one("缩小地图查看全国范围")


def test_playback_and_speed_no_duplicate():
    """回放/倍速是原子动作：只能出一条 click，不能因链式翻译重复。"""
    play = _one("点击【播放】开始轨迹回放")
    assert play.count("click()") == 1 and 'name="播放"' in play
    speed = _one("切换回放倍速为「2x」")
    assert speed.count("click()") == 1 and 'name="2x"' in speed
    assert "select_option" in _one("在下拉框中选择回放倍速为「4x」")


def test_checkbox_by_count_and_name():
    assert 'for _i in range(2)' in _one("勾选2台车辆卡片")
    assert '_ready(page.get_by_role("checkbox", name="粤B12345")).check()' in _one("勾选「粤B12345」")
    assert ".uncheck()" in _one("取消勾选「粤B12345」")


def test_map_switch_and_canvas():
    # 2026-10-29：显隐开关改点外层可见的 div.u-switch——role=switch 命中的是 uView
    # 藏起来的 input（真机 6/6 not visible），带 :visible 才不会折到隐藏元素上。
    assert 'locator("div.u-switch:visible")' in _one("依次通过显隐开关开启5台车辆轨迹上图")
    # 2026-10-29 阶段11：地图是 img 瓦片、页面无 canvas（run 210009/215928 aria 快照
    # 实证 "element(s) not found"）→ 判据改成「可见的地图控件/容器」
    assert "canvas:visible" in _one("在地图上查看车辆定位")


def test_export_defaults_to_async_task_not_download():
    """导出按钮默认是**异步任务**（提交后到下载中心，无 download 事件）：
    2026-10-29 明细弹窗探针 + 2026-11-02 详情面板实测（点【导出数据】120s 无
    download 事件，run 151841）。只有明示直接下载（下载至本地/下载并…）才用
    expect_download。"""
    body = _one("点击【批量导出】")
    assert '_click_named(page, "批量导出")' in body
    assert "expect_download" not in body and "异步导出任务" in body
    dl = _one("点击【批量导出】并下载至本地")
    assert "expect_download(timeout=120000)" in dl and "save_as(" in dl


def test_view_detail_button():
    # 走 `_click_named`（内部 `_vis_first` 会优先挑可见且可用的同名按钮），
    # 不能用裸 get_by_role —— 同名两处时它取第一个（弹窗下被盖住的那个，恒禁用）。
    assert '_click_named(page, "查看明细")' in _one("查看轨迹概要区停车次数与【查看明细】入口")
    assert 'get_by_role("tab").first' in _one("查看页签区域与查询条件区")


def test_view_button_state_is_assertion_not_click():
    """「查看【X】按钮状态/是否置灰」是断言：翻成点击会把按钮点下去。"""
    for step in ("查看【查看结果】按钮状态", "查看【查看结果】是否置灰",
                 "查看【导出】按钮是否可用"):
        assert rich.translate(step) is None, step


def test_view_export_button_without_action_verb_is_not_download():
    """「查看…【X导出X】按钮」（无点击/发起/提交动词）是断言，不进导出动作分支：
    翻成点击会真触发一次导出任务并白等（2026-11-02 真机实测）。有动作动词的
    句子照常走动作分支。"""
    assert rich.translate("在结果列表页查看右上角的【批量导出】按钮") is None
    body = _one("点击【批量导出】")
    assert "_click_named" in body   # 动作句不受守卫影响


def test_translate_returns_none_for_generic_steps():
    """通用动作不能被新模块抢走（否则点击/选择翻译会退化）。"""
    for step in ("点击【查询】", "在「车牌号」输入框输入「粤B12345」",
                 "选择「车牌颜色」为「黄绿色」", "上传该模板"):
        assert rich.translate(step) is None, step


def test_automatable_keywords_cover_new_actions():
    for step in ("切换至历史轨迹页签", "双击车辆卡片", "拖动时间轴",
                 "放大地图", "回放轨迹", "勾选车辆", "开启轨迹上图", "批量导出"):
        ok, reason = is_automatable({"测试步骤": "1、" + step})
        assert ok, (step, reason)


def test_skip_backend_and_export_comparison():
    ok, reason = is_automatable({"测试步骤": "1、核对接口返回的车辆状态与数据库落库记录一致"})
    assert not ok and "纯后端" in reason
    ok, reason = is_automatable({"测试步骤": "1、导出查询结果文件并逐行比对导出内容"})
    assert not ok and "比对" in reason
    # 有页面动作时不该被这两条规则误杀
    ok, _ = is_automatable({"测试步骤": "1、点击【批量导出】；2、查看导出文件下载成功"})
    assert ok


def test_generated_script_parses_with_mouse_blocks():
    """多行块（with/mouse/for）不能写坏缩进。"""
    cases = [{"用例标题": "【正向】轨迹回放与地图操作", "页面菜单": "批量查询-历史轨迹",
              "测试步骤": "1、切换至「历史轨迹」页签；2、勾选2台车辆；3、点击【批量导出】；"
                          "4、拖动时间轴滑块；5、放大地图；6、切换回放倍速为「2x」",
              "预期结果": "回放正常"}]
    script, skipped = generate(cases, "http://127.0.0.1:8081")
    assert not skipped
    ast.parse(script)
    for frag in ("_click_named(page,", "异步导出任务",
                 "page.mouse.down()", "page.mouse.wheel(0, -300)", 'name="2x"'):
        assert frag in script, frag


# ------------------------------------------------ 本轮批量修复（2026-10-27 晚）
def test_browser_refresh_is_not_a_page_button():
    """「点击浏览器刷新按钮」= page.reload()，绝不能生成 name="浏览器" 的点击。"""
    for step in ("点击浏览器刷新按钮重新加载页面", "点击【浏览器】刷新页面",
                 "刷新车辆查询页面"):
        body = _one(step)
        assert "page.reload()" in body, step
        assert 'name="浏览器"' not in body, step
        assert "TODO 手工补充" not in body, step


def test_fill_verb_colloquial_composite_step():
    """「输入X，车牌颜色填Y」：填-动词半句也要翻出来，不能整段落 TODO。"""
    body = _one("输入车牌号陕YH0009，车牌颜色填黄绿色")
    assert '_fill(page, "车牌号", "陕YH0009")' in body
    assert '_fill(page, "车牌颜色", "黄绿色")' in body
    assert "TODO 手工补充" not in body


def test_map_assertion_waits_and_keeps_empty_fallback():
    """地图异步渲染：断言前先 wait_for(visible, 15s)，消除 5s 误报。

    2026-10-29 阶段11：判据从 canvas 换成 `:visible` 的地图控件/容器（页面无 canvas，
    瓦片是 img），空态仍与「暂无轨迹数据」or_ 二选一。
    """
    body = _one("在地图上查看车辆定位")
    assert 'wait_for(state="visible", timeout=15000)' in body
    assert "a[class*='tianditu-map']" in body or "canvas:visible" in body
    assert 'page.get_by_text("暂无轨迹数据")' in body
    assert ":visible" in body


def test_bare_input_uses_fill_any():
    """没写字段名的输入：_fill_any 等首个可见 input，不再 locator('input').first。"""
    script, _ = generate([{"用例标题": "【正向】无字段名",
                           "测试步骤": "1、输入陕YH0009", "预期结果": "ok"}],
                         "http://127.0.0.1:9", "")
    assert "_fill_any(page" in script
    assert "locator('input').first.fill" not in script
