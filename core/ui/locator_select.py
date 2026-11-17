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


def _click_option(page, value) -> bool:
    """在下拉**弹层**里点选项；点到了返回 True。

    为什么必须限定弹层（真机 2026-11-13 冷链）：
    - 弹层是挂在 body 下的 portal，**不在原控件容器内** → 找选项不能用
      容器限定（限定了就永远找不到，报「选项未出现」，真机实测）；
    - 但也不能全页按文本找（表格里可能有同名字段值）→ 优先在可见的
      弹层容器内找，找不到再退回 page 级「可见 + 精确文本」。
    """
    # ① role 优先（page 级，与既有口径一致）：选项自带 role=option/listitem。
    for how, loc in (("role=option", page.get_by_role("option", name=value)),
                     ("role=listitem", page.get_by_role("listitem", name=value))):
        try:
            if not loc.count():
                continue
            loc.last.wait_for(state="visible", timeout=_loc_left_ms(3000))
            loc.last.click(timeout=_loc_left_ms(_TIMEOUT_ACTION))
            _settle_click(page)
            return True
        except Exception:                  # noqa: BLE001
            continue
    # ② 可见弹层内的同名文本（uView 的选项没有 role 时走这条）。
    #    弹层是挂在 body 下的 portal，不在原控件容器内 → 必须 page 级找。
    panels = (".u-select-dropdown", ".u-select__popper", ".u-action-sheet",
              ".u-picker", ".el-select-dropdown", ".ant-select-dropdown")
    for sel in panels:
        try:
            panel = page.locator(sel)
            if not panel.count():
                continue
            for pi in range(panel.count()):
                pnl = panel.nth(pi)
                try:
                    if not pnl.is_visible():
                        continue
                except Exception:          # noqa: BLE001
                    continue
                try:
                    loc = pnl.get_by_text(value, exact=True)
                    if not loc.count():
                        continue
                    loc.last.wait_for(state="visible",
                                      timeout=_loc_left_ms(3000))
                    loc.last.click(timeout=_loc_left_ms(_TIMEOUT_ACTION))
                    _settle_click(page)
                    return True
                except Exception:          # noqa: BLE001
                    continue
        except Exception:                  # noqa: BLE001
            continue
    # ③ 兜底：page 级精确文本。**必须排除表格/列表里的同名数据**——真机
    #    2026-11-13 真机：某个选项在全页 13 处（前几处是表格单元格的
    #    cell-ellipsis），另一个选项 6 处全是表格里的状态标签 → 点它们
    #    等于点了表格，选项根本没选中。这里只认「不在表格/列表容器里」的。
    try:
        loc = page.get_by_text(value, exact=True)
        for i in range(loc.count() - 1, -1, -1):
            el = loc.nth(i)
            try:
                if not el.is_visible():
                    continue
                if el.evaluate(
                        "e=>!!e.closest('td,th,[class*=cell],[class*=table],"
                        "[class*=list],[role=row]')"):
                    continue
                el.click(timeout=_loc_left_ms(_TIMEOUT_ACTION))
                _settle_click(page)
                return True
            except Exception:              # noqa: BLE001
                continue
    except Exception:                      # noqa: BLE001
        pass
    return False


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
    # 选项在**弹层**里，而弹层是挂在 body 下的 portal（不在 root 内）→
    # 必须按 page 级找，并优先限定在可见弹层容器内（避免点到表格里的同名字）。
    if _click_option(page, value):
        return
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
    # 自定义下拉：可见可点的是**容器**，不是里面那个 input（uView 的 input
    # visibility:hidden，点它没反应）。点容器 → 等弹出层 → 点选项。
    target = box
    for sel in (".u-select__wrapper", ".el-select__wrapper",
                ".el-select__selection", "[class*='select__wrapper']"):
        try:
            got = _vis_first(box.locator(sel))
            if got is not None:
                target = got
                break
        except Exception:                          # noqa: BLE001
            continue
    try:
        target.click(timeout=_loc_left_ms(_TIMEOUT_ACTION))
    except Exception:                              # noqa: BLE001
        # 容器点不动就派发事件（uView 的 @click 照样响应）
        try:
            target.dispatch_event("click")
        except Exception:                          # noqa: BLE001
            raise AssertionError("点开下拉「%s」失败" % label) from None
    # 必须等弹出层出现再点选项：遮罩/动画期间点选项会被面板挡住。
    try:
        page.wait_for_selector(
            ".u-select__popper,.u-select-dropdown,.u-action-sheet,.u-picker,"
            ".el-select-dropdown,.ant-select-dropdown",
            state="visible", timeout=_loc_left_ms(5000))
    except Exception:                              # noqa: BLE001
        pass
    if _click_option(page, value):
        return
    # 2026-11-17 冷认真机：「仓库所属」这类字段其实是 **radio 组**
    # （u-radio-group，label 用 for 关联），点容器根本不弹层、选项文案就在
    # 字段容器里——按文案点一次即可。只在下拉选项没出现时兜底，常规下拉不变。
    # 注意不能用 _loc_left_ms：走到这里时本步定位预算通常已被前面的
    # 5s 弹层等待吃干，剩余预算会返回 1ms → 兜底分支秒失败（实测）。
    _lb = globals().get("_label_box")      # locator_label 的结构兜底，可能未注入
    for _scope in (box, _lb(page, label) if _lb else None):
        if _scope is None:
            continue
        try:
            _scope.get_by_text(value, exact=True).first.click(timeout=3000)
            return
        except Exception:                          # noqa: BLE001  换下一个作用域
            continue
    raise AssertionError("点开下拉「%s」后找不到选项「%s」" % (label, value))
'''