"""结构类断言：真值不是页面文案，而是**页面结构**。

为什么单独一层（2026-11-01 全量盘点数据）：4 份真实产物 2001 句预期里 967 句落
TODO，其中 722 句的待补原因是「无字面量」（抽不出可断的文本）。按句子骨架聚类后，
**65% 是单分句的结构类**：

    弹出新增窗口 51 / 弹出导入窗口 47 / 页签切换至X 69 /
    输入框回显X 94 / 执行导入·导出·删除 138 / X 输入框为空 15

这些句子**不缺真值**：「弹出窗口」的可验证点就是 dialog 可见，「页签切换至 X」
就是 tab 的 aria-selected，「X 输入框为空」就是控件 value 为空。缺的是
「句式 → 断言」的映射，不是数据源。以前一律落到
`# TODO: 需人工补断言（预期无可确定性抽取的字面量）`，评审一眼就是「没做完」。

两条红线（沿用 assertion_map 既有口径）：
- **宁缺勿假**：`执行导入`/`执行删除` 这类是**动作复述**，描述的是上一步做过的事，
  页面没有对应可断点。硬断「无错误提示」是假通过，比留 TODO 更坏 → 明确留 TODO
  并写清原因。
- **拿不准就问证据**：`page_facts` 里这个字面量真是 tab / 按钮 / 字段吗？拿不到
  佐证（项目没侦察过）就按句式放行；拿到了且对不上，退回 TODO。
"""

from __future__ import annotations

from core.ui.assertion_tokens import _lit

import re

# 弹窗的存在形式：真机快照（data/kb/selectors/*/*.html）里是
# `<div class="u-overlay-dialog" role="dialog" aria-modal="true">`，共 30 处。
# 用 role 而不是 `u-` 类名：类名是组件库私货，换项目就失效（通用性红线）。
_DIALOG = 'page.locator("[role=dialog]:visible")'

_OPEN = re.compile(r"(?:弹出|弹开|弹出式|打开|出现)\s*[「『\"]?([^」』\"，。；]{0,18})"
                   r"[」』\"]?\s*(?:窗口|弹窗|对话框|提示框|确认框|浮层|面板)")
_CLOSE = re.compile(r"(?:窗口|弹窗|对话框|提示框|浮层|面板)\s*(?:已|自动)?\s*"
                    r"(?:关闭|消失|收起|关闭完成)")
_KEEP_OPEN = re.compile(r"(?:窗口|弹窗|对话框)\s*(?:保持打开|不关闭|仍打开)")
_TAB = re.compile(r"(?:页签|标签页|tab|Tab)?\s*切换(?:至|到)\s*[「『\"]?"
                  r"([^」』\"，。；]{2,16})[」』\"]?")
# 「进入X页签」状态陈述：2026-11-15 缺陷校准实测——夹具预期就这么写，落字面
# 断言后断的是页面上不存在的文本「退款记录页签」（tab 名只是「退款记录」），
# 基线 1 条恒红。名字在「页签」之前、动词在最前，与 _TAB 是同一件事两种语序。
# 「跳转至」也在：预期复述层（expect_repair E2）会把「进入X页签」改写成
# 「页面跳转至「X页签」」，引号把结构后缀一起裹了进去——两种写法都得认。
_TAB_ENTER = re.compile(r"(?:进入|位于|停留在|跳转至|跳转到)\s*[「『\"]?"
                        r"([^」』\"，。；]{2,16}?)[」』\"]?\s*(?:页签|标签页|tab|Tab)")
# 字段为空：`「X」为空` / `「X」输入框为空` / `「X」内容显示为空` 都是同一件事。
# 「显示/展示」是 2026-11-03 补的：真机「「查询时段」内容显示为空」因为多一个
# 「显示」被漏判成字面量句 → 落「「为空」页面查无此词」，其实它是控件取值断言。
# 「默认/恢复」是 2026-11-12 补的：「「X」默认为空」「输入框展示，默认取值为空」
# 「「X」恢复为空」同一件事（重置/初始态用例的高频写法），以前全落时间/默认值 TODO。
# 修饰词允许连续出现（「默认取值为空」两个），上限 3 个防过度吞字。
_FIELD_EMPTY = re.compile(r"[「『]([^」』]{2,20})[」』]\s*"
                          r"(?:输入框|字段|下拉框|文本框|选择框)?\s*"
                          r"(?:(?:内容|取值|值|默认|恢复|显示|展示)[,，]?\s*){0,3}"
                          r"(?:为|是)?\s*空")
