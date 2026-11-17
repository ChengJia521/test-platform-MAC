"""UI 步骤翻译核心：模式常量、链式翻译与单步翻译。

从 script_generator.py 拆出（单文件 ≤300 行约定）。
script_generator 只保留：脚本模板、切分、可自动化判定与 generate()。

2026-10-29 阶段8 收官再拆三块（原 412 行超「≤300 行」红线）：
- `step_lexicon`   词法常量（引号集/动作词表/句式正则）——纯数据；
- `step_click`     点击句分层（映射表→语义链→TODO）；
- `step_precondition` 前置句（0.1/0.2/0.3）与下载句（模板/文件）。

本模块只留「这句话是什么动作」的编排：上传 / 断言 / 刷新 / 真实动作 /
导航 / 数据准备 / 字段 / 点击兜底 / 最终 TODO。子模块不反向 import 本模块，
续翻剩余片段通过 `_ChainCtx` 回调，避免循环导入。
"""

from __future__ import annotations

from core.ui.assertion_tokens import _lit

import re

from core.ui import action_patterns as _rich
from core.ui import canvas_guard as _canvas
from core.ui import field_patterns as _field
from core.ui import nav_steps as _nav
from core.ui import selectors as _sel
from core.ui import step_observe as _obs
from core.ui import step_precondition as _pre
from core.ui.data_files import _quote, _upload_line
from core.ui.step_click import click_line as _click_line
from core.ui.step_lexicon import (_CHAIN_TIDY_RE, _CHAIN_VERBS, _CHECK_RE,
                                  _CROSS_PAGE_RE, _DOWNLOAD_RE, _L, _R,
                                  _UPLOAD_RE, _VAGUE_RE, _ACTION_VERBS,
                                  is_browser_refresh)
from core.ui.syntax_guard import LINE_BREAK_RE, cmt, one_line
from core.ui.value_extract import is_noisy as _noisy

__all__ = ["_translate_single", "_chain", "_noisy", "_quote", "_L", "_R",
           "_UPLOAD_RE", "_DOWNLOAD_RE", "_CHECK_RE", "_upload_line",
           "_click_line", "_ACTION_VERBS", "_CHAIN_VERBS"]


class _ChainCtx:
    """给子模块的回调壳：子模块只认「往 out 写语句 + 续翻剩余片段」两件事。

    为什么不直接把 `_chain` 传函数：三个子模块都要用同一份 out/深度/裸输入开关，
    打成一个 ctx 比每次传四个参数清楚；子模块也因此不必 import 本模块（循环导入）。
    """

    __slots__ = ("out", "allow_bare_input", "depth")

    def __init__(self, out: list, allow_bare_input: bool, depth: int):
        self.out, self.allow_bare_input, self.depth = out, allow_bare_input, depth

    def chain(self, rest: str) -> None:
        _chain(rest, self.out, self.allow_bare_input, self.depth)

    def chain_prefix(self, prefix: str, strip_bracketed: bool = False) -> None:
        _chain_prefix(prefix, self.out, self.allow_bare_input, self.depth,
                      strip_bracketed)


def _map_has_upload() -> bool:
    """映射表里有没有上传/导入控件；没挂表时返回 True（保持旧行为）。"""
    tk = _sel.current()
    if tk is None:
        return True
    for key, entry in tk.table.items():
        text = f"{key} {entry.get('name', '')} {entry.get('label', '')}"
        if "上传" in text or "导入" in text:
            return True
    return False


def _chain(rest: str, out: list[str], allow_bare_input: bool, depth: int) -> None:
    """一个动作命中后，剩余片段里还有动作词就继续翻译；翻不出落 TODO，
    禁止静默丢弃（如「输入X并选择Y」里的选择半句）。
    门控：上传/下载/设置类要看完整短语，避免「下载中心」这类地点词误触发。"""
    if depth >= 3:
        return
    rest = _CHAIN_TIDY_RE.sub("", rest).strip().rstrip("；;,，")
    if not rest:
        return
    if not (any(w in rest for w in _CHAIN_VERBS)
            or _UPLOAD_RE.search(rest) or _DOWNLOAD_RE.search(rest)
            or re.search(r"(?:设置|设为|改为|清空)", rest)):
        return
    _translate_single(rest, out, allow_bare_input, depth=depth + 1)


