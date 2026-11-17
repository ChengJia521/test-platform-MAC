"""预期文本 → 可断言字面量的抽取与判定（从 assertion_map 拆出）。

职责边界：只回答「这条预期里哪些 token 能当真值、字段取值句怎么解析」，
不产断言代码——规则链在 assertion_rules，编排（覆盖行/LLM 缓存/TODO 兜底）
在 assertion_map。

三条判据：① 断言的是可观测结果（页面文本/URL/元素状态）；
② 真值来自用例原文这个独立来源，绝不用代码重算出的同义反复；
③ 一条 expect 只断言一个逻辑。
"""

from __future__ import annotations

import re

# 这些词是「界面构件名」，不是可断言的值：拿它们去 to_contain_text 必然恒真。
_NOISE = {
    "页面", "列表", "表格", "按钮", "输入框", "下拉框", "字段", "区域", "详情页",
    "弹窗", "提示", "数据", "结果", "内容", "状态", "功能", "信息", "条件", "标签",
    "当前页", "该页面", "该字段", "该按钮", "默认值", "选中态", "正常",
    # 页面上的通用动作词：拿它们做 to_contain_text 恒为真，等于没断言
    "查询", "搜索", "确定", "取消", "提交", "保存", "新增", "删除", "导入", "导出",
    "刷新", "重置", "返回", "关闭", "展开", "收起", "全选", "清空",
}
# 否定期：断言「不出现」
_NEG_RE = re.compile(r"不出现|不展示|未出现|不再出现|不残留|未残留|不存在|没有出现")
# 登录页跳转。三种写法是同一件事（2026-11-06 补后两种）：实测一份交付里
# 「页面重定向至登录页」「被重定向到登录页」各占一条，只认「跳转」时这两条整句
# 落 TODO —— 而它们要断的正是最硬的落点（URL 含 login），属于纯判据漏认。
_LOGIN_RE = re.compile(r"跳转(?:至|到)登录页|跳回登录页|回到登录页"
                       r"|重定向(?:至|到)?登录页|重定向(?:至|到)「?登录")
# 反向：用某角色登录后能进系统（越权/权限用例的前置证明）。
# 真值只有一个可观测点——URL 已离开登录页；不断具体首页路径（项目没登记）。
_LOGIN_OK_RE = re.compile(r"登录成功[^。；]{0,10}(?:进入|跳转至|来到)[^。；]{0,6}首页"
                          r"|成功登录[^。；]{0,10}首页")
# 提示/报错类预期：真值是「出现了错误反馈」，不是那句文档措辞。
# 2026-11-01 全量真机：预期「值不合法」，页面提示「格式有误」——断文案必失败。
_TIP_RE = re.compile(r"提示|报错")
# 空态/禁用语境不算「错误提示」：无数据时的空态文案、按钮置灰，都是**状态**不是
# 错误反馈。2026-11-01 首次收紧时把「展示无数据提示」「置灰」也算进来，当场
# 把 3 条本来通过的用例断成「必须出现错误区域」——判据宁可窄，不许误伤。
_TIP_EXCLUDE = re.compile(r"无[^，。；]{0,6}数据|暂无|无记录|无结果|空态|为空|无内容"
                          r"|置灰|禁用|不可点")
# 「展示/显示/呈现」类：真值是 X 这层内容出现在页面，X 的**措辞**可以不同。
_VIEW_RE = re.compile(r"展示|显示|呈现|出现|可见")
# 打开/进入某个详情页：URL 断言不可靠（各模块路由不同），只做弱断言
_DETAIL_RE = re.compile(r"进入[^，。；]{0,10}(?:详情页|结果详情页|轨迹详情页)")
# 整条预期就是一句「状态反馈文案」：条件录入成功 / 后台处理完成 / 会话过期生效。
# 这类没有引号也没有「显示」，但它是用户在页面上唯一能看到的东西——文案本身就是
# 真值源（用例文档写的），直接断正文包含它，比留 TODO 有意义得多。
# 限制：整句匹配、不含标点与引号、2-10 字，避免把「××概要区」这种构件名算进来。
_STATUS_RE = re.compile(r"^(?=[^，。；、！？「」『』]{2,10}$)[^「」『』]*"
                        r"(?:成功|失败|完成|生效)$")
