"""元素名同义词 / 开闸映射：用例与文档的叫法 ≠ 页面真实叫法。

为什么要有它（2026-10-29 全量 44/101 的失败里有 10 条栽在「找不到可点击的 X」）：
用例写的是产品文档里的叫法（【导出数据】【开始查询】【重新上传】【取消】），
页面上的真实文案却是另一套，而且**有的按钮要先点开前置按钮才渲染出来**。
这类差异不该靠改用例解决——用例表达的是业务意图，翻译层负责把它落到真实控件。

三条口径（全部有真机证据，见 docs/阶段6_同义词与断言口径_20261029.md）：

1. **词别名**：同义/简称，如「取消」→「返回」（「数据校验」弹窗底部只有【返回】）。
2. **开闸**：目标按钮在**弹窗里**，必须先点开前置按钮才出现——
   批量上传后的【开始查询】就在「数据校验」弹窗内（`probe_stage6.json`：
   面板按钮只有 下载模板/取消/开始校验，点【开始校验】后弹窗才出现【开始查询】）。
3. **图标**：页面没有文本，只有类名（下载中心每行是
   `download-item__action--download` / `--delete` 两个无字图标按钮）。

红线：命中同义词必须 `warnings.warn` 留痕，不能静默——静默换词会让「页面上到底
有没有这个按钮」这件事永远查不出来。
"""

from __future__ import annotations

# 用例/文档用词 → 页面真实文案（按优先级）。不含自身，自身由 `_click_alias` 先试。
ALIASES: dict[str, tuple[str, ...]] = {
    # 「数据校验」弹窗底部：返回 / 开始查询，没有【取消】
    "取消": ("返回",),
    # 实时位置结果详情页的导出入口叫【导出数据】（真机截图证据），反向也收一条
    "导出数据": ("导出",),
    "导出": ("导出数据",),
    # 数据校验弹窗里叫【开始查询】，面板上叫【开始校验】
    "开始校验": ("开始查询",),
    "开始查询": ("开始校验",),
    # 字段校验页（= 数据校验弹窗）的返回入口
    "重新上传": ("返回",),
}

# 目标按钮需要先「开闸」才渲染：{目标: (前置按钮, ...)}
GATES: dict[str, tuple[str, ...]] = {
    "开始查询": ("开始校验",),
}

# 通用交互动词同义词（不是业务词，是 UI 动词）：用例写「查询」而页面按钮叫
# 「搜索」是各系统通病，找不到就换词再试。与 core/run_bsk.py 的 _ALIAS 同源，
# 命中同义词照样 warnings.warn 留痕（见 _click_alias_inner）。
SYNONYMS: dict[str, tuple[str, ...]] = {
    "查询": ("搜索", "检索", "查找"),
    "搜索": ("查询", "检索", "查找"),
    "检索": ("查询", "搜索"),
    "新增": ("新建", "添加", "创建"),
    "新建": ("新增", "添加", "创建"),
    "添加": ("新增", "新建", "创建"),
    "创建": ("新增", "新建", "添加"),
    "保存": ("提交", "确定", "确认"),
    "提交": ("保存", "确定", "确认"),
    "确定": ("保存", "提交", "确认"),
    "确认": ("保存", "提交", "确定"),
    "删除": ("移除",),
    "移除": ("删除",),
    "修改": ("编辑", "更新"),
    "编辑": ("修改", "更新"),
    "更新": ("修改", "编辑"),
    "导出": ("下载",),
    "下载": ("导出",),
    "重置": ("清空", "恢复默认"),
    "清空": ("重置",),
    "详情": ("查看",),
    "查看": ("详情",),
    "关闭": ("取消", "返回"),
    "取消": ("关闭", "返回"),
}

