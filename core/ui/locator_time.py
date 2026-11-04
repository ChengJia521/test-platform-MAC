"""日期时间**范围**控件的运行时辅助（拼进生成脚本的 HEADER）。

为什么单独一层：`_fill(page, "查询时段", …)` 定位不到可填控件——真机取证
（2026-10-29 探针 `scripts/probe_stage5.py`，结论落
`data/projects/<项目>/data/probe_stage5.json`）该字段是
`u-date-editor--datetimerange`，DOM 里是两个 `input.u-range-input`
（placeholder=开始时间 / 结束时间），外面那层只是 div。所以「查询时段」的赋值
必须拆成两个 input 分别填，不能对容器 fill。

真机口径（全部来自 probe_stage5.json + 全量 run 20261029-135632 的失败信息）：
1. 值要补足到 `YYYY-MM-DD HH:MM:SS`：只写 `08:00` 时开始时间被规范化接受、
   结束时间却回退成原值（`range_after_A`），两段都写满才双双生效（`range_after_B`）；
2. 填完要 Escape 关日历浮层，否则 `.u-popper` 盖住【查询】；
3. **页面里同一 placeholder 有两份**（实时位置/历史轨迹 两套面板都在 DOM 上），
   通用字段定位链会读到容器的 innerText（全量 test_29 报
   `'2026-06-01 08:00～2026-06-08 08:00'`）、或读到另一个面板的默认值
   （test_20 报 `2026-10-29 13:58:37`）。所以这里只认 `input[placeholder]` 精确匹配，
   并且 setter 记住「哪个候选真吃下了值」，断言复用同一个（_RANGE_PICK）；
4. 「查询时段」只在**历史轨迹** tab 下存在：候选为空时补点一次该 tab 再试。
"""