_TOKEN_RE = re.compile(r"[「『【]([^」』】]{1,30})[」』】]")
# 「显示/展示/为/填充为/仍为 X」后面的值：取到标点/连接词为止
_VALUE_RE = re.compile(r"(?:显示|展示|出现|提示|填充为|默认填充为|仍为|为)\s*"
                       r"([A-Za-z0-9\u4e00-\u9fff．.\-/:：]{1,24})")
# 引号段后面紧跟这些词 → 它是「主语/字段名」，不是要断言的值
_SUBJECT_AFTER = re.compile(r"^[」』】]\s*(?:显示|展示|为|仍为|默认|会|由|下)")
# 「「A号」显示V1」→ 断字段的 value，不能拿 body 文本断：
# input 的值根本不进页面文本，`to_contain_text` 100% 失败。
#
# 值允许被引号包起来（2026-11-06 补）：用例规范推荐把取值写成「5」「查询失败」
# ——这正是引号的用途（标明逐字）。旧正则的值部不认引号，于是
# `「停车次数」显示「0」` 一个都匹配不上，全线退化成「无字面量」TODO（实测 60 句）。
# 判据不认规范的写法，等于把写得越规范越判不了。
# 「控件/栏/框」这类通用词放在「输入框/字段」之外单独一组：它们本身太泛，
# 「分页控件显示「20条/页」」会被误当成「字段 20条/页 的取值」（真机
# 2026-11-13 冷链 test_10）→ 分页语境单独排除。
_FIELD_VALUE_RE = re.compile(
    r"[「『]([^」』]{2,20})[」』]\s*(?:输入框|字段|下拉框|选择器|下拉|文本框|栏|框)?\s*"
    r"(?:显示|回填|填充|仍为|为)\s*[为]?\s*"
    r"[「『]?([A-Za-z0-9\u4e00-\u9fff．.\-/:：]{1,24})[」』]?")
# 分页语境：分页控件/每页条数不是「字段取值」，别落 _FIELD_VALUE_RE。
_PAGING_CTX = re.compile(r"分页|每页|条\s*/\s*页|页大小|每页显示")
# 值里出现这些词说明抓到的是半句话/描述，不是可断言的确定值
_NOT_VALUE = re.compile(r"[的推填写默认当前上述该本所有全部等前后是否并或和与]")
# 纯 ASCII 标识符（编号/流水/UUID 片段）：长度放宽到 24，见 _ok_value 说明。
_ASCII_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-:/.]{5,23}$")
# 带标点说明是整句描述，拿去 to_contain_text 必假失败；
# 带花括号说明是模板占位（"_20260602_1400" 才是真值）
_SENTENCE = re.compile(r"[，。；、！？,;!?（）()：:]")
_PLACEHOLDER = re.compile(r"[{}<>]")
# 引号段后面紧跟这些词 → 它是「页面构件」（页签/表格/按钮…），不是要断言的值。
# 例：「××轨迹」table为选中态 → 断 to_contain_text(tab名) 在查询页恒真。
_SUBJECT_NOUN = re.compile(r"^\s*(?:table|Table|tab|页签|标签|页|区块|区域|面板|列表|"
                           r"按钮|输入框|下拉框|详情|区|栏|图标|弹窗)")
# 身份标识值（大写形态）：真值落在**输入框的 value** 上，不在页面正文里。
_PLATE_UP = re.compile(r"^[\u4e00-\u9fff][A-Z][A-Z0-9]{4,6}$")
_INPUT_VAL = re.compile(
    r"(?:输入|填入|填写|设置为|设为|改为|设成)(?!框)\s*[「'\"\[]?"
    r"([^」'\"\[\]，。；、\s]{1,24})")

