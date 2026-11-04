"""地图 / 拖动 / 缩放 / 回放 / 勾选：画布与开关类动作的翻译规则。

从 action_map.py 拆出（单文件 ≤300 行约定）。这些动作的共同点：定位器不在
「按钮文字」上——地图是 canvas、显隐是 role=switch、回放要按倍速枚举，
所以单独一册，改地图/回放相关规则不用碰点击族。
"""

from __future__ import annotations

import re

from core.ui.action_lexicon import (_CN_NUM, _KEEP_VERBS, _PLATE_IN_STEP,  # noqa: F401
                                    _after, _count, _names, _noisy, _one_name,
                                    _ordinal, _q, _rest)
from core.ui import selectors as _sel

def _drag(s: str):
    """拖动时间轴/滑块：按元素包围盒中点为起点，横向拖 dx。"""
    if re.match(r"^(点击|双击|勾选)", s):
        return None
    m = re.search(r"(?:拖动|拖拽|拖拉)", s)
    if not m:
        return None
    names = [x for x in _names(s) if not _noisy(x)]
    target = names[-1] if names else ""
    if target and any(k in target for k in ("时间轴", "进度", "滑块", "轴")):
        target = ""                       # 时间轴/滑块统一用 role=slider
    locator = (f'page.get_by_text({_q(target)}).first' if target
               else 'page.get_by_role("slider")')
    dx = -160 if re.search(r"向左|左拖|回退|前移|向前拖", s) else 160
    head = (f'    _handle = {locator}'
            + ("" if locator.endswith(".first") else ".first"))
    return [head,
            '    _box = _handle.bounding_box() or '
            '{"x": 0, "y": 0, "width": 0, "height": 0}',
            '    page.mouse.move(_box["x"] + _box["width"] / 2, '
            '_box["y"] + _box["height"] / 2)',
            '    page.mouse.down()',
            f'    page.mouse.move(_box["x"] + _box["width"] / 2 + {dx}, '
            '_box["y"] + _box["height"] / 2, steps=10)',
            '    page.mouse.up()'], _after(s, m)


def _zoom(s: str):
    """地图缩放：滚轮在视口中心滚动（负值放大、正值缩小）。"""
    if re.match(r"^(点击|双击|勾选)", s):
        return None
    m = re.search(r"放大|拉近|缩小|拉远|缩放", s)
    if not m:
        return None
    if not (re.search(r"地图|滚轮|比例|层级|视图|画面", s) or _names(s)):
        return None
    dy = 300 if re.search(r"缩小|拉远", s) else -300
    return ['    _vp = page.viewport_size or {"width": 1280, "height": 720}',
            '    page.mouse.move(_vp["width"] / 2, _vp["height"] / 2)  # 地图中心',
            f"    page.mouse.wheel(0, {dy})"], ""


def _playback(s: str):
    """回放/播放/暂停/倍速：倍速优先按按钮名，写明下拉框才用 select_option。"""
    if re.match(r"^(查看|校验|验证|确认)", s):
        return None
    m = re.search(r"回放|播放|暂停|倍速|速度|快进", s)
    if not m:
        return None
    names = [x for x in _names(s) if not _noisy(x)]
    if re.search(r"倍速|速度", s):
        val = names[-1] if names else ""
        if val and re.search(r"下拉|选择框|下拉框", s):
            return [f'    _ready(page.get_by_label("播放速度")).select_option({_q(val)})'], ""
        if val:
            return [f'    _ready(page.get_by_role("button", name={_q(val)})).click()  # 倍速'], ""
        return ['    _ready(page.get_by_role("button", name="倍速")).click()'], ""
    name = names[-1] if names else ("暂停" if "暂停" in s else "播放")
    # 回放/播放是原子动作：后面的「开始回放/观察轨迹」不是新动作，不重复翻。
    return [f'    _ready(page.get_by_role("button", name={_q(name)})).click()'], ""


