"""canvas 呈现层证据 helper：注入生成脚本的源码块（与 locator_actions 同机制）。

为什么只截图、不做语义断言：画布内容（图标/浮窗/播放控件）不是 DOM，
Playwright 断言不到，硬断言只会 30 秒超时假失败（2026-11-01 全量 4 条同源失败）。
这里提供的是「结构性可见断言 + 截图存证」：画布元素存在、有尺寸、截图落盘，
语义真值留给人工比对（配合待确认清单回流）。
"""

CANVAS_HELPERS = '''
# —— canvas 呈现层证据（通用层）：画布结构断言 + 截图存证 ——
def _canvas_el(page):
    """取当前页第一个可见且有实际尺寸的 canvas；没有返回 None。"""
    loc = page.locator("canvas")
    try:
        n = loc.count()
    except Exception:                          # noqa: BLE001
        return None
    for i in range(min(n, 8)):
        el = loc.nth(i)
        try:
            if not el.is_visible():
                continue
            box = el.bounding_box()
            if box and box.get("width", 0) > 40 and box.get("height", 0) > 40:
                return el
        except Exception:                      # noqa: BLE001  元素分离/上下文销毁
            continue
    return None


def _visual_layer(page):
    """呈现层容器：优先 canvas，其次瓦片图层容器（部分实现不产生 canvas 元素）。"""
    loc = page.locator("canvas:visible, [class*='map']:visible").first
    try:
        if loc.count():
            return loc
    except Exception:                          # noqa: BLE001  元素分离
        pass
    return None


def _expect_visual_rendered(page, timeout=12000):
    """结构断言：呈现层容器已渲染（可见 + 有实际尺寸）。

    画布里画的是什么 Playwright 断不到（不是 DOM），但「容器渲染出来没有」是
    可判定的真值：白屏/未初始化时容器不可见或尺寸为 0，这条会真失败。
    语义真值（图标位置、浮窗字段、样式差异）由 `_canvas_shot` 的截图人工比对。
    """
    loc = _visual_layer(page) or page.locator("canvas, [class*='map']").first
    expect(loc).to_be_visible(timeout=timeout)
    box = loc.bounding_box()
    assert box and box.get("width", 0) > 100 and box.get("height", 0) > 100, \
        "呈现层容器尺寸异常：%s（疑未渲染）" % (box,)


def _canvas_tag(default="canvas"):
    """截图文件名标签：优先用 pytest 当前用例名（运行时环境变量），保底 default。"""
    raw = str(os.environ.get("PYTEST_CURRENT_TEST") or default)
    name = raw.split(" ")[0].split("::")[-1]
    if name.endswith(".py"):
        name = name[:-3]
    return "".join(c if (c.isalnum() or c in "_-") else "_" for c in name)[-70:]


def _canvas_shot(page, tag=""):
    """canvas 截图存证：screenshots/canvas-<tag>__<时分秒>.png。

    页面没有可见 canvas → 退化为整页截图（仍是证据）。返回落盘路径，失败返回 ""。
    本函数只采集证据、不做判定：画布里画了什么由人工比对（语义断言由人工核验）。
    """
    el = _canvas_el(page)
    path = os.path.join(_SCREENSHOT_DIR,
                        "canvas-%s__%s.png" % (_canvas_tag(tag or "step"),
                                               time.strftime("%H%M%S")))
    try:
        os.makedirs(_SCREENSHOT_DIR, exist_ok=True)
        (el or page).screenshot(path=path)
        return path
    except Exception:                          # noqa: BLE001  截图失败不阻断步骤
        return ""


'''