# 「为空/空/无」是**谓词**不是页面文案：`「X」内容显示为空` 里它是「控件取值为空」
# 的意思，页面上永远找不到「为空」这两个字。当字面量取走会产生两个后果：
# ① 抢在字段为空分支前面 → 判成「页面查无此词」（真机 2026-11-03 实证）；
# ② 侥幸判成文本断言 → `to_contain_text("为空")` 必假失败。
_EMPTY_TOK = {"为空", "空", "无", "没有", "-", "—"}


def _ok_value(tok: str, names_ok: bool = False) -> bool:
    """这个 token 能不能当真值用。

    判据：① 不是整句描述（无标点、无模板占位）；
    ② 不是界面构件名（_NOISE 里的泛词、映射表里的已知元素名）；
    ③ 长度 2-10 且不含「的/和/与/…」这类连接词（**纯 ASCII 标识符放宽到 24**）。
    满足就是可断言的确定值——错误文案、状态文案、编号值、时间戳都算。

    为什么给 ASCII 标识符开后门：≤10 是为了挡住「半句中文描述」，但订单号、
    交易号、流水号这类**纯字母数字的编号**动辄 13~24 位，按 10 字砍等于把
    最典型的断言目标全丢掉（换域实测：ALI2026110100001 直接被判「无字面量」）。
    形态判据与领域无关：含中文就按 10 字收，纯 ASCII 且 ≥6 位按标识符收。
    **单个数字放行**（见下），单个汉字/字母仍不收。
    """
    # 单个数字是真值（「停车次数」显示「0」、「阈值」显示「5」）：长度判据是
    # 为了挡「半句中文描述」，一位数不属于那种情况。旧写法 `len < 2` 把 60 句
    # `「X」显示「N」` 全判成「无字面量」TODO（2026-11-06 实测）。
    if not tok or (len(tok) < 2 and not tok.isdigit()) or tok in _NOISE or tok in _EMPTY_TOK:
        return False
    if len(tok) > 10 and not _ASCII_ID.match(tok):
        return False
    if _SENTENCE.search(tok) or _PLACEHOLDER.search(tok):
        return False
    if _NOT_VALUE.search(tok):
        return False
    try:
        if names_ok:                       # 否定断言：元素名正是「不许出现」的对象
            raise LookupError
        from core.ui import selectors as _sel
        tk = _sel.current()
        if tk is not None:
            for k, v in tk.table.items():
                if tok in (str(k), str(v.get("name") or ""),
                           str(v.get("label") or ""), str(v.get("placeholder") or "")):
                    return False
    except Exception:                      # noqa: BLE001  没有映射表上下文就算了
        pass
    # 含字母/数字（编号值、相对默认值、时间戳）或 2-10 字的具体文案
    # （蓝色、后台处理完成、结束时间早于开始时间）都是可断言的确定值。
    return True



def _lit(s) -> str:
    """把任意文案压成能安全放进 Python 双引号字面量的一段。

    用例预期会原样引用页面提示（`提示「"（根部门名）"下已存在…」`），裸插时
    内层 `"` 提前终止字符串，整份脚本 `ast.parse` 失败（2026-11-17 冷链实测
    4 条 / 1733 条断言）。压平成单引号而非反斜杠转义：`_sanitize` 的 `[^"]`
    类正则不会被转义符打断，且 PRD 里的 `"` 多是引用符，页面实际渲染为
    `“”`/`'`。代价：页面文案真含 ASCII 双引号时断言按单引号匹配。
    """
    return (str(s or "").replace("\\", "／").replace('"', "'")
            .replace("\n", " ").replace("\r", " "))