def _check(s: str):
    """勾选/取消勾选：写数量就按复选框顺序勾前 N 个，写名字就按名字勾。

    「勾选**显隐开关**」是例外：它不是复选框，是车辆卡片上的开关键。
    真机证据（probe_stage9，2026-10-29）：结果列表页 6~8 辆车时
    `get_by_role("switch")` 有 6/8 个（每车一个），而 checkbox 只有 7/9 个
    （「全选」+ 卡片勾选）。按 checkbox 猜必然 15s 空等失败（run 192751 test_78/79）。
    """
    m = re.search(r"(取消勾选|去掉勾选|勾选|勾上|打勾)", s)
    # 「在历史轨迹结果列表页选中1辆车的卡片」：动词是「选中」不是「勾选」，目标在
    # 结果卡片里。原来落到「TODO 手工补充」（run 20261029-201017 test_04 步骤07）→
    # 后面「第2辆车」的开关点了也是 1 条轨迹，预期「2条轨迹」必然对不上。
    if not m and re.search(r"选中", s) and re.search(r"卡片|条目|列表项", s):
        idx = _ordinal(s) or _count(s) or 1
        # 尾部的「N 辆车卡片」是量词，不是序数：_ordinal 只认「第N」，这里取到 N 即第 N 个
        return [f'    _ready(page.locator("div.result-item label.u-checkbox").nth({idx - 1})).click()'
                "  # 结果卡片的勾选框（div.result-item 取自 probe_stage9 真机快照）"], \
            _rest(_after(s, re.search(r"选中", s)))
    if not m:
        return None
    act = "uncheck" if m.group(1).startswith(("取消", "去掉")) else "check"
    if re.search(r"显隐|开关", s):
        # 「第2辆车」优先按**序数**点单个（`_count` 会把「第2辆」误读成「一共 2 台」
        # → 连点前两个开关，把第 1 辆又关掉；真机用例「再勾选显隐开关选中第2辆车」
        # 就要求只点第 2 个）。
        # 点的是**外层 div.u-switch**：真机 probe_stage9 实测 6 个
        # `input.u-switch__input` 全部 not visible（uView 把真实 input 藏起来），
        # 而 6 个 `div.u-switch` 全可见 → 按 role=switch 点必然 15s 空等
        # （run 20261029-200527 test_78/79）。
        idx = _ordinal(s)
        # 「尝试勾选第6辆车」：预期就是「点不到/不可勾选」（至多5条轨迹上图），
        # 用 `_try_click` 容错，别把一条**预期失败**的动作变成用例失败
        # （run 20261029-202019 test_05 步骤03 干等 15s）。
        tol = bool(re.search(r"尝试|试勾选|试操作|试图", s))
        if idx:
            call = (f'_try_click(page.locator("{_SW}").nth({idx - 1}))' if tol else
                    f'_ready(page.locator("{_SW}").nth({idx - 1})).click()')
            return [f"    {call}"
                    "  # 显隐开关：点可见的 div.u-switch（input 是隐藏的）"], \
                _rest(_after(s, m))
        n = _count(s)
        if n >= 2:
            word = "关闭" if act == "uncheck" else "打开"
            return [f'    for _i in range({n}):  # 逐个{word} {n} 台车的轨迹显隐',
                    f'        _ready(page.locator("{_SW}").nth(_i)).click()'], \
                _rest(_after(s, m))
        return [f'    _ready(page.locator("{_SW}").first).click()'
                "  # 显隐开关：点可见的 div.u-switch（input 是隐藏的）"], \
            _rest(_after(s, m))
    n = _count(s)
    names = [x for x in _names(s) if not _noisy(x)]
    if n >= 2:
        return [f'    for _i in range({n}):  # 依次勾选前 {n} 项',
                f'        _ready(page.get_by_role("checkbox").nth(_i)).{act}()'], _rest(_after(s, m))
    if names:
        return [f'    _ready(page.get_by_role("checkbox", name={_q(names[-1])})).{act}()'], \
            _rest(_after(s, m))
    return [f'    _ready(page.get_by_role("checkbox").first).{act}()'
            "  # 勾选首个复选框，多项请改用 nth()"], ""