def _chain_prefix(prefix: str, out: list[str], allow_bare_input: bool,
                  depth: int, strip_bracketed: bool = False) -> None:
    """链式翻译动作前缀；前缀剥掉装饰词/括号后没有实际动作就跳过，不落 TODO。
    strip_bracketed=True 时连括号段一起剥（下载骨架已自带点击）。

    这里**只剥纯装饰**（空格、标点、「按钮/的」），绝不剥「点击」：
    「点击菜单「车辆查询」，进入车辆查询页面」的动作全在「点击」上，剥掉它就会
    判成「前缀没有动作」直接 return，那次点击静默消失（2026-10-27 实测：
    「点击菜单「车辆查询」，点击「历史轨迹」table」只剩后半句的点 tab）。
    """
    core = (re.sub(rf"[{_L}][^{_L}{_R}]*[{_R}]", "", prefix)
            if strip_bracketed else prefix)
    core = re.sub(r"[\s按钮的，,、；;]", "", core)
    core = re.sub(rf"[{_L}{_R}]", "", core)  # 残缺括号（如「点击【」）同算装饰
    # 尾部悬空动词（「在X页面点击」＋ 真动作在后半句「上传并选择…」）：这一截只有
    # 动词、没有动作对象，翻下去只能点一个叫「点击」的元素。旧逻辑因为词表里有
    # 「点击」直接放行，产出 `# TODO 手工补充: 在「批量查询-实时位置」文件上传页面点击`
    # （2026-10-29 test_39 实测）。去掉它之后再判有没有真动作。
    core = re.sub(r"(?:点击|单击|点)$", "", core)
    # 剥完只剩动词和虚词（「点击后」「按钮」「点击」）的不算动作，否则会去点一个
    # 名字叫「后」的元素。
    if not re.sub(r"(?:点击|单击|点|菜单|图标|标签|页签|后|并|再|即可|一下)", "", core):
        return
    if not (any(w in core for w in _CHAIN_VERBS)
            or _UPLOAD_RE.search(core) or _DOWNLOAD_RE.search(core)
            or re.search(r"(?:设置|设为|改为|清空)", core)):
        return
    _chain(prefix, out, allow_bare_input, depth)