# 无文本图标按钮 → CSS（真相：快照 vehicle-query.打开下载中心面板.html +
# probe_stage7.json#download：浮动按钮 cls=download-fab、aria-label=打开下载中心）
ICON_HINTS: dict[str, tuple[str, ...]] = {
    "删除": (".download-item__action--delete",),
    "下载": (".download-item__action--download",),
    # 「下载中心」在页面上没有这个名字的控件：入口是右下角**浮动按钮**，
    # aria-label 才是「打开下载中心」。用例写「进入/打开「下载中心」」，
    # 语义链全灭 → 按 CSS 精确命中（2026-10-29 全量 51/77/93/97/98 五条同源）。
    "下载中心": ('button.download-fab[aria-label="打开下载中心"]',),
    # 结果列表页左上角【返回】：纯图标 ‹（u-button is-text query-panel-header__back，
    # 无文本无 aria，probe_stage7b.json#header_list 实证）→ 全量 55/58×2 同源失败。
    # 注意：文字「返回」的定位在语义层先试（数据校验弹窗底部就是文字【返回】），
    # 这条 CSS 只在语义层全灭（结果列表页）才兜底，不会误伤弹窗。
    "返回": ("button.query-panel-header__back",
             "button.back-btn"),  # 后者=卡片详情视图的 ‹（probe_stage7c 实证）
}
ICON_HINTS_DEFAULT: dict[str, tuple[str, ...]] = dict(ICON_HINTS)