_BTN = re.compile(r"[【\[]([^】\]]{2,8})[】\]]")
# 动作复述：整句只有一个「做了什么」，没有任何结果描述。
_REPLAY = re.compile(r"^(?:执行|完成|进行|点击|触发)\s*"
                     r"(?:导入|导出|删除|保存|提交|查询|新增|编辑|上传|下载|校验)"
                     r"[^，。；]{0,8}$")
# 字段为空只认**表单控件**主语：列表/结果/数据为空是另一回事（空态文案待产品给）。
_NOT_FIELD = re.compile(r"列表|结果|数据|表格|页面|详情|地图|内容区|总数|条数")
# 结果集呈现类（「展示 X 列表」）：真值不在文案里，在「有没有行」这个结构上。
_RESULT_SET = re.compile(r"(?:展示|显示|呈现|列出|出现|看到)\s*[^，。；]{0,12}"
                         r"(?:列表|结果集|明细|清单|表格|结果)")
# 说了这些词的是**空态**用例，不能拿「行数 > 0」去断（那是假失败）。
_EMPTY_HINT = re.compile(r"空态|无数据|暂无|无记录|无结果|为空|没有|未查到|查无")
# 通用动作词：它们几乎必然出现在弹窗正文里（按钮、说明文字），拿来断标题会假通过。
_GENERIC_TITLE = {"新增", "导入", "导出", "编辑", "查看", "删除", "修改", "保存",
                  "确认", "提示", "详情", "上传", "下载", "查询", "筛选"}


def _clean(tok: str) -> str:
    tok = str(tok or "").strip().strip("，。；、：: 　")
    return re.sub(r"(?:窗口|弹窗|对话框|提示框|确认框|面板|页签|标签页)$", "", tok).strip()


def _tab_assert(name: str) -> str:
    return (f'expect(_by_role(page, "tab", "{name}"))'
            f'.to_have_attribute("aria-selected", "true")')


def _dialog_open(src: str, module: str, step: str):
    """「弹出新增窗口」→ dialog 可见。**不断标题**（原因见下）。"""
    m = _OPEN.search(src)
    if not m:
        return None
    title = _clean(m.group(1))
    # 「打开「批量查询-实时位置」文件上传页面」是**页面跳转**不是弹窗：句尾是
    # 「页面/界面/页」的一律不归弹窗管。只看**句尾**，不看整句含「页面」——
    # 「页面弹出「添加菜单」弹窗」句尾是弹窗，整句却含「页面」，按整句判会全漏
    # （2026-11-12 实测 28 句栽在这一条上）。
    if re.search(r"(?:页面|界面|页)$", src.strip()):
        return None
    note = "弹窗出现 → 断 role=dialog 可见（快照有 role=dialog 证据）"
    # 为什么不断标题：真机实测（2026-11-01 vehicle-query）弹窗的 inner_text 是
    # **整块面板正文**（「批量查询 实时位置 历史轨迹 下载模板 … 导入规则：…」），
    # 断「新增」这种词会命中正文里的按钮 → 假通过；断「新增航班」又会随业务域变
    # （换电商就是「新增商品」），等于把业务词写进断言。两头都不对，索性不断，
    # 把「同页多弹窗区分不了」如实写进说明，交给人工。
    if title and title not in _GENERIC_TITLE:
        note += (f"；标题「{title}」未断（弹窗正文含面板全文，断标题会假通过），"
                 f"同页多弹窗时需人工确认是哪一个")
    return (f'expect({_DIALOG}.first).to_be_visible()', "det", note)


def _dialog_close(src: str, module: str, step: str):
    """「窗口关闭」→ 无可见 dialog；「窗口保持打开」是反面。"""
    if _KEEP_OPEN.search(src):
        return (f'expect({_DIALOG}.first).to_be_visible()', "det",
                "弹窗应保持打开 → 断 dialog 仍可见")
    if not _CLOSE.search(src):
        return None
    return (f'expect({_DIALOG}).to_have_count(0)', "det",
            "弹窗关闭 → 断可见 dialog 数为 0（不靠文案，避免「已关闭」提示语缺失时假失败）")