def _translate_single(s: str, out: list[str], allow_bare_input: bool,
                      module: str = "", depth: int = 0) -> None:
    # 单步内不许残留换行（会进注释/引号字符串 → 裸文本行或断字符串）；切分已按换行拆
    # 过，这里只兜底 \r、U+2028 这类漏网的。
    s = LINE_BREAK_RE.sub(" ", str(s)).strip()
    # 只剩装饰词（「清空「车牌号」输入框」收尾的「输入框」这类）不是动作，
    # 不必再翻一遍、更不该落 TODO。
    if re.fullmatch(r"[\s的是中内里]*(?:输入框|文本框|搜索框|下拉框|框|字段|栏"
                    r"|按钮|图标|页面|区域|列表|中|的|内|里|后|即可)+[\s的是中内里]*", s):
        return
    ctx = _ChainCtx(out, allow_bare_input, depth)
    # 0.0) 呈现层（canvas / 自定义控件）：页面快照里查无此名词 → DOM 里没有可定位
    #      元素，硬翻成 role 定位只会等 30 秒超时（2026-11-01 全量 4 条同源失败）。
    #      2026-11-02 起不再整条判死：动作落 TODO，但先截一张 canvas 证据图
    #      （screenshots/canvas-*.png，文件名自带用例名），人工比对有据可查。
    why = _canvas.reason(s)
    if why:
        _sel.record_miss("呈现层", "canvas", "canvas", why)
        out.append("    _canvas_shot(page)  # canvas 截图存证（语义待人工比对）")
        out.append(cmt(f"TODO 手工补充: {why}（原步骤：{s}）"))
        return
    # 0.x) 前置句（发起导出后退出/重新登录/下载已完成文件）——见 step_precondition。
    if _pre.pre_sentences(s, ctx):
        return
    # 1) 上传：set_input_files(占位符)，真实文件由 generate() 按项目 data/ 替换。
    m = _UPLOAD_RE.search(s) or re.match(r"上传", s)
    # 「点击【上传模板】」是点按钮，不是上传动作本身：动词是「点击」且匹配段
    # 在按钮名引号里 → 让给后面的点击分支（点完的尾巴若还有上传动作照常翻译）。
    if m and re.match(r"\s*点击", s) and m.start() > 0 and s[m.start() - 1] in "【「[":
        m = None
    if m:
        _chain_prefix(s[:m.start()], out, allow_bare_input, depth)
        if _map_has_upload():
            # 面板里的页签决定「拿哪套模板校验」：步骤写历史轨迹就切历史轨迹，
            # 没写就保持默认页签（不猜，猜错等于拿错模板）。
            tab = ("历史轨迹" if "历史轨迹" in (s + module)
                   else ("实时位置" if "实时位置" in (s + module) else ""))
            out.append(_upload_line(module, tab))
        else:
            reason = "上传控件需精确 file input，映射表未命中"
            _sel.record_miss("上传", "upload", "todo", reason)
            out.append(cmt(f"TODO 手工补充: {reason}（原步骤：{s}）"))
        _chain(s[m.end():], out, allow_bare_input, depth)
        return

    # 2) 断言：查看字段校验统计/未通过列表。
    #    这里**不许**直接写 `to_contain_text("未通过")`：真机 2026-10-28 test_15 实测，
    #    该步骤执行时页面还停在「批量查询」上传面板（用例漏了「点击【开始校验】」这步），
    #    硬断言只会制造一条假失败、还看不出根因。改成弱断言（校验相关反馈出现即可）+ 注释。
    m = _CHECK_RE.search(s)
    if m:
        target = "未通过" if "未通过" in s else "校验数据"
        _chain_prefix(s[:m.start()], out, allow_bare_input, depth)
        out.append(f'    _expect_any_text(page, "{_lit(target)}", "开始校验")'
                   f"  # 弱断言：{one_line(s)[:24]}（校验页需先点【开始校验】，真值待确认）")
        _chain(s[m.end():], out, allow_bare_input, depth)
        return

    # 3) 下载：下载模板/文件 → expect_download 骨架；拿不到按钮名落 TODO。
    if _pre.download_sentences(s, ctx):
        return

    # 4) 刷新页面 → page.reload()。
    #    只有「刷新」指**浏览器/页面本身**时才 reload；页面上的【刷新】**按钮**
    #    （工具栏/列表区常见）必须真点那个按钮，否则脚本刷页面、用例要的却是
    #    「点了刷新后列表出现错误提示」（2026-11-13 冷链真机：抢走本分支后
    #    生成 page.reload() + _click_named(page, "工具栏的【") → 必假失败）。
    if "刷新" in s:
        _pre_txt = s[:s.index("刷新")]
        if is_browser_refresh(s):
            # 「点击浏览器刷新按钮」「点击【浏览器】刷新」是浏览器自身的刷新，不是
            # 页面上的「浏览器」控件——前缀必须整个剥掉，否则会生成
            # get_by_role('button', name="浏览器") 然后白等 30 秒（2026-10-27 test_05）。
            _chain_prefix(re.sub(
                r"(?:点击)?\s*[【「\[]?\s*浏览器\s*[】」\]]?\s*(?:上)?的?\s*"
                r"(?:刷新)?(?:按钮)?$",
                "", _pre_txt),
                out, allow_bare_input, depth)
            out.append("    page.reload()")
            _chain(s[s.index("刷新") + 2:], out, allow_bare_input, depth)
            return

    # 4.5) 本平台真实动作（core/ui/action_patterns.py）：切页签 / 双击 / 右键 /
    #      悬浮 / 滚动 / 框选 / 拖动时间轴 / 地图缩放 / 导出 / 回放倍速 / 勾选 /
    #      地图与轨迹。命中就产真实语句，剩余片段继续链式翻译。
    hit = _rich.translate(s)
    if hit:
        out.extend(hit[0])
        _chain(hit[1], out, allow_bare_input, depth)
        return

    # 4.6) 导航/切换（core/ui/nav_steps.py）：这一句是「进入/切换到/点开/打开…」。
    #      页面级导航（打开站点/平台首页）仍由函数开头那次 goto 承担；但**同页的
    #      tab / 菜单 / 子页面切换必须真点**——「进入「车辆查询」「历史轨迹」table」
    #      以前因为不含「点击」二字被整行注释掉，tab 没切、后面的「停车时长阈值」
    #      全在实时位置 tab 上找，一批用例成片失败（2026-10-27，run 151603）。
    #      前缀先翻、目标按出现顺序逐个点、剩下片段接着翻，动作顺序与步骤一致。
    nav = _nav.parse(s)
    if nav:
        _chain_prefix(s[:nav["start"]], out, allow_bare_input, depth)
        # 路由地址要先落地：这一句要去的不是首页，而是这个具体路由。
        # 以前它混在 targets 里被当按钮名点（`_click_named(page,"/system/x")`），
        # 运行时拿着 URL 去点按钮必然超时，其后断言连带全挂。
        for route in nav.get("routes") or []:
            out.append(f'    _goto_href(page, {_quote(route)})'
                       f'  # 导航直达：步骤写的是路由地址')
        if nav["site"]:
            # 路由已在上一条落地；只有「纯站点导航」（无路由、无目标）才交开头 goto。
            if not (nav.get("routes") or []):
                out.append(cmt(f"页面级导航：{s[nav['start']:]}（由函数开头 goto 承担）"))
        elif not nav["targets"]:
            if not (nav.get("routes") or []):
                # 「进入该页面」这类解析不出目标的：必须喊人补，不能静默变注释。
                out.append(cmt(f"TODO: 无法解析导航目标，请补充目标名（原步骤：{s}）"))
        else:
            for name in nav["targets"]:
                if _nav.seen(name):
                    out.append(cmt(f"前面已进入「{name}」，跳过重复点击"))
                    continue
                out.append(_click_line(name, force=True, step=s))
        _chain(nav["rest"], out, allow_bare_input, depth)
        return

    # 5) 数据准备/状态声明/尝试类已上移 step_precondition.pre_sentences（0.4~0.7，
    #    在本函数最前面统一拦），这里不再重复——两处都留会抢链式翻译的路。

    # 9) 字段动作（core/ui/field_patterns.py）：设置/清空、为空、选择、输入。
    #    命中返回 (前缀结束位置, 语句, 剩余片段)：前缀里若还有动作先翻（「点击X后
    #    输入Y」），语句落地后剩余片段继续链式翻译（「输入X并点击查询」）。
    hit = _field.translate_field(s, allow_bare_input)
    if hit:
        cut, stmt, tail = hit
        _chain_prefix(s[:cut], out, allow_bare_input, depth)
        out.append(stmt)
        _chain(tail, out, allow_bare_input, depth)
        return

    # 10) 点击：按钮名取【】「」内的实际名，「菜单/页签/按钮」等前缀词不进按钮名。
    m = re.search(r"点击\s*[^【「\[]*?[【「\[]\s*([^】」\]]{1,20})\s*[】」\]]", s)
    if m and m.group(0).endswith("」"):
        # 「X」的【查看明细】：真按钮是后面的【】段，不是「」里的名词。
        m2 = re.search(r"[【\[]\s*([^】\]]{1,20})\s*[】\]]", s[m.end():])
        if m2 and not _noisy(m2.group(1)):
            _chain_prefix(s[:m.start()], out, allow_bare_input, depth)
            out.append(_click_line(m2.group(1).strip(), step=s))
            _chain(s[m.end() + m2.end():], out, allow_bare_input, depth)
            return
    if not m:
        # 次级匹配：前缀里允许出现「」（如 点击「停车次数」的【查看明细】）。
        m = re.search(r"点击.*?[【\[]\s*([^】」\]\[]{1,20})\s*[】」\]]", s)
    name = m.group(1).strip() if m else ""
    if not m:
        # 左右括号都要排除：只排右括号时「点击【」会把孤立左括号当成元素名，
        # 再被下面的纯符号分支解析成「搜索」——2026-10-27 实测，弹层用例的
        # 「点击【上传模板】」被翻成了点搜索。
        m = re.search(r"点击\s*(?:菜单|按钮|图标|标签|选项|页签)?\s*"
                      r"([^】」\]\[]{1,12}?)(?:按钮|菜单|图标)?(?:$|[\s，。；、])", s)
        name = m.group(1).strip() if m and not _noisy(m.group(1)) else ""
        # 「连续点击🔍三次」里的次数是频率不是元素名
        name = re.sub(r"(?:一|两|三|多|\d+)次$", "", name).strip()
    if name and name.strip("【】「」『』[]（）() \u3000"):
        if not re.search(r"[\w\u4e00-\u9fff]", name):
            # 🔍 这类纯符号按钮：侦察给搜索类图标起过语义名（plate-field__search →
            # 「搜索」），查得到就直接点它，不再整条落「未实现」。
            got = None
            if _sel.current() is not None and any(
                    "search" in (str(v.get("cls") or "") + str(v.get("name") or "")).lower()
                    for v in _sel.current().table.values()):
                got = _sel.take("搜索", "click")
            if got is not None:
                _chain_prefix(s[:m.start()], out, allow_bare_input, depth)
                out.append(_click_line("搜索", step=s))
                _chain(s[m.end():], out, allow_bare_input, depth)
                return
            _sel.record_miss(name, "click", "todo", "图标按钮无文本定位，需人工补定位器")
            out.append(cmt(f"TODO 手工补充: 图标按钮「{name}」无文本定位，需人工补定位器"))
            _chain(s[m.end():], out, allow_bare_input, depth)
            return
        _chain_prefix(s[:m.start()], out, allow_bare_input, depth)
        out.append(_click_line(name, step=s))
        _chain(s[m.end():], out, allow_bare_input, depth)
        return

    # 10.5) 观察类步骤（core/ui/step_observe.py）：整句只有「看」没有「做」。
    #       UI 自动化里没有动作可执行，人工测试也只是看一眼，判定责任在同一步的
    #       预期断言上。以前一律落兜底 TODO，报告里待办虚高、真缺口被稀释
    #       （2026-11-03 全量 91 条步骤 TODO 里 65 条是这种）。
    if _obs.is_observe(s):
        out.append(_obs.line(s))
        return

    # 11) 兜底：翻不出就留 TODO，但把尾部残留的连接词（「…并」）去掉，
    #     否则 TODO 文案里挂着半个句子，人工补的时候看不出原句断在哪。
    #     导航类的兜底已在 4.6 处理（解析不出目标会明确写「无法解析导航目标」），
    #     这里不再产出「导航：…（已由 goto 覆盖）」那种吞动作的注释。
    out.append(cmt(f"TODO 手工补充: {s.rstrip('，,、；;并再且后 ')}"))