_TIME_HELPERS = '''
# --------------------------------------------------------------- 时间范围控件
_RANGE_PICK = {}          # placeholder -> 第几个候选真正吃下了值（setter 探到的）


def _norm_dt(value) -> str:
    """把用例里的时间写法补齐成控件要求的 `YYYY-MM-DD HH:MM:SS`。

    真机 2026-10-29：range 控件只写 `08:00` 时会规范化成 `08:00:00`，但**结束时间
    会整段回退**；两个输入都写满 6 段才稳定。日期分隔符 `/`、`T` 一并归一。
    """
    v = re.sub(r"\\s+", " ", str(value or "").strip()).replace("/", "-").replace("T", " ")
    m = re.match(r"^(\\d{4})-(\\d{1,2})-(\\d{1,2})(?: (\\d{1,2}):(\\d{1,2})(?::(\\d{1,2}))?)?$", v)
    if not m:
        return v
    y, mo, d, hh, mi, ss = m.groups()
    return "%s-%02d-%02d %02d:%02d:%02d" % (int(y), int(mo), int(d),
                                            int(hh or 0), int(mi or 0), int(ss or 0))


def _range_candidates(page, ph) -> list:
    """[(序号, locator)]：只取 `input[placeholder=…]` 精确匹配、可见且有尺寸的。

    用精确 CSS 而不是 get_by_placeholder：后者会命中带 aria-label/title 的外层
    包装（读 innerText 得到整段 `A～B`，全量 test_29 就是这么假失败的）。

    还要排除**浮层里的同名输入框**：日期面板 `.u-popper` 自己带一行范围输入，
    DOM 里排在表单输入之前。填浮层那个能回读到值，但面板一关（Escape）表单值
    就回退成默认（2026-10-29 回归实测：结束时间恒为 14:16 的默认值）。
    """
    out = []
    try:
        loc = page.locator('input[placeholder="%s"]' % ph)
        n = min(loc.count(), 8)
    except Exception:                          # noqa: BLE001
        return out
    for i in range(n):
        el = loc.nth(i)
        try:
            if el.evaluate("e => !!e.closest('.u-popper, .u-picker__panel,"
                           " .u-date-picker, [role=dialog]')"):
                continue
            box = el.bounding_box()
            if el.is_visible() and box and box.get("width", 0) > 1:
                out.append((i, el))
        except Exception:                      # noqa: BLE001
            continue
    return out


def _range_input(page, ph):
    """断言侧取输入框：优先复用 setter 探到的那个候选，否则取第一个可用。"""
    cands = _range_candidates(page, ph)
    if not cands:
        return None
    pick = _RANGE_PICK.get(ph)
    for i, el in cands:
        if i == pick:
            return el
    return cands[0][1]


def _fill_seg(page, ph, want) -> bool:
    """填一段（开始或结束）。返回是否回读到目标值。

    面板开着时表单输入框的 value 才能被提交，所以这里**不关面板**，两段连填；
    关面板由调用方统一做（见 `_set_time_range` 的两趟）。
    """
    cands = _range_candidates(page, ph)
    if not cands:
        try:                                   # 查询时段只在历史轨迹 tab 下
            _click_named(page, "历史轨迹")
            page.wait_for_timeout(800)
        except Exception:                      # noqa: BLE001
            pass
        cands = _range_candidates(page, ph)
    if not cands:
        raise AssertionError(
            "页面上没有可见的时间输入框 placeholder=「%s」（历史轨迹 tab 是否已打开？）"
            % ph)
    for i, el in cands:
        _ready(el).fill(want)
        el.press("Enter")
        page.wait_for_timeout(300)
        if "".join(want.split()) == "".join(str(el.input_value(timeout=2000)).split()):
            _RANGE_PICK[ph] = i
            return True
    return False


def _set_time_range(page, start, end) -> None:
    """改「查询时段」：开始/结束两段**连填两趟**，每趟结束关面板再验回读。

    为什么要两趟（真机 2026-10-29 探针 probe_time_inputs）：第一趟里开始时间会被
    接受，结束时间却整段回退成默认值——控件要的是「开始已提交 + 面板仍开着」的状态，
    而表单端 Enter 只提交了开始。第二趟在已提交的开始值上再填一次，结束时间才吃进去。
    每趟之后 Escape 关日历浮层（否则 `.u-popper` 盖住【查询】）。
    """
    want = {"开始时间": _norm_dt(start), "结束时间": _norm_dt(end)}
    for _ in range(2):
        for ph in ("开始时间", "结束时间"):
            if _fill_seg(page, ph, want[ph]):
                continue
        try:
            page.keyboard.press("Escape")
            page.wait_for_timeout(250)
        except Exception:                      # noqa: BLE001
            pass
        bad = []
        for ph, val in want.items():
            box = _range_input(page, ph)
            got = ""
            try:
                got = str(box.input_value(timeout=2000)) if box else ""
            except Exception:                  # noqa: BLE001
                got = ""
            if "".join(val.split()) != "".join(got.split()):
                bad.append(ph)
        if not bad:
            break
    else:
        # 非法时段（结束≤开始、超 6 个月窗口）产品会回退默认值，写不进**是产品行为**，
        # 不能让 setter 抛错盖掉用例真正要验的拦截提示（真机 test_06 实测）→ 留痕。
        warnings.warn("时间范围未全部写入：%s（期望 %s）" % (bad, want))
    _settle_click(page)


def _expect_time_range(page, start, end) -> None:
    """时间范围断言：读两个 range input 的 value，不用容器 innerText。"""
    for ph, want in (("开始时间", start), ("结束时间", end)):
        box = _range_input(page, ph)
        if box is None:
            raise AssertionError("时间范围断言找不到 placeholder=「%s」的输入框" % ph)
        got = str(box.input_value(timeout=3000) or "")
        if "".join(_norm_dt(want).split()) != "".join(got.split()):
            raise AssertionError("时间范围「%s」显示 %r，期望 %r"
                                 % (ph, got, _norm_dt(want)))

'''

# 生成脚本里统一 import re（HEADER 已有），这里只做字符串拼接。
TIME_HELPERS = _TIME_HELPERS