def _tab_switch(src: str, module: str, step: str):
    """「页签切换至航线网络」/「「X」标签为选中态」→ 该 tab 的 aria-selected 为 true。"""
    m = _TAB.search(src) or _TAB_ON.search(src) or _TAB_ENTER.search(src)
    if not m:
        return None
    name = _clean(m.group(1))
    if not name or re.search(r"(?:页面|界面)$", name):
        return None                       # 「切换至 X 页面」是导航，不是页签
    # 有页面事实且**明确不是** tab → 不要硬套 tab 断言（会把普通按钮断成 tab，
    # 必假失败）。注意是 `is False` 不是 `not`：没侦察过的项目返回 None，
    # 那是「无佐证」不是「不是」，按句式放行才对。
    try:
        from core.ui import page_facts as _pf
        if _pf.is_tab(name) is False:
            return None
    except Exception:                     # noqa: BLE001  无事实库 = 无佐证，按句式放行
        pass
    return (_tab_assert(name), "det", f"页签「{name}」应被选中 → 断 aria-selected（快照有 role=tab）")


def _field_empty(src: str, module: str, step: str):
    """「「车牌号」输入框为空」→ 该控件 value 为空。"""
    m = _FIELD_EMPTY.search(src)
    if not m:
        return None
    label = _clean(m.group(1))
    if not label or _NOT_FIELD.search(label):
        return None                       # 列表/结果为空：空态文案待产品给，不臆造
    try:
        from core.ui import page_facts as _pf
        if _pf.is_field(label) is False:
            return None
    except Exception:                     # noqa: BLE001
        pass
    return (f'_expect_value(page, "{_lit(label)}", "")', "value",
            f"「{label}」应为空 → 断控件 value 为空（空值判定在 helper 内，容忍占位符）")


def field_empty(src: str, step: str = ""):
    """公开入口：判「控件取值为空」，供 value_branch 在字面量分支之前调用。"""
    return _field_empty(src, "", step)


def _button_visible(src: str, module: str, step: str):
    """「页面展示【新增】【导入】【导出】按钮」→ 每个按钮按 role 断可见。

    为什么不能 `to_contain_text("新增")`：【新增】是按钮文字，正文里恒真
    （`_NOISE` 里就收了它），等于没断（2026-10-27 结论）。按钮名也不是猜的——
    句子里明写了「按钮」，且名字出自【】，是作者点名的构件。
    """
    if "按钮" not in src:
        return None
    lines: list[str] = []
    for m in _BTN.finditer(src):
        name = _clean(m.group(1))
        if not name:
            continue
        # 否定语境（「操作列不展示【X】按钮」）必须断**不存在**，断可见就是必假失败
        head = src[max(0, m.start() - 16):m.start()]
        if _NEG_NEAR.search(head) or _NEG_NEAR.search(src[m.end():m.end() + 8]):
            lines.append(f'expect(_by_role(page, "button", "{name}"))'
                         f'.to_have_count(0)')
        else:
            lines.append(f'expect(_by_role(page, "button", "{name}"))'
                         f'.to_be_visible()')
        if len(lines) >= 4:
            break
    if not lines:
        return None
    return ("\n".join(lines), "det",
            "按钮存在性 → 按 role=button 断可见/不存在（文案断言对按钮恒真）")


def _replay(src: str, module: str, step: str):
    """动作复述句：不造假断言，只把待补原因写准。"""
    if not _REPLAY.match(src.strip()):
        return None
    return ("# TODO: 需人工补断言（动作复述：本句只描述了做过的动作，页面无可断点）",
            "todo", "动作复述")


# 「进入X页面/成功进入X页面/跳转至X页面」——否定式（「不进入…」）不归这里管。
# 页面后不设 lookahead：复合预期（「…页面且默认选中…」）靠分句与 X 懒匹配承接。
_NAV = re.compile(r"(?<![不未无])(?:成功)?(?:进入|打开|跳转(?:至|到)|回到)\s*"
                  r"[「『\"]?([^「」『』\"，。；、\s]{2,16}?)[」』\"]?(?:页面|页)")
