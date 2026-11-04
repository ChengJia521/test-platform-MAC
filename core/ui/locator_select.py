"""下拉取值：原生 select / uView 自定义容器（从 locator_blocks.py 拆出）。

拼进生成的脚本时与 locator_blocks 的其余 helper 同处一个命名空间，
所以这里可以直接调用 _field / _vis_first / _settle_click。
"""

SELECT_HELPERS = '''
def _select_value(page, label, value) -> None:
    """下拉取值：原生 select 用 select_option，自定义下拉点开再点选项。

    uView 的 u-select 这类自定义下拉：可见可点的是 div 容器，内层 input 是
    visibility:hidden —— 按 input 定位必超时。映射表记了容器
    （role=select-container + cls）就先点容器 → 等弹出层 → 点选项；容器这条路
    失败再退回原逻辑，两条都不通时报「容器 + 面板状态」的可读错误。
    入口重置本步累计定位预算（_loc_budget_begin），下拉各等待取剩余预算。
    """
    _loc_budget_begin()
    entry = _sel_get(label)
    if str(entry.get("role") or "") == "select-container":
        try:
            _pick_container(page, label, value, entry)
            return
        except Exception as e:                     # noqa: BLE001
            err = e
        try:                                       # 容器失效（改版）→ 退回原逻辑
            _select_plain(page, label, value)
            return
        except Exception:                          # noqa: BLE001
            raise AssertionError(str(err)) from None
    _select_plain(page, label, value)


def _pick_err(page, label, value, cls, why) -> str:
    """失败诊断：容器选择器、有无下拉弹出层、页面文案前 80 字，一眼定位。"""
    panel = "未知"
    try:
        panel = ("有" if page.locator(
            ".u-select__popper,.u-select-dropdown,.u-action-sheet,.u-picker,"
            ".el-select-dropdown,.ant-select-dropdown").first.is_visible()
            else "无")
    except Exception:                              # noqa: BLE001
        pass
    exp = "?"
    try:
        exp = str(page.locator('[role="combobox"][aria-expanded]').first
                  .get_attribute("aria-expanded") or "?")
    except Exception:                              # noqa: BLE001
        pass
    body = "（取不到）"
    try:
        body = str(page.locator("body").inner_text(timeout=2000))[:80]
        body = body.replace("\\n", " ")
    except Exception:                              # noqa: BLE001
        pass
    return ("下拉「%s」选「%s」失败：%s；容器 class=%s；下拉弹出层=%s"
            "（combobox aria-expanded=%s）；页面文案：%s"
            % (label, value, why, cls or "（表里没记）", panel, exp, body))


def _pick_container(page, label, value, entry) -> None:
    """点自定义下拉容器 → 等弹出层出现 → 点选项（取 last 防误点页面同文本文本）。"""
    root = _sel_frame(page, entry)
    cls = _css_text(entry.get("cls") or "")
    box = None
    cands = []
    if cls:
        cands.append('[class~="%s"]' % cls)
        cands.append(cls if cls.startswith(".") else "." + cls)
    for sel in cands:
        box = _vis_first(root.locator(sel))
        if box is not None:
            break
    if box is None:
        raise AssertionError(_pick_err(page, label, value, cls, "容器未找到"))
    # uView 的点击热区是 .u-select__wrapper（tooltip 触发器）：点外层 div 的
    # 中心可能落在 padding 上、事件不经过触发器，面板根本不弹。
    target = box
    try:
        target = _vis_first(box.locator(".u-select__wrapper")) or box
    except Exception:                              # noqa: BLE001
        pass
    try:
        target.click()
    except Exception as e:                         # noqa: BLE001
        raise AssertionError(_pick_err(page, label, value, cls,
                                       "容器点击失败(%s)" % e)) from None
    # 必须等弹出层出现再点选项：遮罩/动画期间点选项会被面板挡住。
    # 一个选择器一次等 5 秒（受本步定位预算封顶），不逐个试——否则全不存在时又是 30 秒。
    try:
        root.wait_for_selector(
            ".u-select__popper,.u-select-dropdown,.u-action-sheet,.u-picker,"
            ".el-select-dropdown,.ant-select-dropdown",
            state="visible", timeout=_loc_left_ms(5000))
    except Exception:                              # noqa: BLE001
        pass
    # uView 的选项自带 role=option；没有再用文本兜（弹层里取 last）。
    for loc in (root.get_by_role("option", name=value).last,
                root.get_by_text(value, exact=True).last):
        try:
            loc.wait_for(state="visible", timeout=_loc_left_ms(5000))
            loc.click(timeout=_loc_left_ms(_TIMEOUT_ACTION))
            _settle_click(page)
            return
        except Exception:                          # noqa: BLE001
            continue
    raise AssertionError(_pick_err(page, label, value, cls,
                                   "选项「%s」未出现" % value))


def _select_plain(page, label, value) -> None:
    """下拉取值原逻辑：原生 select 用 select_option，通用自定义下拉点开再点选项。"""
    box = _field(page, label, kind="select")
    tag = ""
    try:
        tag = str(box.evaluate("el => el.tagName") or "").lower()
    except Exception:
        tag = ""
    if tag == "select":
        for kwargs in ({"label": value}, {"value": value}):
            try:
                box.select_option(**kwargs)
                return
            except Exception:
                continue
        raise AssertionError("下拉「%s」里没有选项「%s」" % (label, value))
    box.click()
    options = (page.get_by_role("option", name=value),
               page.get_by_role("listitem", name=value),
               page.get_by_text(value, exact=True))
    for opt in options:
        try:
            if opt.count():
                opt.first.click()
                return
        except Exception:
            continue
    raise AssertionError("点开下拉「%s」后找不到选项「%s」" % (label, value))
'''