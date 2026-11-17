"""生成脚本「定位辅助」的常量块（拼进 HEADER，与登录辅助同级）。

为什么要它：后台/OA 系统的 <label> 普遍没和 input 用 for/id 关联，
`page.get_by_label("车牌号")` 在真实页面上 100% 超时——每命中一条就白等 30 秒，
103 条用例光等定位就耗掉整轮时间。而 placeholder / aria-label / id / name
是人手写在标签上的，命中率高得多。

因此翻译器不再直接产出 get_by_label，而是统一走 `_field()`：
    placeholder → aria-label → title → id/name → label 关联 → 抛可读错误
字段名还会自动派生候选写法（「车牌号」→「车牌」），因为 placeholder 常写简称。
下拉用 `_select_value()`：原生 select 走 select_option（按显示文本），
自定义下拉则点开容器再点选项——后台系统大量使用非原生下拉，
直接 select_option 会报 "Element is not a <select>"。

2026-10-27 起还有第二层：**环境侦察出的映射表**（生成器注入的 `SELECTORS` 常量）。
`_field()` / `_click_named()` 先查表用真实 role / placeholder / id，查不到再退回
上面的猜测链——「文本对、role 猜错」才是 30 秒超时的真凶：侧边栏「车辆查询」
真实 DOM 是 `li[role=menuitem]`，猜成 `button` 就是 count=0。
"""