# 「「X」页面打开 / 「X」页面已打开」：与 _NAV 是**同一件事的倒装写法**（名字在前、
# 动作在后）。2026-11-06 实测一份交付稿 232 句预期里 21 句这么写、10 句写
# 「「X」标签为选中态」，判据都不认识 → 全落 TODO，② 能判定从 37% 掉到 21%。
# 这不是用例变差，是句式没接住：页面打开的可断点就是页面标题/URL。
_PAGE_OPEN = re.compile(r"[「『\"]([^」』\"，。；、]{2,16})[」』\"]\s*页面\s*"
                        r"(?:已|成功)?\s*(?:打开|加载完成|呈现|显示)")
# 「「X」标签/页签为选中态」：`_TAB` 只认「切换至 X」，这种**状态陈述**要单独认。
_TAB_ON = re.compile(r"[「『\"]([^」』\"，。；、]{2,16})[」』\"]\s*"
                     r"(?:标签|页签|标签页|table|Table|Tab)\s*"
                     r"(?:为|处于|呈)?\s*选中")


def _explicit_path(src: str, module: str, step: str):
    """「页面地址为「/xxx」」→ 断 URL 含该路径（作者已点名路径，无需名字→路径映射）。

    `_nav_assert` 只在**单页项目**才敢把名字翻成路径；本句路径是明写的，任何
    项目都能断，属于零猜测。2026-11-12 实测：「页面地址为「/system/menu」」这类
    分句以前一律落 TODO（29 句）。
    """
    m = _EXPLICIT_PATH.search(src)
    if not m:
        return None
    path = m.group(1).strip()
    if not _PATH_LIKE.match(path) or len(path) < 2:
        return None
    return (f'expect(page).to_have_url(re.compile(r"{re.escape(path)}"))', "det",
            f"页面地址明写为 {path} → 断 URL 含该路径")


def _nav_page(src: str, module: str, step: str):
    """「进入「车辆查询」页面」→ 断 URL 含侦察到的页面路径。

    两条佐证缺一不可（缺了就留 TODO，不猜名字→路径的映射）：
    1. 目标名 X 在本项目侦察数据里出现过（任意角色——菜单/页签/按钮都行），
       说明 X 是本项目的真实页面入口，不是 PRD 里随口一提的地名；
    2. 项目只有**单一**已知页面路径——多页项目的名字→路径映射侦察里还没有。
    """
    m = _NAV.search(src) or _PAGE_OPEN.search(src)
    if not m:
        return None
    return _nav_assert(m.group(1))


def _nav_assert(raw_name: str):
    """名字 → 「断 URL」断言（拿不到佐证返回 None，由调用方留 TODO）。"""
    name = _clean(raw_name)
    if not name:
        return None
    try:
        from core.ui import page_facts as _pf
        # 「实时位置结果详情页」这类页面名是「入口名 + 视图后缀」：先认全名，
        # 不认识再剥**确定性后缀**（结果详情/详情/列表…）找入口名。剥完还不
        # 认识就是侦察里没有，留 TODO——不猜名字→路径映射。
        cand = name
        while cand and not _pf.knows(cand):
            trimmed = re.sub(r"(?:(?:结果)?(?:详情|列表|视图)|管理|主页|首页)$", "", cand)
            if trimmed == cand or len(trimmed) < 2:
                cand = ""
                break
            cand = trimmed
        if not cand:
            return None
        paths = _pf.page_paths()
    except Exception:                     # noqa: BLE001  无事实库 = 无佐证，留 TODO
        return None
    if len(paths) != 1:
        return None
    shown = name if cand == name else f"{name} → 入口「{cand}」"
    return (f'expect(page).to_have_url(re.compile(r"{re.escape(paths[0])}"))', "det",
            f"「{shown}」佐证自侦察数据 → 断 URL 含 {paths[0]}"
            "（多页项目需先补名字→路径映射，当前仅单页项目放行）")


# 「已勾选 20 辆」**刻意不放这里**：连提示语本身都不确定（已勾选/已选择/已选中/
# 共选择），属于「文案真值」不是「结构真值」，猜一个就等于制造假失败。它继续走
# 断言缓存 + 真值门（tests/test_assertion_truth_gate.py 里就是这条的真实用例：
# 快照没有「已勾选5辆」这个计数 → 缓存行也照样下架）。


def _result_set(src: str, module: str, step: str):
    """结果集断言：实现搬到 `assertion_table`（见那里的模块说明）。"""
    from core.ui.assertion_table import result_set as _rs
    return _rs(src, module, step)