# 拼进生成脚本的运行时 helper（依赖 _vis_first/_ready/_settle_click/_loc_left_ms，
# 必须注册在 CLICK_HELPERS 之后）。三个字典由 __*_REPR__ 占位符注入：
# 内置默认 ⊕ config/vocab_names.json 叠加（core/ui/element_names.use）。
ALIAS_HELPERS = '''
def _name_pattern(name):
    """名字 → **空白无关**的正则（去掉全部空白后逐字插入空白量词）。

    中文两字按钮被框架拆开排版是常态（uView/Element 的「确 定」「取 消」），
    而 Playwright 的 name=/get_by_text 都是**逐字连续子串**匹配：
    「确定」在「确 定」里并不连续，精确与非精确**全部 count=0**（2026-11-15
    实测 7 种写法只有带空格的 has-text 命中），L2 的 `:has-text("确定")`
    同样 0 命中，所以整条降级链一起失守。
    归一成「确」+空白量词+「定」的模式后，三种写法都能命中，且不会误伤
    「确认」这类别的词（逐字仍要顺序一致）。只做**空白**归一，不改文案、
    不做模糊推断——框架级呈现差异，不进项目词表。
    """
    sq = "".join(str(name or "").split())
    if not sq:
        return ""
    # 锚定：Playwright 传 regex 时忽略 exact，锚住才是「整名相等」语义
    return r"^\\s*" + r"\\s*".join(re.escape(c) for c in sq) + r"\\s*$"


def _name_candidates(name):
    """按钮名候选：原名 + 空白无关正则（正则在最后，原名能命中时行为不变）。

    必须 compile 再传：Playwright 只有收到 Pattern 才走正则，传字符串一律按字面量。
    """
    n = str(name or "")
    pat = _name_pattern(n)
    return [n] if not pat else [n, re.compile(pat)]


# --------------------------------------------------------------- 同义词 / 开闸
# 用例/文档用词 → 页面真实可点文案。证据：docs/阶段6_同义词与断言口径_20261029.md
_NAME_ALIASES = __NAME_ALIASES_REPR__
# 目标按钮要先「开闸」才渲染/才可点：批量上传后【开始查询】在「数据校验」弹窗里；
# 反馈弹窗开着时 fab 被模态遮罩盖住（run 20261029-172158 test_07 截图实证），
# 真实用户会先点【取消】关弹窗再去点下载中心浮动按钮。
_NAME_GATE = __NAME_GATE_REPR__
# 图标开闸：目标按钮在语义链全灭后需要先点一个**无文本图标**才出现。
# 实证（run 20261029-165524 test_18 截图）：点车辆卡片进入地图详情视图，
# 浮动面板无「导出数据」；点页头「返回」图标回主页后按钮才在。
_NAME_ICON_GATE = {
    "导出数据": ("返回",),
}
# 无文本图标按钮 → CSS（由 core/ui/element_names.ICON_HINTS 生成，两处永不漂移）。
# 语义层（role/label/text/title/aria）对这些目标必然全灭，CSS 是唯一定位途径。
_NAME_ICONS = __ICON_HINTS_REPR__


def _click_icon(page, name) -> bool:
    """按 ICON_HINTS 的 CSS 点图标按钮；命中必须 warn 留痕。

    只在语义链与同义词全灭后调用——「返回」在数据校验弹窗里是文字按钮，
    语义层会先命中，轮不到这里的页头图标 CSS，不会串台。

    找到可见候选后必须 _loc_budget_begin() 重置预算：本层在主链耗尽 45s
    后才轮到，_loc_left_ms 会返回 1ms 快速失败（子集 run 20261029-165524
    的 51/77 实证），有候选时重置才有机会等 _ready + click。
    """
    for css in _NAME_ICONS.get(name, ()):
        try:
            got = _vis_first(page.locator(css), strict=True)
            if got is None:
                continue
            _loc_budget_begin()
            _ready(got).click(timeout=_loc_left_ms(_TIMEOUT_ACTION))
            _settle_click(page)
            warnings.warn("「%s」按图标 CSS 走 %s 定位——页面无该文案，语义链全灭"
                          % (name, css))
            return True
        except Exception:
            continue
    return False


def _click_alias(page, name) -> bool:
    """主定位链全灭后按「同义词 / 开闸」再试一次；命中必须留痕，不许静默。

    整段包在 try 里：这一层是**额外机会**，任何异常都不能盖掉主链真正的原因
    （比如「页面处于错误态」这种更准确的报错）。
    """
    try:
        return _click_alias_inner(page, name)
    except Exception:
        return False


def _click_alias_inner(page, name) -> bool:
    gated = False
    for gate in _NAME_GATE.get(name, ()):
        try:
            got_gate = _vis_first(page.get_by_role("button", name=gate, exact=True),
                                  strict=True)
            if got_gate is None:
                continue
            _loc_budget_begin()   # 本层在主链耗尽 45s 后才轮到：不重置全链 1ms 必死
            _ready(got_gate).click(timeout=_loc_left_ms(_TIMEOUT_ACTION))
            _settle_click(page)
            page.wait_for_timeout(900)      # 等弹窗把后续按钮渲染出来
            gated = True
        except Exception:
            continue
    # 图标开闸：「返回」图标只在地图详情视图出现，主页没有 →
    # _click_icon 找不到即静默跳过，无副作用（run 20261029-165524 test_18）。
    for gate in _NAME_ICON_GATE.get(name, ()):
        try:
            if _click_icon(page, gate):
                page.wait_for_timeout(900)   # 等主页查询面板渲染出目标按钮
                gated = True
        except Exception:
            continue
    for alt in (name,) + tuple(_NAME_ALIASES.get(name, ())):
        for how, loc in (("button", page.get_by_role("button", name=alt, exact=True)),
                         ("link", page.get_by_role("link", name=alt, exact=True)),
                         ("text", page.get_by_text(alt, exact=True))):
            got = _vis_first(loc, strict=True)
            if got is None:
                continue
            _loc_budget_begin()   # 同上：有候选就该给它完整的等待预算
            _ready(got).click(timeout=_loc_left_ms(_TIMEOUT_ACTION))
            _settle_click(page)
            warnings.warn("「%s」按同义词走 %s 定位（实际点「%s」%s）—— 页面无该文案"
                          % (name, how, alt, "，先点开门弹窗" if gated else ""))
            return True
    # 文字层全灭再试无文本图标（下载中心浮动按钮 / 结果列表页返回 ‹）。
    if _click_icon(page, name):
        return True
    return False
'''


def alias_of(name: str) -> tuple[str, ...]:
    """这个名字的全部候选（自身 + 别名），供离线体检/单测用。"""
    n = str(name or "").strip()
    return (n,) + tuple(a for a in ALIASES.get(n, ()) if a != n)


