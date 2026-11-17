"""确定性断言规则链：一条预期 → (断言代码, 类别, 说明)（从 assertion_map 拆出）。

只放「句式 → 断言」的规则本体与**主链编排顺序**，按优先级从上到下尝试；
分组分支拆在两份子模块里（本文件在对应位置调用，顺序即语义）：
- `assertion_rules_value`  字段取值类（「「A」显示V」/ 起止同值 / 相对时间…）；
- `assertion_rules_weak`   弱断言/数据依赖类（条数统计 / 过渡态 / 提示降级…）。
编排（覆盖行 → 确定性 → LLM 缓存 → TODO 兜底）在 assertion_map.one。
类别：text/neg/url/value/weak/todo。

通用性红线：规则只认**语言句式**（显示/为/行号/选中态…），业务字段名、页面
弹窗名不进代码——示例一律用「××」占位。
"""

from __future__ import annotations

import re

from core.ui.assertion_tokens import (
    _DETAIL_RE, _LOGIN_OK_RE, _LOGIN_RE, _NEG_RE, _NOISE, _STATUS_RE, _TIP_RE,
    _clean, _lit, tokens,
)
from core.ui.assertion_rules_value import value_branch  # noqa: F401  分支组1
from core.ui.assertion_rules_weak import weak_branch    # noqa: F401  分支组2
from core.ui.assertion_rules_nav import nav_branch      # noqa: F401  分支组3
from core.ui.assertion_rules_state import state_branch  # noqa: F401  分支组4

# 配对步骤里的控件主语（「在「订单号」输入框输入…」→ 订单号）：步骤与预期一一
# 对应是平台硬约束，预期没写主语时借步骤的不算猜。
_STEP_FIELD_RE = re.compile(
    r"[「『]([^」』]{2,20})[」』]\s*(?:输入框|下拉框|文本框|选择框|字段|栏)")


def _field_from_step(step: str) -> str:
    """从配对步骤里取控件名；取不到返回空串（由调用方决定留 TODO）。"""
    m = _STEP_FIELD_RE.search(str(step or ""))
    return _clean(m.group(1)) if m else ""


# 「「X」输入框占位提示显示「Y」」→ 断 placeholder 属性，不断正文文本。
# placeholder 不进 textContent，用 `to_contain_text` 断它 100% 假失败。
_PLACEHOLDER_RE = re.compile(
    r"[「『]([^」』]{1,16})[」』]\s*(?:输入框|文本框|搜索框|字段)?\s*"
    r"(?:的)?\s*(?:占位提示|占位符|placeholder)\s*(?:显示|为|是)?\s*[为]?\s*"
    r"[「『]([^」』]{1,40})[」』]", re.I)

# 「页面提示「X」，结果区不展示 Y」：正向提示在前、否定结论在后。
_PROMPT_THEN_NEG = re.compile(
    r"(?:页面|弹窗|界面)?(?:提示|报错|弹出提示|显示提示)\s*[「『]([^」』]{2,40})[」』]")
# 后半句的否定落点（没有它就只是一句普通提示，交给后面的提示分支）
_PROMPT_NEG_TAIL = re.compile(r"不展示|不出现|未出现|不显示|不进入|不发起|无结果|被拒绝")


def _tab_evidence(name: str) -> bool:
    """页面真有一个同名 tab 吗——先查侦察映射表（role=tab），再查快照文本。

    「选中态」这类断言的靶子是 `get_by_role("tab")`，名字若其实是模块名/菜单名，
    30 秒也找不到。所以只在有证据时才落这条断言，没证据退回后面的通用分支。
    """
    try:
        from core.ui import page_evidence as _pe
        proj = _pe._project()
    except Exception:                        # noqa: BLE001
        return True                          # 连证据模块都取不到：不在本层判真伪
    if not proj:
        return True                          # 无项目上下文（离线/单测）：不拦
    try:
        from core.ui import selector_map as _sm
        table = _sm.load_page(proj, "")
        for ent in (table or {}).values():
            if isinstance(ent, dict) and str(ent.get("role") or "") == "tab" \
                    and str(ent.get("name") or "") == name:
                return True
    except Exception:                        # noqa: BLE001
        pass
    try:
        return bool(_pe.has(name, proj))
    except Exception:                        # noqa: BLE001
        return True


