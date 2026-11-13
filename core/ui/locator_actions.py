"""生成脚本里「上传 / 取值断言 / 表格定位」的辅助函数（拼进同一命名空间）。

这些是 2026-10-28 真机 91 条失败复盘出来的补丁，各自对应一类**成片**失败：

1. `_upload`：`input[type=file]` 只存在于「批量查询」面板里，面板没打开时直接等它
   就是 15 秒空转——实测 27 条上传用例全卡在这一句（test_39~47、54、63~76）。
2. `_expect_value`：`to_have_value` 是**精确**比较，而真实页面会截断/格式化
   （车牌号 maxlength=8 把 9 位截掉一位；时间控件补秒），精确比就是全线假失败。
3. `_visible_table`：页面里第一个 `<table>` 是 uView 日历的隐藏表，`locator("table").first`
   永远命中它——断言「表格可见」必假失败（test_05/08 等）。
"""

ACTIONS_HELPERS = '''
# --------------------------------------------------------------- 上传 / 取值
def _body_head(page, limit: int = 100) -> str:
    """页面正文前 N 字：定位失败时把它带进报错，一眼看出停在哪个界面。"""
    try:
        txt = " ".join(page.locator("body").inner_text(timeout=3000).split())
    except Exception:                              # noqa: BLE001
        return "（取不到正文）"
    return txt[:limit] + ("…" if len(txt) > limit else "")


def _open_upload_panel(page, tab: str = "") -> None:
    """打开批量查询面板并切到指定页签。

    页签优先按 id 点：主页面与弹层各有一套同名 tab，`get_by_role(name=…)` 会先
    命中主页面那个（点它等于没切），只有弹层里的 tab-realtime/tab-track 是稳定
    id。id 打不到再退回按名字点。
    """
    _click_named(page, "开启批量查询")
    tid = {"实时位置": "tab-realtime", "历史轨迹": "tab-track"}.get(tab, "")
    done = False
    if tid:
        try:
            box = page.locator('[id="%s"]' % tid).last
            if box.count():
                _ready(box).click()
                done = True
        except Exception:                          # noqa: BLE001  没有 id/被遮住
            done = False
    if not done:
        for name in ([tab] if tab else ["实时位置", "历史轨迹"]):
            try:
                _click_named(page, name)
                break
            except Exception:                      # noqa: BLE001  页签不存在
                continue
    try:
        page.wait_for_timeout(500)                 # 面板动画
    except Exception:                              # noqa: BLE001
        pass


def _upload(page, path, tab: str = "") -> None:
    """上传文件：面板没开就先开，再把文件喂给真正的 input[type=file]。

    面板未打开时文件框不在 DOM 里，`_ready(..., state="attached")` 只能干等
    15 秒然后报「等待目标可交互失败」——报告里完全看不出是「面板没开」。
    tab 是面板里的页签（实时位置/历史轨迹）：模板按模块区分，切错页签等于把
    历史轨迹模板传进实时位置校验。
    """
    picker = page.locator('input[type=file]')
    if not picker.count():
        _open_upload_panel(page, tab)
        picker = page.locator('input[type=file]')
    try:
        picker.first.wait_for(state="attached", timeout=8000)
    except Exception:                              # noqa: BLE001
        raise AssertionError(
            "上传入口未出现（input[type=file] 不在 DOM）：面板没打开或被改版；"
            "页面文案：%s" % _body_head(page)) from None
    picker.first.set_input_files(path)
    _settle_click(page)


def _shown_value(box, label: str = "") -> str:
    """读控件「显示出来的值」：输入框读 value，容器（自定义下拉/只读区）读文本。

    uView / Element 这类框架的自定义下拉有个坑：**承载 input 的 value 恒为空**
    （真正选中的是另一个只读层），而 input 自身的 inner_text 也是空 →
    直接读会得到 ''，断言「下拉显示 X」就永远不成立。真实取值在
    `.u-select__selection` / `.el-select__selected-item` 这类**取值节点**上。
    真机证据（2026-11-13 冷链）：「所属部门」input value=''，实际显示
    「请选择 / 个人」在 selection 节点里。
    """
    try:
        got = str(box.input_value(timeout=3000)).strip()
        if got:
            return got
    except Exception:                              # noqa: BLE001  div 没有 value
        pass
    # 框架下拉的取值节点：先在框内找，再向上找最近的同类容器。
    for sel in ('.u-select__selection', '.el-select__selected-item',
                '.u-select__selected-item', '[class*="select__selection"]',
                '[class*="selected-item"]'):
        try:
            cand = box.locator(sel)
            if not cand.count():
                continue
            txt = str(cand.first.inner_text(timeout=2000)).strip()
            if txt:
                return txt
        except Exception:                          # noqa: BLE001
            continue
    # 取值节点在**祖先**上（uView：input 的父级 .u-select 内才有 selection）。
    try:
        # 祖先里找「取值节点」而不是整个 select 容器：容器文本是
        # 「标签 + 取值」，只有 selection/selected-item 才是真正的取值。
        for xp in ("xpath=ancestor::*[contains(@class,'select__selection')][1]",
                   "xpath=ancestor::*[contains(@class,'selected-item')][1]",
                   "xpath=ancestor::*[contains(@class,'select')][1]"):
            anc = box.locator(xp)
            if not anc.count():
                continue
            txt = str(anc.first.inner_text(timeout=2000)).strip()
            if label:
                # 容器文本含「标签 + 取值」，只取标签之后的部分。
                txt = re.sub(r"^%s\s*" % re.escape(str(label)), "", txt).strip()
            if txt:
                return txt
    except Exception:                              # noqa: BLE001
        pass
    try:
        return str(box.inner_text(timeout=3000)).strip()
    except Exception:                              # noqa: BLE001
        return ""


def _only_label(got: str, label: str) -> bool:
    """容器的文本只剩字段名/占位词 → 视为「没有取值」。

    自定义下拉空态时容器里仍留着 label 与「请选择X」，直接判「非空」会把
    「控件默认为空」这条断言断错（2026-10-28 真机 test_04 实测：
    实际显示 '车牌颜色'，被当成有值）。
    """
    rest = str(got or "")
    for w in (str(label or ""), "车牌颜色与车牌号", "请选择", "*"):
        if w:
            rest = rest.replace(w, "")
    return not "".join(rest.split())


def _visible_table(page):
    """可见的业务表格：排除 uView 日历表（它也带 <table>，且永远隐藏）。
    兜底也必须带 :visible——2026-11-02 run 153442 实测：无业务表格的页面
    （详情面板是自定义布局）兜底解析到隐藏的 u-date-table，断言假失败。"""
    loc = page.locator(
        "table:not(.u-date-table):not([class*=date-table]):not([aria-label*=日期])")
    try:
        if loc.count():
            return loc.first
    except Exception:                              # noqa: BLE001
        pass
    return page.locator("table:visible").first


'''