# 显隐开关的可点层：真机 probe_stage9 实测，`get_by_role("switch")` 命中的是 uView
# 藏起来的 `<input class="u-switch__input">`（6/6 not visible），外层 `div.u-switch`
# 6/6 可见 → 只能点外层（run 20261029-200527 test_78/79 卡在这）。
# 必须带 `:visible`：`_ready()` 内部用 `loc.wait_for()`，多元素定位器会被 Playwright
# 折成 `.first`——页面上只要有一个隐藏的 div.u-switch（比如别的面板留着的开关），
# 等它就 15s 超时，后面的 nth(_i) 根本没机会点（run 20261029-201017 test_05 实证）。
_SW = "div.u-switch:visible"

# 地图是 canvas 异步渲染：断言前先等 10 秒（5 秒经常不够，2026-10-27 test_21
# 在 5s expect 上误报），等不到才判失败——报错也更晚出现、截图更完整。
# 空态兼容（run 20261029-165524 test_02）：无轨迹时段地图不渲染 canvas，
# 页面显示空态文案 → canvas 与「暂无轨迹数据」二选一先到先等（probe_stage7b 实证）。
# 必须 `:visible` + 换判据（run 20261029-210009 test_52 实证两次）：
#   ① 天地图是多图层渲染，`locator("canvas").first` 抓到离屏 canvas → 地图画出来了仍等超时；
#   ② 21:59 复跑 aria 快照里**根本没有 canvas 元素**（地图是 img 瓦片），直接
#      「element(s) not found」。可用的稳定锚点是天地图控件
#      （`tianditu-map-canvas__zoom-btn` 缩放按钮 + 比例尺「3 公里 2 英里」，
#      probe_stage10c 按钮盘点与 aria 快照都证实）。
# 断的是「地图容器/控件已就绪」，不是「轨迹画出来了」——轨迹是 img 瓦片渲染，
# DOM 层拿不到点线，这一点写进 note 不装作断到了。
# 属性值用单引号包（CSS 合法），避免生成脚本时双引号与 Python 字面量打架。
_MAP_SEL = "[class*='tianditu-map']:visible, canvas:visible"
_MAP_BOX = ('    page.locator("%s").first.or_(page.get_by_text("暂无轨迹数据")).first'
            '.wait_for(state="visible", timeout=15000)'
            '  # 地图控件/容器 或 空态文案，二选一先到先等\n'
            '    expect(page.locator("%s").or_(page.get_by_text("暂无轨迹数据"))'
            '.first).to_be_visible()  # 有图断地图控件，空态断文案' % (_MAP_SEL, _MAP_SEL))


def _map(s: str):
    """地图/上图/轨迹/显隐开关：开关按数量逐个点，纯查看就断言地图容器可见。"""
    if not re.search(r"地图|上图|图层|显隐|热力|测距|测面|轨迹", s):
        return None
    m = re.search(r"显隐|开关|上图|图层", s)
    n = _count(s)
    if m and n and re.search(r"开启|打开|勾选|切换|逐个|依次", s):
        return [f'    for _i in range({n}):  # 逐个打开 {n} 台车的轨迹显隐',
                f'        _ready(page.locator("{_SW}").nth(_i)).click()'], \
            _rest(_after(s, m))
    if re.search(r"地图|上图|图层", s):
        return [_MAP_BOX], (s[m.end():] if m else "")
    return None


# ------------------------------------------------------------------ 结果卡片
# 车牌文本形态（省份简称汉字 + 字母 + 4~6 位字母数字），与 locator_click 的
# _PLATE_TEXT_RE 同口径——写明车牌的步骤按车牌点，写「任一」的走首张卡片。