_HELPERS_CORE = '''
# --------------------------------------------------------------- 定位辅助
# 后台系统的 label 多不与控件关联，get_by_label 会 30 秒超时；placeholder /
# aria-label / id / name 才是人手写的可信线索。所有字段动作统一走这几个函数。
def _by_role(page, role, name):
    """按 role + 文案取**一个**元素：同名优先，否则取首个可见的包含匹配。

    为什么不用 get_by_role(name=...) 直接断言：非精确匹配会同时命中
    aria-label="导出" 与 aria-label="导出中心" 两个 role=button，strict 模式直接
    报「resolved to 2 elements」→ 断言变成假失败（2026-11-13 冷链真机）。
    语义与点击侧一致：先 exact，再子串取首个可见；都不中才退回原定位器，
    让断言按「找不到」失败（而不是解析期就炸）。
    """
    try:
        got = _vis_first(page.get_by_role(role, name=name, exact=True),
                         strict=True)
        if got is not None:
            return got
    except Exception:                          # noqa: BLE001
        pass
    try:
        got = _vis_first(page.get_by_role(role, name=name), strict=True)
        if got is not None:
            return got
    except Exception:                          # noqa: BLE001
        pass
    return page.get_by_role(role, name=name).first

_NOTE_RE = re.compile(r"[（(【\[][^）)】\]]{0,30}[）)】\]]")
# 字段名后面跟的括号注解不属于字段名：那是文档里给人看的「待确认：口径」，
# 页面上不可能存在这串字。在入口统一摘掉，一处守卫覆盖所有调用方
# （取值/选区/断言都走 _field）。注解内容是项目事实，代码只认括号形态。
def _strip_note(txt):
    """摘掉名字里的括号注解；摘空了就退回原文（防把名字整个吃掉）。"""
    raw = str(txt or "")
    return _NOTE_RE.sub("", raw).strip() or raw.strip()

def _non_box(loc):
    """取第一个非容器元素：弹窗/遮罩/面板常带字段名的 aria-label，不是字段本体。"""
    try:
        n = loc.count()
    except Exception:
        return None
    for i in range(min(n, 5)):
        it = loc.nth(i)
        try:
            cls = str(it.get_attribute("class") or "")
        except Exception:
            cls = ""
        if any(k in cls for k in ("overlay", "dialog", "modal", "mask")):
            continue
        return it
    return None


def _field(page, label, kind: str = "text"):
    """按「映射表 → placeholder → aria-label → title → id/name → label」找控件。

    找不到不返回空 Locator（那会让调用方白等 30 秒），而是抛带「试过哪些」
    的错误，报告里一眼能看出是这个字段没定位到，而不是页面没加载。
    2026-10-28 起全链包一层降级链：入口先 KB 回放/CACHE 复用（locator_resolver），
    语义链全灭再走 L2/L2.5/L3S（locator_heal），全链失败落 locator_fail 产物。
    入口重置本步累计定位预算（_loc_budget_begin），各兜底等待取剩余预算。
    """
    label = _strip_note(label)
    _loc_budget_begin()
    got, _lvl = _resolve_entry(page, "fill", label)
    if got is not None:
        return got
    hit = _sel_field_locator(page, label, kind)
    if hit is not None:
        _loc_record(_loc_key(page, "fill", label), "L1", "映射表/语义序列")
        return hit
    names = _loc_names(label) or [str(label)]
    # 文档里的字段叫法与页面叫法不同 = **项目事实**（config/vocab_alias.json 的
    # field_alias），不写进通用代码：这里只按配置把候选名展开，配置为空则零变化。
    # 2026-11-15 真机：用例的字段写法与页面真名差几个字，精确/包含两轮属性
    # 匹配全灭 → 整步报「找不到字段」。差哪几个字由项目配置说了算。
    for _al in (globals().get("FIELD_ALIAS") or {}).get(str(label).strip(), ()):
        if _al and _al not in names:
            names.append(_al)
    hidden = None                     # 记住「有元素但不可见」的候选，作最后兜底
    for name in names:
        safe = _css_text(name)
        # 属性优先级不变（placeholder → aria-label → title → name → id）。
        # 同名多义时**同一个属性下先精确后包含**：框架里同一字段名可能多处
        # 出现（uView 下拉容器 div.u-select[title=所属部门] 与下拉面板里的
        # 树节点 span 都带同一个 title），`[title*="…"]` 命中错误的那一个
        # → 读出**相邻字段**的值（真机 2026-11-13 冷链：「所属部门」读成
        # 「用户状态 请选择」）。所以每种属性先试精确值。
        for attr in ("placeholder", "aria-label", "title", "name", "id"):
            for op in ("=", "*="):
                # 容器类元素（弹窗/遮罩/面板）不是字段本体，却常带一个包含
                # 字段名的 aria-label（「选择仓库所属」弹窗 vs「仓库所属」字段）。
                # 2026-11-17 冷认真机：*= 命中弹窗 → 点它等于点遮罩，弹窗被关掉，
                # 后续选值必败。这里统一排除容器类。
                sel = ('[%s%s"%s"]:not([class*=overlay])'
                       ':not([class*=dialog]):not([class*=modal])'
                       ':not([class*=mask])') % (attr, op, safe)
                try:
                    loc = page.locator(sel)
                    if not loc.count():
                        # 排除链在自定义 page / 测试桩上可能不生效（桩按选择器
                        # 字面查命中，真实浏览器才认 :not）。这类环境按 class
                        # 自己筛一遍容器，结果与真机一致。
                        loc = _non_box(page.locator('[%s%s"%s"]' % (attr, op, safe)))
                        if loc is None:
                            continue
                    got = _vis_first(loc, strict=True)
                    if got is not None:
                        return got
                    hidden = hidden or loc.first
                except Exception:
                    continue
    if hidden is not None:
        # 有匹配但全部不可见：多半是另一个 tab 面板里的同名控件（实时位置 /
        # 历史轨迹 两个面板同时挂在 DOM 上，占位符一模一样），或者正赶上动画。
        # 给它 4 秒等到可见（受本步定位预算封顶）；等不到就报「不可见」而不是白等 30 秒。
        try:
            hidden.wait_for(state="visible", timeout=_loc_left_ms(4000))
            return hidden
        except Exception:
            pass
    try:
        # 必须精确：非精确匹配会把「选择仓库所属」这类弹窗的 aria-label
        # 当成字段本身（2026-11-17 冷认真机：_field 返回 .u-overlay-dialog，
        # 点它等于点弹窗遮罩，弹窗直接关掉 → 后续选值必败）。
        try:
            loc = page.get_by_label(label, exact=True)
        except TypeError:              # 老桩/自定义 page 没有 exact 形参
            loc = page.get_by_label(label)
        if loc.count():
            got = _vis_first(loc, strict=True)
            if got is not None:
                return got
    except Exception:
        pass
    # 结构兜底：表单框架的 label 文案（全角/半角括号、必填星号、空格）与字段名
    # 不可能逐字一致，placeholder 又常写校验提示 → 只能按 label 找到关联控件。
    # 定义在 locator_label.LABEL_HELPERS（同一个脚本命名空间），没注入时静默跳过。
    try:
        got = _label_box(page, label)
    except Exception:
        got = None
    if got is not None:
        return got
    # 懒加载/动画：给 placeholder 最后一次机会，仍没有就进降级链。
    first = page.locator('[placeholder*="%s"]' % _css_text(names[0])).first
    try:
        first.wait_for(state="visible", timeout=_loc_left_ms(4000))
        _loc_record(_loc_key(page, "fill", label), "L1", "placeholder 兜底")
        return first
    except Exception:                              # noqa: BLE001
        pass
    got, _lvl = _resolve_exit(page, "fill", label, "text")
    if got is not None:
        return got
    _loc_fail(page, "fill", label,
               "placeholder/aria-label/title/id/name/label → L2/L2.5/L3S")


def _fill(page, label, value) -> None:
    """填字段。值一律走 str()，数字参数也能填。

    「车牌颜色填黄绿色」这类写法字段其实是自定义下拉容器（select-container）：
    对容器执行 fill 必然找不到输入框——运行时直接改走 _select_value 的容器链路。
    """
    entry = _sel_get(label)
    if str(entry.get("role") or "") == "select-container":
        _select_value(page, label, value)
        return
    _field(page, label).fill(str(value))


def _fill_any(page, value) -> None:
    """兜底填「页面上第一个可见输入框」——步骤没写字段名时的最后手段。

    直接 locator('input').first 会拿到 u-select 藏起来的 readonly 组合框
    （2026-10-27 实测 test_04：fill 干等 30 秒报 not editable）。这里先等首个
    可见 input（5 秒），readonly 的跳过；全军覆没时报「页面有几个 input」，
    不留 30 秒空白。
    """
    loc = page.locator('input:visible')
    try:
        loc.first.wait_for(state="visible", timeout=5000)
    except Exception:                              # noqa: BLE001
        total = 0
        try:
            total = page.locator("input").count()
        except Exception:                          # noqa: BLE001
            pass
        raise AssertionError(
            "没有可见输入框可填「%s」（页面共 %d 个 input，均不可见或未渲染，"
            "请确认所在 tab/面板已打开）" % (value, total))
    for i in range(min(loc.count(), 5)):
        try:
            loc.nth(i).fill(str(value), timeout=3000)
            return
        except Exception:                          # noqa: BLE001  readonly/被遮挡
            continue
    raise AssertionError("可见输入框都填不进「%s」（readonly 或被遮挡），"
                         "请改用字段名定位" % value)


'''