# 运行时字典默认值（与模块级 ALIASES/GATES 同源；_NAME_GATE 比 GATES 多一条
# 「下载中心」——反馈弹窗开着时 fab 被遮罩盖住，先点【取消】再开 fab）。
def _merge_synonyms() -> dict[str, tuple[str, ...]]:
    """内置别名 ⊕ 通用同义词：同义词**追加**在已有候选之后，不覆盖既有条目。"""
    out: dict[str, tuple[str, ...]] = {
        "取消": ("返回",), "导出数据": ("导出",), "导出": ("导出数据",),
        "开始校验": ("开始查询",), "开始查询": ("开始校验",), "重新上传": ("返回",),
    }
    for k, vals in SYNONYMS.items():
        if k in out:            # 已有真机证据条目优先：不拿通用同义词覆盖它
            continue
        cur = [v for v in vals]
        out[k] = tuple(cur)
    return out


_RT_ALIASES_DEFAULT: dict[str, tuple[str, ...]] = _merge_synonyms()
_RT_GATES_DEFAULT: dict[str, tuple[str, ...]] = {
    "开始查询": ("开始校验",), "下载中心": ("取消",),
}
_RT_ALIASES: dict[str, tuple[str, ...]] = dict(_RT_ALIASES_DEFAULT)
_RT_GATES: dict[str, tuple[str, ...]] = dict(_RT_GATES_DEFAULT)


_ALIAS_TMPL = ALIAS_HELPERS     # 原始模板快照（含占位符）——重建永远从它出发


def _build_helpers() -> str:
    """按当前词表拼运行时 helper（repr 注入，两处永不漂移）。"""
    return (_ALIAS_TMPL
            .replace("__NAME_ALIASES_REPR__", repr(_RT_ALIASES))
            .replace("__NAME_GATE_REPR__", repr(_RT_GATES))
            .replace("__ICON_HINTS_REPR__", repr(ICON_HINTS)))


def use(project: str = "") -> None:
    """重载词表：内置默认 ⊕ config/vocab_names.json 叠加，重建注入模板。

    use("")（或项目无配置文件）= 内置默认原样 —— 行为与历史版本逐字节一致。
    叠加语义：同名键**追加**候选（不替换），保证内置证据条目永不丢失。
    """
    global ALIAS_HELPERS
    try:
        from core import project_config as _pc
        from core import registry_schema as _rs
        ov = _pc.load(project, "vocab_names.json", None, cache=False) or {}
        errs = _rs.validate_vocab("names", ov)
        if errs:
            import warnings
            warnings.warn("vocab_names.json 有 %d 处不合规（首位：%s），"
                          "按空叠加处理" % (len(errs), errs[0]))
            ov = {}
    except Exception:                          # noqa: BLE001
        ov = {}

    def merge(base: dict, extra: dict) -> dict:
        out = {k: tuple(v) for k, v in base.items()}
        for k, vals in (extra or {}).items():
            cur = list(out.get(str(k)) or ())
            for v in (vals if isinstance(vals, (list, tuple)) else [vals]):
                v = str(v)
                if v and v not in cur:
                    cur.append(v)
            out[str(k)] = tuple(cur)
        return out

    ov_aliases = ov.get("aliases") or {}
    ov_gates = ov.get("gates") or {}
    ov_icons = ov.get("icon_hints") or {}
    merged_a = merge(_RT_ALIASES_DEFAULT, ov_aliases)
    merged_g = merge(_RT_GATES_DEFAULT, ov_gates)
    merged_i = merge(ICON_HINTS_DEFAULT, ov_icons)
    ALIASES.clear(); ALIASES.update(merged_a)
    GATES.clear(); GATES.update(merged_g)
    ICON_HINTS.clear(); ICON_HINTS.update(merged_i)
    _RT_ALIASES.clear(); _RT_ALIASES.update(merged_a)
    _RT_GATES.clear(); _RT_GATES.update(merged_g)
    ALIAS_HELPERS = _build_helpers()


def gate_of(name: str) -> tuple[str, ...]:
    return tuple(GATES.get(str(name or "").strip(), ()))


def icon_of(name: str) -> tuple[str, ...]:
    return tuple(ICON_HINTS.get(str(name or "").strip(), ()))


# 导入期按内置默认构建一次（无叠加 = 与历史版本逐字节一致）。
ALIAS_HELPERS = _build_helpers()