def _clean(tok: str) -> str:
    tok = str(tok or "").strip().strip("，。；、：: 　")
    tok = re.sub(r"(?:等|等字段|等字段信息|信息|选项)$", "", tok).strip()
    # 文件扩展名带点（".xlsx"）在页面上不存在——页面写的是「xlsx格式」。
    if re.fullmatch(r"\.[A-Za-z0-9]{1,5}", tok):
        tok = tok[1:]
    return tok


def align_value(val: str, step: str = "", field: str = "") -> str:
    """断言真值对齐「步骤里的实际输入值」。

    为什么必须对齐：用例的「预期结果」常把输入值多写/错写一个字，照抄预期就会
    得到一条永远失败的断言——被测页面对的还是**输入值**。真值来源只能是实际输入。
    """
    want = str(val or "").strip()
    if not step:
        return want
    try:
        from core.ui.value_extract import clean_value
    except Exception:                       # noqa: BLE001  纯函数，缺依赖就用原值
        return want
    for raw in _INPUT_VAL.findall(str(step)):
        try:
            _, cand = clean_value(raw, field)
        except Exception:                   # noqa: BLE001
            cand = raw
        cand = str(cand or "").strip()
        if not cand:
            continue
        if cand == want or cand in want or want in cand:
            return cand
    return want


def field_role(name) -> str:
    """映射表里这个字段记的真实 role（自定义下拉容器要特殊断言）。

    用 `Tracker.take()` 而不是 `lookup()`：take 会**记账**，条目才进得了生成脚本的
    `SELECTORS` 常量。踩过的坑：断言只要 role、不登记 → 脚本里没有该字段条目，
    运行时 `_field()` 只剩 placeholder/aria/title 猜测；而下拉容器的 placeholder
    常是**面板标签**（带相邻字段名），包含匹配命不中 → 报「找不到字段」。
    全量里能过是因为前面的用例先把定位缓存热了，单条跑就现形。
    """
    try:
        from core.ui import selectors as _sel
        tk = _sel.current()
        if tk is None:
            return ""
        entry = tk.take(name, "field") or {}
        return str(entry.get("role") or "")
    except Exception:                       # noqa: BLE001
        return ""


def tokens(text: str, limit: int = 2, names_ok: bool = False) -> list[str]:
    """从一条预期里抽「可当断言真值」的字面量。

    顺序：先「显示/为/仍为/填充为」后面的值（那才是预期的落点），
    再引号段——但引号后紧跟「显示/为」的是主语（字段名/页签名），必须跳过，
    否则断言变成 `to_contain_text("字段名")` 这种恒真的废话。
    """
    out: list[str] = []
    for m in _VALUE_RE.finditer(text):
        tok = _clean(m.group(1))
        if _ok_value(tok, names_ok) and tok not in out:
            out.append(tok)
    for m in _TOKEN_RE.finditer(text):
        if _SUBJECT_AFTER.match(text[m.end() - 1:]):
            continue
        # 「××」table / 「××」按钮 → 引号里的是构件名，断言它恒真
        if _SUBJECT_NOUN.match(text[m.end():]):
            continue
        tok = _clean(m.group(1))
        if _ok_value(tok, names_ok) and tok not in out:
            out.append(tok)
    return out[:limit]


def split_expect(expected) -> list[str]:
    """预期结果 → 条目列表（按「1、」「2、」切；没编号就按行切）。"""
    text = str(expected or "").strip()
    if not text:
        return []
    head = [p.strip() for p in re.split(r"(?:^|\n)\s*\d+\s*[、.．)）]\s*", text)
            if p.strip()]
    # 编号真的切开了才用编号结果。只有一条时 head 长度也是 1，必须比一下
    # 首项与原文——否则「1、xxx」这种单条编号会被下面的按行兜底还原成带
    # 编号的原文，`^` 锚定的句式（动作复述/状态文案）全部匹配不上。
    if head and head[0] != text:
        return head
    return [ln.strip() for ln in text.splitlines() if ln.strip()] or [text]