# 控件存在性：「查询区展示「A」输入框与「B」下拉框」——真值是**控件在不在**，
# 不是「A」这两个字在不在正文里（前者点了名，后者断文案会假通过）。
_CTRL = re.compile(r"[「『]([^」』]{2,16})[」』]\s*(输入框|文本框|搜索框|下拉框|选择框)")
_CTRL_HIDE = re.compile(r"不展示|不显示|均不展示|隐藏|不可见|不出现|没有该")
# 控件名后面紧跟「为/显示/取值 + 引号值」的是**取值句**，归取值分支，不是存在性。
_CTRL_VALUE = re.compile(
    r"(?:输入框|下拉框|文本框|选择框|字段)[^，。；]{0,8}"
    r"(?:为|是|显示|展示|回填|取值)[^，。；]{0,4}[「『]")
# 页面地址明写：「页面地址为「/xxx」」/「URL 为「https://…」」
_EXPLICIT_PATH = re.compile(
    r"(?:页面地址|地址栏|地址|URL|url|链接)\s*(?:为|是|指向|跳转至|跳转到)?\s*"
    r"[「『]([^」』]{2,80})[」『]")
_PATH_LIKE = re.compile(r"^(?:https?://|/)")
# 「有/可见」类动词：控件存在性断言的判据（只在这些分句里认控件名）
_SHOW = re.compile(r"展示|显示|出现|可见|呈现|存在")
# 否定语境（按钮/控件不该出现）：只有紧邻名词的这一小段才算否定，# 免得把「保存成功后不展示【删除】按钮」之外的肯定句也判反
_NEG_NEAR = re.compile(r"不展示|不显示|隐藏|没有|不存在|去掉|移除|不可见")


def _control_visible(src: str, module: str, step: str):
    """「X」输入框/下拉框 可见 → 按 label 断控件可见（走 `_field` 定位链）。

    只在**句子里点名了控件类型**时生效；含隐藏/不展示类否定的整句不归这里管
    （那是「字段联动隐藏」断言，另一条路）。名字查无证据的不硬断——
    控件名可能是文档措辞，宁缺勿假。
    """
    if _CTRL_HIDE.search(src):
        return None
    if _CTRL_VALUE.search(src):              # 取值句：存在性盖不住，留给取值分支
        return None
    # 只在**描述「有/可见」的分句**里认控件名：「焦点定位到「X」输入框」「在「X」
    # 输入框输入…」是步骤/位置描述，断控件可见等于白送一条恒真断言。
    from core.ui import assertion_rules_compound as _cp
    names: list[tuple[str, str]] = []
    for part in _cp.parts(src):
        if not _SHOW.search(part):
            continue
        for m in _CTRL.finditer(part):
            name = _clean(m.group(1))
            if not name or any(name == n for n, _k in names):
                continue
            kind = "select" if m.group(2) in ("下拉框", "选择框") else "text"
            names.append((name, kind))
    if not names:
        return None
    try:
        from core.ui import page_evidence as _ev
        names = [(n, k) for n, k in names if _ev.check(n) != "miss"]
    except Exception:                        # noqa: BLE001  无证据上下文：按句式放行
        pass
    if not names:
        return None
    lines = []
    for name, kind in names[:4]:
        arg = '"%s"' % name if kind == "text" else '"%s", "select"' % name
        lines.append(f"expect(_field(page, {arg})).to_be_visible()")
    return ("\n".join(lines), "det",
            "控件存在性 → 按 label 断控件可见（「%s」）" % "」「".join(n for n, _k in names[:4]))


_RULES = (_dialog_close, _dialog_open, _tab_switch, _field_empty,
          _button_visible, _explicit_path, _nav_page, _result_set,
          _control_visible, _replay)


def structured(text: str, module: str = "", step: str = "") -> tuple[str, str, str]:
    """结构类句式 → (断言代码, 类别, 说明)。转不出返回 `("", "todo", "")`。

    调用方（`assertion_map._deterministic`）只在**所有猜字面量的规则都失败之后**
    调用本函数，所以这里可以放心按句式断言，不会抢掉确定性更高的规则。
    """
    src = str(text or "").strip()
    if not src:
        return "", "todo", ""
    for rule in _RULES:
        got = rule(src, module, step)
        if got:
            return got
    return "", "todo", ""
