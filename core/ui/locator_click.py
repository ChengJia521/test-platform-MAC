"""点击/步骤骨架 helpers（从 locator_blocks.py 拆出），生成的脚本里同命名空间。

本块解决 2026-10-27 复盘出的四条「能跑但跑不对」问题：

1. **每步强制等待**：所有动作前统一过 `_ready(loc)`（可见 + 可交互），
   动作后统一 `_settle_click(page)`（networkidle + loading 消失）。生成器
   不再产出裸 `.click()` / `.fill()`——`core/ui/step_guard.audit()` 会逐行拦。
2. **语义定位优先**：`_click_named` 的定位顺序是
   role → label → text → title/aria → CSS；CSS 只在语义全灭时兜底，
   并在 `_CSS_FALLBACKS` 里留痕（失败时打印，生成时也加 `# fallback-css` 注释）。
3. **干扰项**：`_dismiss_overlays` 关可见弹窗、`_loading_gone` 等 loading 遮罩，
   `_settle_click` 里串起来。
4. **步骤模块化**：`_run_step(no, title, fn)` 把单步包成「失败信息带步骤号」。
"""

CLICK_HELPERS = '''
# --------------------------------------------------------------- 动作骨架
# 统一超时（脚本头部还会 page.set_default_timeout(_TIMEOUT_ACTION)）。
_TIMEOUT_ACTION = 30000
_TIMEOUT_READY = 15000
# 只在语义定位全灭、退到 CSS 兜底时记一条，失败报告里能看到「这步是猜的」。
_CSS_FALLBACKS = []

# 常见 loading 遮罩：后台系统几乎都有一层，点完立刻断言会读到上一屏数据。
_LOADING_CSS = (".u-loading", ".el-loading-mask", ".ant-spin-spinning",
                "[class*=loading-mask]", "[class*=spinner]")
# 弹窗/提示的关闭点：只在自动弹出的提示框上点，不碰业务主弹窗的表单。
_OVERLAY_CSS = (".u-modal__headerbtn", ".u-dialog__headerbtn",
                ".el-dialog__headerbtn", ".ant-modal-close",
                ".u-toast", ".el-message", "[role=alert]")


def _loading_gone(page, timeout: int = 5000) -> None:
    """等 loading 动画消失；不出现就直接返回，长轮询页面超时也不算失败。"""
    for css in _LOADING_CSS:
        try:
            loc = page.locator(css).first
            if loc.count() and loc.is_visible():
                loc.wait_for(state="hidden", timeout=timeout)
        except Exception:
            continue


def _dismiss_overlays(page) -> None:
    """关掉可见的提示框/轻提示，避免它盖住下一步的按钮（点了等于没点）。"""
    _loading_gone(page)
    for css in _OVERLAY_CSS:
        try:
            loc = page.locator(css).first
            if loc.count() and loc.is_visible():
                loc.click(timeout=2000)
                page.wait_for_timeout(200)
        except Exception:
            continue


def _ready(loc, state: str = "visible"):
    """动作前统一等待目标可交互：可见（文件框用 attached）→ 未被禁用。

    生成器把每个动作都写成 `_ready(<locator>).click()`，杜绝「裸 .click() 直落」
    ——目标还没渲染出来就点，Playwright 只能干等默认超时（30 秒一条）。
    """
    try:
        loc.wait_for(state=state, timeout=_loc_left_ms(_TIMEOUT_READY))
    except Exception as e:
        raise AssertionError("等待目标可交互失败（state=%s）：%s" % (state, e)) from None
    if state == "visible":
        try:
            if not loc.is_enabled():
                raise AssertionError("目标已可见但处于禁用态，不能操作")
        except AssertionError:
            raise
        except Exception:
            pass
    return loc


def _settle_click(page) -> None:
    """点完等网络空闲 + loading 消失再返回：菜单/查询类按钮点完立刻断言会读到旧数据。"""
    try:
        page.wait_for_load_state("networkidle", timeout=5000)
    except Exception:
        pass                    # 长轮询页面永远不 idle，超时不算失败
    _loading_gone(page)


def _run_step(no, title, fn, page=None) -> None:
    """单步执行：失败信息带步骤号与原步骤文案，报告里直接看出断在第几步。

    每步开头重置定位预算：`UI_LOCATOR_BUDGET_MS` 的口径本来就是「**单步**累计
    预算」，此前只在 `_goto` 重置，导致一条用例前半段（查询等待 + 断言）吃满 45s
    后，后面每一步的定位都只拿到 1ms → `Locator.wait_for: Timeout 1ms exceeded`
    （2026-10-29 收官 test_05/#85 步骤 02 实测：上一屏明明有【查看明细】）。
    """
    try:
        _loc_budget_begin()
        fn(page) if page is not None else fn()
    except Exception as e:
        raise AssertionError("步骤 %s 失败（%s）：%s" % (no, title, e)) from e


def _click_roles(name) -> list:
    """点击用的 role 顺序：映射表记的真实 role 排第一，其余按常见顺序兜底。

    表里的 role 只有「点得动」的才采纳（textbox/combobox 之类点了等于没点）。
    """
    first = str(_sel_get(name).get("role") or "")
    roles = [first] if first in _CLICK_ROLES else []
    return roles + [r for r in _CLICK_ROLES if r not in roles]


def _icon_css(entry) -> list:
    """图标按钮的 CSS 候选：title / aria-label / 容器类 / 图标类名。

    语义定位（role/label/text）对无文本图标必然全灭，这层是最后的兜底。
    """
    out = []
    for k in ("title", "aria_label"):
        v = str(entry.get(k) or "").strip()
        if v:
            out.append('[%s="%s"]' % (k, _css_text(v)))
    cls = str(entry.get("cls") or "").strip()
    if cls:
        out += ['[class~="%s"]' % _css_text(cls),
                cls if cls.startswith(".") else "." + _css_text(cls)]
    name = str(entry.get("name") or "").strip()
    if name and all(c.isascii() and (c.isalnum() or c in "-_") for c in name):
        out += ['[class~="%s"]' % _css_text(name), "." + _css_text(name)]
    return out


def _click_named(page, name, role: str = "") -> None:
    """语义优先点击：role → label → text → title/aria → CSS 兜底。

    踩过（2026-10-27）：
    - 侧边栏「车辆查询」是 li[role=menuitem]，旧版默认 role="tab" → count=0 白等 30 秒；
    - 名字匹配必须先 exact 再子串：`get_by_role(name="查询")` 会先命中
      「开启批量查询」图标按钮，弹出批量弹窗，后面的【查看明细】永远等不到；
    - 图标按钮（🔍）没有文本，语义层必然全灭 → 只有这时才用侦察记的 cls 走 CSS，
      并在 `_CSS_FALLBACKS` 留痕（失败时打印「这步是 CSS 猜的」）。

    本步累计定位预算在入口重置：链内每个动作的等待/点击超时都取剩余预算
    （_loc_left_ms），预算耗尽跳过重试轮、直接进降级链/产物，不再逐级叠满超时。
    """
    # 【查看结果】是幂等入口（弹窗自动关闭后按钮消失、结果列表已在），也是**等异步查询
    # 结束**的闸门；判据与留痕都在 locator_try._skip_if_done
    # （真机 run 210009/221005/223013 test_52、224405 test_54）。
    # 必须排在 `_loc_budget_begin()` 之前：那段等「数据结果查询中」的最多 120 秒，
    # 先开预算会把它算进本步定位预算，等待结束后链内只剩 0ms 可用。
    if _skip_if_done(page, name):
        return
    _loc_budget_begin()
    roles = [role] if role else []
    roles += [r for r in _click_roles(name) if r not in roles]
    entry = _sel_get(name)
    root = _sel_frame(page, entry)
    tried = []

    # 链头：KB 回放 / CACHE 里的定位器复核可见就直接点（页面变了会复核失败）。
    got, _lvl = _resolve_entry(page, "click", name)
    if got is not None:
        try:
            _ready(got).click(timeout=_loc_left_ms(_TIMEOUT_ACTION))
            _settle_click(page)
            return
        except Exception:                          # noqa: BLE001  补丁过期 → 走全链
            pass

    def _hit(loc, how: str, level: str = "L1") -> bool:
        got2 = _vis_first(loc, strict=True)
        if got2 is None:
            return False
        # 层级留痕：CSS 兜底由调用点单独标 L1-css（语义层全灭才算 CSS）。
        _loc_record(_loc_key(page, "click", name), level, how)
        _ready(got2).click(timeout=_loc_left_ms(_TIMEOUT_ACTION))
        _settle_click(page)
        return True

    _name_variants = _name_candidates(name)

    def _attempt() -> bool:
        # ① role（映射表记的真实 role 排最前，其余按常见顺序）
        for exact in (True, False):
            for one in roles:
                for nm in _name_variants:
                    try:
                        if _hit(root.get_by_role(one, name=nm, exact=exact), "role"):
                            return True
                    except Exception:
                        tried.append("role=%s" % one)
        # ② label（表单字段旁的按钮/链接偶尔带 label）
        for nm in _name_variants:
            try:
                if _hit(root.get_by_label(nm), "label"):
                    return True
            except Exception:
                tried.append("label")
        # ③ text（先精确再子串）
        for exact, nm in [(e, n) for e in (True, False) for n in _name_variants]:
            try:
                if _hit(root.get_by_text(nm, exact=exact), "text"):
                    return True
            except Exception:
                tried.append("text")
        # ④ title / aria-label
        for attr in ("title", "aria-label"):
            try:
                if _hit(root.locator('[%s*="%s"]' % (attr, _css_text(name))), attr):
                    return True
            except Exception:
                tried.append(attr)
        # ⑤ CSS 兜底        # ⑤ CSS 兜底：只在图标按钮（kind=icon-btn，语义层天然无文本）上启用
        if str(entry.get("kind") or "") == "icon-btn":
            for sel in _icon_css(entry):
                try:
                    if _hit(root.locator(sel), "css", "L1-css"):
                        _CSS_FALLBACKS.append(name)
                        return True
                except Exception:
                    continue
        return False

    if _attempt():
        return
    # 预算耗尽：跳过「等 2 秒重试」与「错误态再试」两轮，直接进降级链/产物，
    # 不再逐级各试满超时（被遮罩时一轮就能吃掉 30s）。
    note = ""
    if not _loc_exhausted():
        # 刚点完查询/切了面板，目标按钮常要 1-2 秒才渲染：等 2 秒再试一轮。
        try:
            page.wait_for_timeout(2000)
        except Exception:
            pass
        if _attempt():
            return
        # 页面错误态（接口报错后出现【重试】）：再给最后一次机会，仍失败把「重试可见」
        # 写进报错——一眼看出是接口挂了而不是定位器错了。
        try:
            if _vis_first(root.get_by_text("重试", exact=True), strict=True) is not None:
                page.wait_for_timeout(2000)
                if _attempt():
                    return
                note = "；页面处于错误态（重试可见，接口可能报错）"
        except Exception:
            pass
    # 同义词 / 开闸：用例叫法 ≠ 页面文案（「取消」→【返回】），或按钮在弹窗里
    # 要先点开前置按钮才渲染（【开始查询】在「数据校验」弹窗内）。
    # 命中必须 warn 留痕，不许静默换词（见 core/ui/element_names.py）。
    if _click_alias(page, name):
        return
    # 降级链：L2 contains → L2.5 结构相似度 → L3S 唯一结构 → L4 坐标（默认关）。
    got, lvl = _resolve_exit(page, "click", name, "click")
    if got is not None:
        try:
            _ready(got).click(timeout=_loc_left_ms(_TIMEOUT_ACTION))
            _settle_click(page)
            return
        except Exception:                          # noqa: BLE001  落产物报真错
            pass
    if lvl == "L4":                                # 坐标点击已在链内执行
        return
    _loc_fail(page, "click", name,
               "role=%s / label / text / title-aria%s%s → L2/L2.5/L3S%s"
               % ("/".join(roles), "/css" if entry else "", note,
                  "/L4" if UI_L4 else ""))


# 结果列表页的结果卡片：以「车牌号 颜色 定位时间」文本行呈现，**没有独立可点
# class**（probe_stage7b 实证：[class*=card] 只命中左侧表单容器且不可点），
# 所以只能按车牌文本形态定位。车牌 = 省份简称汉字 + 字母 + 4~6 位字母数字。
_PLATE_TEXT_RE = re.compile(r"[\u4e00-\u9fa5][A-Z][A-Z0-9]{4,6}")


def _click_first_card(page) -> None:
    """点结果列表页首张结果卡片（按车牌文本），进该车结果详情页。

    用例写「选中任一车辆的结果卡片」时用：写明具体车牌的步骤走 _click_named。
    反馈弹窗退场后列表才可点，先等一拍再找；点名要求节点文本就是车牌
    （整行容器里另有颜色/时间），找不到就报真错，不静默乱点。
    """
    page.wait_for_timeout(1200)      # 等结果列表渲染、反馈弹窗退场
    loc = page.get_by_text(_PLATE_TEXT_RE)
    cand = None
    for i in range(min(loc.count(), 12)):
        el = loc.nth(i)
        try:
            if not el.is_visible():
                continue
            txt = (el.inner_text(timeout=800) or "").strip()
        except Exception:                          # noqa: BLE001
            continue
        if _PLATE_TEXT_RE.fullmatch(txt) or \
                (len(txt) <= 14 and _PLATE_TEXT_RE.match(txt)):
            cand = el
            break
    if cand is None:
        raise AssertionError("结果列表页没有可点击的结果卡片（按车牌文本未命中）")
    _ready(cand).click(timeout=_loc_left_ms(_TIMEOUT_ACTION))
    _settle_click(page)

'''