__all__ = ["ACTIONS_HELPERS", "DOWNLOAD_HELPERS"]


# 下载中心面板（浮动按钮 + 面板可见性判断）：单独一块，便于 locator_blocks 拼装。
DOWNLOAD_HELPERS = '''
def _close_blockers(page) -> None:
    """关掉盖在「下载中心」浮动按钮上的遮挡：明细弹窗遮罩 + 右上角通知面板。

    run 20261029-191151 test_87 现场快照：导出后同时挂着
    `div.u-overlay-dialog[role=dialog][aria-modal=true]`（「查看明细」弹窗——要点
    得到【导出数据】必须先开它，但点完不会自己关）和
    `div[role=alert]#notification_1.u-notification`（「…后台处理完成，请至
    「下载中心」查看」），两者都把 fab 的中心点盖住了 → click 30 秒全在重试
    actionability，一步烧光这条用例的时间。
    """
    try:
        dlg = page.locator("div.u-overlay-dialog[role=dialog]")
        if dlg.count() and dlg.first.is_visible():
            page.keyboard.press("Escape")
            page.wait_for_timeout(400)
            if dlg.first.is_visible():     # Escape 没关掉：点弹窗自带关闭按钮
                btn = dlg.first.locator(
                    "button.u-modal__close, .u-icon-close, [aria-label=关闭]").first
                if btn.count():
                    btn.click(timeout=2000, force=True)
                    page.wait_for_timeout(400)
    except Exception:                      # noqa: BLE001  遮挡清理不阻断主流程
        pass
    for css in ("div.u-notification .u-notification__close",
                "div.u-notification button", "div[role=alert] button"):
        try:
            loc = page.locator(css).first
            if loc.count() and loc.is_visible():
                loc.click(timeout=2000, force=True)
                page.wait_for_timeout(300)
                break
        except Exception:                  # noqa: BLE001
            continue


def _open_download_center(page) -> None:
    """打开「下载中心」面板；已开就什么都不做。

    五条实测教训（2026-10-29 run 20261029-185912 / 190539 / 191151；
    2026-11-02 run 154418）：
    1. **不能**用 `_click_named(page, "下载中心")`：导出提交后产品会弹一条
       notification（标题就叫「下载中心」，正文「…后台处理完成，请至「下载中心」
       查看」），语义链按文字匹配先命中那个 h2 → 点标题毫无作用 → 面板永不打开
       （190539 快照里 `button "打开下载中心"` 与 `heading "下载中心"` 并存）。
       改为按 **aria-label** 精准点浮动按钮 `button.download-fab`。
    2. 浮动按钮是**开关**：面板开着时再点是关掉。判断用 panel 的**可见性**而不是
       条目数——面板刚弹出时列表还在异步加载，按条目数（count==0）会把「正在加载」
       误判成「没打开」→ 再点一次又关掉。
    3. 点之前必须先清遮挡（`_close_blockers`）：明细弹窗遮罩和通知都盖在 fab 上。
    4. 真清不掉就 `dispatch_event("click")` 派发一次——uView 的 @click 处理器照样
       响应，这条只是兜底，正常路径走真实点击。
    5. **必须带重试**：导出点击后立刻开面板会撞上通知的弹出动画（run 154418：
       点完导出 <1s 就点 fab，点击落空，面板没开；探针实证隔 6s 再点就通）。
       面板没可见就重试（最多 3 轮，每轮先查可见再点——fab 是开关，盲点会把
       开着的面板点上关掉）。
    """
    # 入口候选（多套，不写死单一项目的 DOM）：不同系统把这个浮动按钮的标签
    # 挂在不同元素上（button / div / role=button），名字也不一样 →
    # 逐个候选试，谁在谁算。首个候选保持原口径（aria-label 精确 + class 退化）。
    panel = page.locator("div.download-panel")
    fab = page.locator('button[aria-label*="下载中心"]')
    try:
        if not fab.count():              # aria-label 变了的退化：按 class 找
            fab = page.locator("button.download-fab")
    except Exception:                    # noqa: BLE001
        pass
    # 追加候选：这个功能在别的系统叫法不同（aria-label 里是别的词），
    # 按「含中心 / fab 类名」再找一轮；都找不到就走 role 名兜底。
    fab_alt = ('[aria-label*="中心"]', '[class*="export-fab"]',
               '[class*="fab"]')

    for _attempt in range(3):
        try:
            if panel.count() and panel.first.is_visible():
                return
        except Exception:                # noqa: BLE001  面板异常不阻断动作
            pass
        try:
            hit = fab.count()
        except Exception:                # noqa: BLE001
            hit = 0
        if not hit:                       # 主候选没中 → 试追加候选
            for sel in fab_alt:
                try:
                    alt = page.locator(sel)
                    if alt.count() and alt.first.is_visible():
                        fab = alt
                        hit = 1
                        break
                except Exception:        # noqa: BLE001
                    continue
        if hit:
            _close_blockers(page)
            try:
                _ready(fab.first).click(timeout=8000)
            except Exception:            # noqa: BLE001  仍被遮挡
                fab.first.dispatch_event("click")
        else:                            # 退化：按 role 名点，仍不用文字匹配
            for nm in ("打开下载中心",):  # 旧版页面文案，保留兼容
                try:
                    _ready(page.get_by_role("button", name=nm).first).click()
                    break
                except Exception:        # noqa: BLE001  换下一个候选名
                    continue
        page.wait_for_timeout(1200)      # 等面板展开 + 列表首屏渲染
'''