# 下拉容器与点击/步骤骨架拆到独立模块（单文件 ≤300 行），拼回同一个
# LOCATOR_HELPERS 字符串：生成的脚本里仍是一个命名空间，函数互相直接调用。
from core.ui.locator_table import TABLE_HELPERS as _TABLE_HELPERS  # noqa: E402
from core.ui.locator_select import SELECT_HELPERS as _SELECT_HELPERS  # noqa: E402
from core.ui.locator_click import CLICK_HELPERS as _CLICK_HELPERS    # noqa: E402
from core.ui.locator_near import NEAR_HELPERS as _NEAR_HELPERS        # noqa: E402
from core.ui.locator_time import TIME_HELPERS as _TIME_HELPERS        # noqa: E402
from core.ui.locator_actions import ACTIONS_HELPERS as _ACT_HELPERS  # noqa: E402
from core.ui.locator_assert import ASSERT_HELPERS as _ASSERT_HELPERS  # noqa: E402
from core.ui.locator_actions import DOWNLOAD_HELPERS as _DL_HELPERS   # noqa: E402
from core.ui.locator_try import TRY_HELPERS as _TRY_HELPERS           # noqa: E402
from core.ui.element_names import ALIAS_HELPERS as _ALIAS_HELPERS     # noqa: E402
from core.ui.canvas_helpers import CANVAS_HELPERS as _CANVAS_HELPERS  # noqa: E402
from core.ui.step_observe import OBSERVE_HELPERS as _OBS_HELPERS     # noqa: E402
from core.ui.menu_nav import MENU_HELPERS as _MENU_HELPERS            # noqa: E402

# 顺序有依赖：_click_alias 用到 _vis_first/_ready/_loc_left_ms（TABLE/CLICK 块），
# 必须排在它们之后。
def rebuild() -> None:
    """按当前各分块常量重拼 LOCATOR_HELPERS（词表叠加后由 vocab.apply 调）。

    注意 _ASSERT_HELPERS/_ALIAS_HELPERS 是导入期按值快照，这里必须回头读
    模块当前值（locator_assert.use / element_names.use 重建后的）。
    """
    global LOCATOR_HELPERS
    from core.ui import element_names as _en
    from core.ui import locator_assert as _la
    LOCATOR_HELPERS = (_TABLE_HELPERS + _HELPERS_CORE + _SELECT_HELPERS
                       + _CLICK_HELPERS + _NEAR_HELPERS + _TIME_HELPERS
                       + _TRY_HELPERS + _ACT_HELPERS + _la.ASSERT_HELPERS
                       + _DL_HELPERS + _en.ALIAS_HELPERS + _CANVAS_HELPERS
                       + _OBS_HELPERS + _MENU_HELPERS)


LOCATOR_HELPERS = (_TABLE_HELPERS + _HELPERS_CORE + _SELECT_HELPERS
                   + _CLICK_HELPERS + _NEAR_HELPERS + _TIME_HELPERS
                   + _TRY_HELPERS + _ACT_HELPERS + _ASSERT_HELPERS
                   + _DL_HELPERS + _ALIAS_HELPERS + _CANVAS_HELPERS
                   + _OBS_HELPERS + _MENU_HELPERS)