def _deterministic(text: str, module: str = "", step: str = "") -> tuple[str, str, str]:
    """确定性规则：一条预期 → (断言代码, 类别, 说明)。类别：text/neg/url/value/todo。"""
    src = str(text or "").strip()
    if not src:
        return "", "todo", "预期为空"
    # ⓿ 预期自带【待确认】：连用例作者都没定下来，不许生成硬断言。
    #   打了这个标记 → 交给断言缓存（有页面证据的按证据断），否则留 TODO。
    #   必须认带描述的变体（【待确认提示文案】等隐形标记）；先净化再判死：
    #   剥掉未知片段后还剩完整可断言内容就照断。净化只能放这里——one() 的
    #   ⓿ 覆盖行是有真机证据的定稿断言，入口处净化会让它失效（stage7 抓到过）。
    from core import pending_mark as _pmark
    marked = _pmark.has_mark(src)          # 原句带待确认：后面不许做大胆拆分
    if marked:
        clean, ok = _pmark.sanitize(src)
        if not ok:
            return ("# TODO: 需人工补断言（预期标注【待确认】，真值未定）",
                    "todo", "待确认的预期不做硬断言")
        src = clean
    # ⓿.2 条件句式预期：「若A则B；若未A则C」是两个互斥分支，任何单断言都只能
    #     覆盖其一，断另一个必假失败（2026-11-02 真机 test_59：整句落成
    #     to_contain_text("保留")）。诚实的产物是 TODO，让用例按确认口径拆开。
    if re.search(r"若[^，。；]{2,40}则|如果[^，。；]{2,40}则", src):
        return ("# TODO: 需人工补断言（条件句式预期：若A则B/否则C 无法用单断言表达，"
                "按确认口径拆成两条用例或两条断言）", "todo", "条件句式预期")
    # ⓿.3 「保留【X】」：真值是「X 还在页面上」，不是「保留」二字——断字面
    #     「保留」在页面上永远查无此词（PRD 叙述语，不是界面文案）。只认括号
    #     形态（用例模板里入口/图标都带【】），裸写的「保留」不硬猜对象名。
    m_keep = re.search(r"保留\s*[【\[]([^\】\]]{2,16})[】\]]", src)
    if m_keep:
        name = m_keep.group(1).strip()
        from core.ui import page_evidence as _ev
        if name and _ev.has(name):
            return (f'expect(page.get_by_text("{_lit(name)}").first).to_be_visible()',
                    "weak", f"「保留{name}」→ 断该入口仍在页面（弱断言，不锁位置）")
        return ("# TODO: 需人工补断言（「保留X」的 X 页面查无证据，入口名待确认）",
                "todo", "保留对象无页面证据")
    # ⓿.5 「「X」table为选中态」：页签是 `role="tab"` + `aria-selected="true"`
    #      （快照证据），这是确定性断言。以前落 TODO，或把 tab 名当字段断
    #      `_field(page,"××")`（tab 不是字段，必找不到）。
    m_tab = re.search(r"[「『]([^」』]{2,12})[」』]\s*(?:table|Table|页签|标签页|Tab)"
                      r"[^，。；]{0,8}选中", src) \
        or re.search(r"(?:默认|当前|初始)?\s*选中\s*[「『]([^」』]{2,12})[」』]"
                     r"\s*(?:table|Table|页签|标签页|Tab)?", src)
    if m_tab:
        tab = _clean(m_tab.group(1))
        # 只在页面真有一个同名 tab 时才这么断：句子里的名字也可能是模块/菜单名，
        # 拿它 get_by_role("tab") 会 30 秒找不到（LLM 侧已经拒过一次这种情况）。
        if _tab_evidence(tab):
            return (f'expect(_by_role(page, "tab", "{tab}"))'
                    f'.to_have_attribute("aria-selected", "true")', "text",
                    f"「{tab}」为选中态 → 断 tab 的 aria-selected（快照有 role=tab 证据）")
    # ⓿.6 「未通过列表第 N 行…校验失败原因「X」」必须**排在最前**：这类预期常同时
    #     写「字段A显示V1」，字段取值分支会先命中 → 去查询条件区找字段必然报
    #     「没有显示值」（语境更强的行断言先判）。未通过列表是标准表格（行号/
    #     字段列/校验失败原因 各占一列），连成一句的「行号N」在页面上永远不成立
    #     → 改为**两列**断言：行号列有数字 + 该原因的那一行存在。行号真值由数据
    #     文件第几行决定（用例常与数据差一行），不锁死。
    row_m = re.search(r"行号\s*\d{0,3}[、，,]?.*?校验失败原因\s*[「『\"']([^」』\"']{2,20})[」』\"']",
                      src)
    reason = row_m.group(1) if row_m else ""
    if not row_m:
        # 同一张未通过列表的另一种写法：「字段为「X」，原因为「Y」」——真值同
        # 「校验失败原因」，走同一条 _expect_row。必须在这里接：这类句子常带
        # 「6 个月」「时间跨度」等时间词，再晚一步就被时间兜底降级成 TODO
        #（2026-11-17 样例稿实测 4 条）。
        alt = re.search(r"字段为\s*[「『\"']([^」』\"']{1,20})[」』\"']\s*[,，；;]\s*"
                        r"原因为\s*[「『\"']([^」』\"']{2,40})[」』\"']", src)
        if alt:
            row_m, reason = alt, alt.group(2)
    if row_m:
        # 行内值锚点（`also`，多值用 | 分隔，全部必须命中同一行）：多条产品文案
        # 相同时靠值区分错在哪条；预期点名了行内其它列时，抽成锚点才能证明断的
        # 是那一行（只断原因会被误判成查询条件字段取值）。
        vals: list[str] = []
        for fm in re.finditer(
                r"([\u4e00-\u9fa5]{2,8})(?:[（(][^）)]{0,10}[）)])?显示"
                r"([^、，,；;。\s]{1,14})", src):
            if "行" in fm.group(1) or fm.group(2).startswith("行号"):
                continue                      # 「该行显示行号3」不是列值，是行号本身
            v = fm.group(2).strip()
            if v in ("为空", "-", "无", "空"):
                continue                      # 空值列在列表里显示「-」，断字面「为空」不稳
            if "阈值" in fm.group(1):
                v = v if v.endswith("分钟") else v + "分钟"
            if v not in vals:
                vals.append(v)
        also = "|".join(vals)
        args = f'"{reason}"' + (f', also="{also}"' if also else "")
        return (f'_expect_row(page, {args})', "det",
                "未通过列表按两列断言（行号列 + 该原因行）；行号具体值随数据文件，不锁死"
                + ("；行内锚点 " + also if also else ""))
    # ① 方位值 / 经纬度格式：页面上是带度数符号的格式串，文档写法与之不一致
    #    → 断格式，不断具体值（度数随数据变）。
    if "方向" in src and re.search(r"[（(]\s*\d+\s*°\s*[）)]", src):
        return ('expect(page.locator("body")).to_contain_text('
                're.compile(r"(?:正北|东北|正东|东南|正南|西南|正西|西北)[（(]\\d+°[）)]"))',
                "text", "方向值页面格式「东北(2°)」→ 断方位中文+度数（度数随数据变，不断死）")
    #    撇号口径（探针实证）：页面真实文本用 **ASCII 撇号 '**，不是 prime ′；
    #    N 与度数间空格不稳定 → 两种撇号、有无空格都收。
    if re.search(r"°\s*\d+(?:\.\d+)?\s*['′′]", src):
        return ('expect(page.locator("body")).to_contain_text('
                're.compile(r"\\d+°\\d+(?:\\.\\d+)?[\'\u2032\u2019]\\s*N\\s*'
                '\\d+°\\d+(?:\\.\\d+)?[\'\u2032\u2019]\\s*E"))',
                "text", "经纬度页面格式「24°4.875' N 101°34.960' E」→ 断度分格式"
                        "（撇号 ASCII/prime 都收，不补前导零）")
    # ② 字段取值类分支组：「「A」显示V」/ 起止同值 / 大写标识 / 未写字段名 / 相对时间。
    #    命中即返回；没命中（None）才继续主链——顺序与拆分前逐字一致。
    hit = value_branch(src, step)
    if hit:
        return hit
    # ②.5 「展示「A」「B」…共 N 项」→ **逐项断存在**：只断第一项等于没断全
    #     （实测「查询区展示 7 项条件」被断成 body 含「追踪号」，其余 6 项没断；
    #     而「追踪号」在查询区与表头同名，按「恰好 1 处」判还会假失败）。
    #     守卫：① 引号项要紧跟在展示类动词后；② ≥2 项；③ 「为空/不可用/未选中」
    #     这类否定态不走这里（field_empty 等分支更早命中）。
    if not _NEG_RE.search(src) and not re.search(r"为空|不可用|禁用|未选|不可点|置灰", src):
        m_items = re.search(
            r"(?:展示|显示|包含|列出|呈现)[^，。；「」『』]{0,12}"
            r"((?:[「『][^」』]{1,20}[」』][、,和及]?){2,})", src)
        if m_items:
            items = re.findall(r"[「『]([^」』]{1,20})[」』]", m_items.group(1))
            if len(items) >= 2:
                lines = ['expect(page.get_by_text("%s", exact=True).first)'
                         '.to_be_visible()' % it for it in items]
                return ("\n".join(lines), "det",
                        "「%s」等 %d 项逐项可见" % (items[0], len(items)))
    # ③.0 动态复制文案 / 测试数据守卫 / 控件状态：确认框与 Toast 复制文案、录入
    #     的合成值、复选框/下拉/页签状态都是可断言目标，不因静态查无此词落 TODO。
    from core.ui import assertion_rules_dynamic as _dyn
    # 结构句优先于测试数据守卫：「「追踪号」输入框取值为「GJSQ99999999」」里
    # 引号内确实是合成数据，但这是**控件取值**不是正文文案——守卫先跑会把
    # 它翻成 to_contain_text(值)，输入框里的值根本不在 innerText 里，必假失败。
    hit = state_branch(src, step) or _dyn.dynamic_branch(src)
    if hit:
        return hit
    # 否定期望的真值必须取「不展示」**之后**的内容：取到前半句的字段名，
    # 就变成「断言页面上没有某字段」——页面明明有，必假失败。
    neg_m = _NEG_RE.search(src)
    toks = tokens(src[neg_m.start():] if neg_m else src, names_ok=bool(neg_m))
    neg = bool(neg_m)
    if _LOGIN_RE.search(src):
        return ('expect(page).to_have_url(re.compile("login", re.I))', "url",
                "预期要求跳转登录页 → URL 含 login")
    if _LOGIN_OK_RE.search(src):
        # 「登录成功，进入首页」是**权限/越权用例的前置证明**：没登进去，后面
        # 「能看到/不能看到某入口」全无意义。真值只有一个可靠落点——URL 已离开
        # 登录页；不断具体首页路径（项目里没有登记首页路由，断死就是编造）。
        return ('expect(page).not_to_have_url(re.compile("login", re.I))', "url",
                "预期要求登录成功 → URL 已离开登录页（首页路由未登记，不断具体路径）")
    m_ph = _PLACEHOLDER_RE.search(src)
    if m_ph:
        # 「「X」输入框占位提示显示「提示语」」→ 断 placeholder 属性。
        # 不能断 body 文本：placeholder 不进 textContent，`to_contain_text`
        # 100% 假失败。这条句式是本轮唯一能证明「占位提示写得对」的断言。
        ph = m_ph.group(2)
        return (f'expect(page.get_by_placeholder("{_lit(ph)}")).to_be_visible()', "value",
                f"占位提示「{ph}」→ 该 placeholder 的输入框可见（placeholder 不进正文文本）")
    m_pn = _PROMPT_THEN_NEG.search(src)
    if m_pn and _PROMPT_NEG_TAIL.search(src) and not re.search(
            r"[不未无没]", src[max(0, m_pn.start() - 8):m_pn.start()]):
        # 「页面提示「X」，结果区不展示 Y」：一句里两个落点。取**正向提示**——
        # 它有字面量、能判真假；后半句「不展示 Y」是提示成立后的必然结果
        # （校验拦住就不出结果）。旧链从「不展示」开始取 token，前半句的正向
        # 真值被整句吞掉，落 TODO（实测 3 条）。
        return (f'expect(page.locator("body")).to_contain_text("{_lit(m_pn.group(1))}")',
                "text", f"提示文案「{m_pn.group(1)}」出现 → 校验已拦截，结果区不出数据")
    if toks and (neg or not _TIP_RE.search(src)):
        # 确定性抽到的字面量也要过证据闸：引号里可能就是菜单名/构件名，断死必假
        # 失败。提示句例外（非否定）：「修改成功」这类状态话术会被滤掉，而提示
        # 降级规则恰好要接这类 token（内部自带证据检查），滤掉它就永远落 TODO。
        from core.ui import page_evidence as _ev
        toks = [t for t in toks if not _ev.suspicious(t, module)] or toks[:0]
    if toks and neg:
        tok = toks[0]
        return (f'expect(page.locator("body")).not_to_contain_text("{_lit(tok)}")',
                "neg", f"预期「不出现 {tok}」→ 正文不得包含")
    # ③ 弱断言/数据依赖分支组：条数统计弹窗 / 过渡态 / 详情数据 / 渲染条数 /
    #    展示片段 / 提示类降级。命中即返回；没命中才落到最后的字面量兜底。
    hit = weak_branch(src, toks, neg, step)
    if hit:
        return hit
    # ③.2 导航落地/查询反馈：这两类预期通常**没有引号字面量**，必须在
    #     `if toks:` 之前接，否则永远到不了。
    hit = nav_branch(src, toks, neg, module=module, step=step)
    if hit:
        return hit
    # ③.5 字段别名兜底：确定性抽到的字面量在页面查无此词，但它在项目字段别名表
    #     里（config/vocab_alias.json 的 field_alias——同一个字段页面叫法不同是
    #     **项目事实**）→ 断「任一别名可见」的弱断言，而不是断文档措辞必假失败
    #     （真机判例：文档叫法与页面真值不同，别名表一配即解）。
    if toks and not neg:
        from core.ui import field_alias as _fa
        from core.ui import page_evidence as _ev
        al = _fa.aliases(toks[0])
        if al and _ev.check(toks[0]) == "miss":
            extra = "".join(', "%s"' % a for a in al)
            return (f'_expect_any_text(page, "{toks[0]}"{extra})', "weak",
                    f"「{toks[0]}」页面查无此词但有字段别名 → 断任一叫法可见"
                    f"（{' / '.join(al)}）")
    if toks:
        # 取**最长**的那个字面量：一句话里常同时出现列名与值
        #（「「X 列」的取值为「Y 值」」），取第一个会断成列名本身
        # ——对同一张表恒真，等于没断（实测这类假断言 30+ 句）。
        tok = max(toks, key=len)
        # 一位数（「列表「张三」记录仍为 1 条」）断「正文包含 1」在页面上恒真，
        # 评审一眼就看出没判据。没有任何可断对象时老实留 TODO，不产假断言。
        if len(tok) < 2 and tok.isdigit():
            return ("# TODO: 需人工补断言（真值只有一位数，断「正文包含该数字」无判别力；"
                    "应改断具体字段取值、条数或记录状态）", "todo", "短数字不可断正文")
        # 隐藏类句（「…字段隐藏」「不显示「X」」）：断「出现该词」正好与句子相反，
        # 是必假失败。要在弹窗容器内断不可见，容器范围得人工确认 → 老实留 TODO。
        # 2026-11-12 实测：C 稿 18 句被断成正向出现（评审一眼毙）。
        if re.search(r"隐藏|不展示|不显示|均不展示|不可见", src):
            return ("# TODO: 需人工补断言（隐藏/否定类：需在弹窗或表单容器内断不可见，"
                    "容器范围待确认；不可断成「正文出现该词」）", "todo",
                    "隐藏语义不可正向断")
        return (f'expect(page.locator("body")).to_contain_text("{_lit(tok)}")',
                "text", f"预期出现 {tok} → 正文包含")
    # 「列表/表格字段为 A、B、C」：列头就是页面上的可见文本，断第一个字段存在即可
    # （CSV 文件内容不在此列——那是本地文件，页面断不了）。
    if not re.match(r"^(?:csv|CSV|文件)", src):
        m = re.match(r"^(?:列表|表格|table|上方)?\s*字段为\s*([^，。；、]+)", src)
        if m:
            from core.ui import page_evidence as _ev
            head = _clean(m.group(1).split("、")[0])
            if head and head not in _NOISE and _ev.has(head):
                return (f'expect(page.locator("body")).to_contain_text("{_lit(head)}")',
                        "text", f"列表列头「{head}」应可见（取自预期字段清单）")
    # ①.7 「X 录入成功」类：页面不会显示这句话，但它一定意味着**录入动作生效了**
    #      → 借配对步骤的控件名与输入值，断控件回显。必须排在状态文案分支**之前**：
    #      排后面会被「文案无页面证据」抢先判 TODO（真机 18 句实证）。
    from core.ui import step_subject as _subj
    if _subj.is_fill_status(src):
        _f, _v = _subj.subject_from_step(step)
        if _f and _v:
            return (f'_expect_value(page, "{_lit(_f)}", "{_lit(_v)}")', "value",
                    f"「{src}」表示录入动作生效 → 借步骤主语断控件「{_f}」回显 {_v}"
                    "（页面无此文案，故不断文案）")
    if _STATUS_RE.match(src) and src not in _NOISE:
        from core.ui import page_evidence as _ev
        why = _ev.suspicious(src, module)
        if not why:
            return (f'expect(page.locator("body")).to_contain_text("{_lit(src)}")', "text",
                    f"状态反馈文案「{src}」应出现在页面上")
        # 文档话术、页面不展示 → 宁可留 TODO，也不制造假失败（实测 15 条）
        return (f"# TODO: 需人工补断言（状态文案「{src}」页面无可断证据）",
                "todo", "文案无页面证据")
    # 复合预期：「A，B」两个分句各自可判定，整句却抽不出字面量。放在结构句之前，
    # 让每条分句走完整条链（结构句只认一种句式，会把另一分句的断言吞掉）；
    # 有分句判不了就整句回退，绝不产出半句断言（见模块说明）。
    # 原句带【待确认】的**不拆**：那句里还有没定下来的真值，拆开断言等于替产品
    # 拍板（tests/test_pending_downgrade 有真机用例守着）。
    if not marked:
        from core.ui import assertion_rules_compound as _cp
        got = _cp.compound(src, module, step, _deterministic)
        if got:
            return got
    # 结构化句式：真值在页面结构里（弹窗可见/页签选中/控件 value/按钮存在）。
    # 刻意放在最后：所有「猜字面量」的规则跑完，还没转出的才是这批结构句。
    from core.ui import assertion_struct as _st
    code, kind, note = _st.structured(src, module=module, step=step)
    if kind != "todo":
        return code, kind, note
    if code:                                # 结构层认领但明确不给断言（动作复述）
        return code, kind, note
    if _DETAIL_RE.search(src):
        return "# TODO: 需人工补断言（进入详情页：断言 URL 或详情区标题）", "todo", "详情页无字面量可断言"
    if re.search(r"选中|取消选中|选中态", src):
        return "# TODO: 需人工补断言（tab/选项选中态：断言 aria-selected 或选中样式）", "todo", "选中态"
    if re.search(r"只发起\s*\d+\s*次|不重复请求|重复触发", src):
        return "# TODO: 需人工补断言（请求次数：page.on('request') 计数后断言）", "todo", "请求次数"
    if re.search(r"默认|近\s*24\s*H|时间", src):
        return "# TODO: 需人工补断言（时间/默认值：断言输入框 value 或格式化后文案）", "todo", "默认值/时间"
    return "# TODO: 需人工补断言（预期无可确定性抽取的字面量）", "todo", "无字面量"
