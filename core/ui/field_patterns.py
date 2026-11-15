"""字段动作翻译：设置/清空、为空、输入、填充。

从 step_patterns.py 拆出（单文件 ≤300 行约定）。step_patterns 负责「这句话是
什么动作」并处理上传/断言/下载/点击/导航；本模块只处理**落在某个字段上**的
动作，命中后把「语句 + 剩余片段」交回上层继续链式翻译。

下拉选择四个规则拆在 `field_patterns_select`（本文件在 translate_field 里
按原优先级调用，顺序即语义）。

值不在这里解析：一律走 value_extract.clean_value，保证 fill/select 拿到的是
最短的干净 token（「陕YH0009，并」只留「陕YH0009」，见该模块注释）。

定位器同样不在这里硬拼：一律产出 `_fill()` / `_field()` / `_select_value()`，
由脚本里的定位辅助（core/ui/locator_blocks.py）按 placeholder → aria-label →
id/name → label 的顺序解析。后台系统的 label 不与控件关联，直写
get_by_label 在真实页面就是每条白等 30 秒（2026-10-27 实测 103 条里 78 条）。
"""

from __future__ import annotations

import re

from core.ui import selectors as _sel
from core.ui.data_files import _quote as _q
from core.ui.field_time import translate_time_range as _time_range
from core.ui.field_patterns_select import (  # noqa: F401  选择分支组（门面转发）
    field_before_select as _field_before_select,
    select as _select,
    select_by as _select_by,
    select_tail as _select_tail,
)
from core.ui.value_extract import clean_value, is_empty_step, is_noisy, strip_note

__all__ = ["translate_field"]

_L = "「『【'\"“‘［\\["
_R = "」』】'\"”’］\\]"
_TODO_FIELD = "  # TODO: 请确认该字段的定位器"
# 语句里定位到的字段名：用来在生成页统计「映射表命中率」（不改变生成的代码）。
_LOCATED_RE = re.compile(r'_(?:fill|field|select_value)\(page, "([^"]+)"')
# 字段名必须是中文（「在「实时位置」table输入X」里的 table 不是字段）。
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
# 车牌号：省简称 + 字母 + 5~6 位字母数字（陕YH0009 / 京A12345 / 沪AD12345）。
# 用例常写「输入陕YH0009」而不写字段名——这不是「不知道填哪」，值本身就是答案：
# 页面上只有「请输入车牌号」这一个能吃车牌号的输入框。真机 test_09/13 就是因为
# 这句落成 TODO，车牌号一直空着，点查询被「请输入车牌号」拦住，报了整条用例失败。
_PLATE_RE = re.compile(r"^[\u4e00-\u9fff][A-Za-z][A-Za-z0-9]{4,6}$")


def _set_value(s: str):
    """清空「X」/ 将「X」设置为、修改为 Y。"""
    m = re.search(rf"(?:清空|置空)\s*[{_L}]([^{_L}{_R}]{{1,20}})[{_R}]", s)
    if m and not is_noisy(m.group(1)):
        return (m.start(), f"    _ready(_field(page, {_q(m.group(1))})).fill('')",
                s[m.end():])
    m = re.search(rf"[{_L}]([^{_L}{_R}]{{1,20}})[{_R}]"
                  r"\s*(?:设置|修改|调整|设|改)(?:置)?(?:为|成|作)?\s*", s)
    if m and not is_noisy(m.group(1)):
        value = s[m.end():].strip().rstrip("；;,，")
        tail = ""
        tm = re.search(rf"[，,、]\s*[{_L}]?[^{_L}{_R}，。；、\s]{{1,20}}[{_R}]?"
                       r"\s*(?:设置|修改|调整|设|改)", value)
        if tm:  # 复合设置：…、「Y」改为… → 拆开分别处理
            tail = value[tm.start() + 1:].strip()
            value = value[:tm.start()].strip()
        label, val = clean_value(value, m.group(1).strip())
        if val:
            return (m.start(), f"    _fill(page, {_q(label or m.group(1))}, "
                               f"{_q(val)})", tail)
    return None


def _empty(s: str):
    """「X 输入框为空」→ fill('')。

    不单独处理的话，正则会把「输入框」里的「输入」当成动作词、把「框为空」
    当值填进去。断言类步骤（查看/验证…为空时的提示）不是动作，跳过。
    """
    ok, label = is_empty_step(s)
    if not ok or not label or is_noisy(label) or re.match(
            r"^(?:查看|验证|确认|检查|观察)", s):
        return None
    at = s.find(label)
    return at, f"    _ready(_field(page, {_q(label)})).fill('')", ""


def _fill_verb(s: str):
    """「车牌颜色填黄绿色」这类口语写法：动词只有「填」，翻成 _fill。

    用例里大量出现「输入X，车牌颜色填Y」：前半句走 _fill 后，剩余片段只剩
    「车牌颜色填黄绿色」——没有 输入/填写/填入 任何一个词，以前整句落 TODO，
    字段根本没被赋值。词形故意收窄（后面必须跟 填+值），避免误吃「填表/填补」。
    """
    # 「查看「车牌颜色」填充值」是**只读**步骤：以前被当成赋值，生成
    # `_fill(page, "车牌颜色", "值")`——把一个字段写成「值」，真机上直接改坏条件
    # （2026-10-27 真机 script.py:1429 实测）。查看/确认类动词一律不翻译成赋值。
    if re.match(r"^\s*(?:查看|确认|检查|核对|观察|浏览)", s):
        return None
    # 「自动/手动」是副词不是字段名的一部分，且会让动词从「填充」退化成「填」
    # 再把值切掉一半（「车牌颜色自动填充黄绿色」曾翻成 label=车牌颜色自动 /
    # value=充黄绿色，2026-10-27 实测）。词形按长到短排，先吃满「填充」。
    # 「自动填充」是**页面的行为**（输车牌后前端按规则回填颜色），不是让人去赋值：
    # 手动赋值会把自定义下拉点开、弹出层挡住🔍，查询根本没发出（2026-10-29 真机
    # 子集 test_02 实测）。这种一律翻成「等取值生效」的断言，再往下点查询。
    auto = bool(re.search(r"自动(?:填充|填写|填入|填)", s))
    s = re.sub(r"(?:自动|手动|直接|需要|需|可)(?=(?:填充|填写|填入|填))", "", s)
    # 值必须到「后/并/再」就停：否则「车牌颜色填黄绿色后点击🔍」会把整句当值
    # （黄绿色后点击🔍），尾巴成空串 → 后面那次点击被静默吞掉（2026-10-27 实测）。
    m = re.search(rf"[{_L}]?([^{_L}{_R}，。；、\s]{{2,12}}?)[{_R}]?\s*"
                  rf"(?:填充|填写|填入|填)[入上为成]?\s*"
                  rf"[{_L}]?([^{_L}{_R}，。；、\s后并再]{{1,20}})[{_R}]?", s)
    if not m:
        return None
    label, val = clean_value(m.group(2).strip(), m.group(1).strip())
    if not (label and val) or is_noisy(label) or is_noisy(val):
        return None
    if val in ("值", "取值", "数值", "内容"):   # 「填充值」不是值，是「别赋值」
        return None
    if not _CJK_RE.search(label):
        return None
    if any(w in label for w in ("点击", "按钮", "菜单", "页签", "查看", "页面")):
        return None
    if auto:
        # 断言要读这个字段的取值，**映射条目必须记账**（take 才会进生成脚本的
        # SELECTORS）。不记的后果（run 20261029-230459 test_01 步骤 01）：
        # 「车牌颜色」下拉容器的 placeholder 是面板标签「*车牌颜色与车牌号」，
        # 运行时只剩 `[placeholder*="车牌颜色"]` 猜测 → 报「找不到字段」；
        # 全量能过只是因为前面用例先把定位缓存热了，单条跑立刻现形。
        _sel.take(label, "field")
        return (m.start(),
                f'    _expect_value(page, {_q(label)}, {_q(val)})'
                "  # 页面自动填充：等取值生效再往下点（不手动赋值）",
                s[m.end():])
    conf = _sel.take(label, "field") is not None
    return (m.start(),
            f"    _fill(page, {_q(label)}, {_q(val)})"
            f"{'' if conf else _TODO_FIELD}",
            s[m.end():])


def _fill(s: str):
    """输入：字段名在「输入/填写/填入」之前，2~20 字（含「（待确认：…）」注解）。

    `(?!框|为|中)` 挡住「…输入框为空」——否则「输入」会命中「输入框」里的
    输入、把「框为空」当值。字段名必须是中文，除非它本来就被引号括起来。
    """
    m = re.search(
        r"在?\s*[「'\"\[]?([^」「'\"\[\]，。；、]{2,20}?)[」'\"\]]?\s*"
        r"(?:输入框|框|字段)?\s*(?:中)?\s*(?:输入|填写|填入)\s*(?!框|为|中)"
        r"[「'\"\[]?([^」『』'\"“”‘’]+)[」'\"\]]?", s)
    if not m:
        return None
    quoted = re.search(r"[「'\"\[]\s*$", s[:m.start(1)]) is not None
    # 值被引号括住 = 字面量：字段名已由引号段给出，值开头那截不是字段名，不能再让
    # clean_value 切一次（2026-11-15 实测：32 字边界值「测试企业名称三十一…」被
    # split_field 当成「字段名+值」切掉前 6 字，填进去的值与用例原文不符）。
    val_quoted = re.search(r"[「'\"\[]\s*$", s[:m.start(2)]) is not None
    if val_quoted:
        # 注解不是名字的一部分（「A（待确认：×）」→「A」）；值原样保留——引号里
        # 只有空格也是用例的真实取值（「在「X」输入框输入「 」」测的就是空白），
        # strip 掉就把整步丢成 TODO。
        label, val = strip_note(m.group(1).strip()), m.group(2)
    else:
        label, val = clean_value(m.group(2), m.group(1).strip())
    # 「在「模板选择」输入框输入「模板A」」：字段名带引号、后面紧跟「输入框」，
    # 是明确的字段名——「模板选择」里的「选择」是名词不是动作，不按噪音丢弃
    # （否则弹层面板里的这类字段全部落 TODO，2026-10-27 实测）。
    boxed = quoted and re.match(r"\s*[」'\"\]]?\s*(?:输入框|框|字段)",
                                s[m.end(1):]) is not None
    # 值被引号括住 = 字面量数据：真用例的边界值本身可能就叫「…边界值验证用例…」，
    # 里面出现「验证/确认」不代表步骤没写完，不能按噪音丢弃（2026-11-15 实测：
    # 31 字符边界值整步落 TODO）。裸写的值仍按噪音判——防「输入后点击确定」把
    # 后半句当值。
    if not (val and (val_quoted or not is_noisy(val))
            and (boxed or not is_noisy(label))):
        return None
    if not (quoted or _CJK_RE.search(label)):
        return None
    # 环境侦察见过这个字段（映射表里有 placeholder / id）→ 不必再喊人确认定位器。
    confident = (_sel.take(label, "field") is not None or quoted
                 or re.match(r"\s*[」'\"\]]?\s*(?:输入框|框|字段)",
                             s[m.end(1):]) is not None)
    at = s.find(val, m.start(2))
    return (m.start(),
            f"    _fill(page, {_q(label)}, {_q(val)})"
            f"{'' if confident else _TODO_FIELD}",
            s[at + len(val):] if at >= 0 else "")


def _fill_bare(s: str, allow_bare_input: bool):
    """没写「XX输入框」的输入句：「输入车牌号陕YH0009」，或干脆「输入陕YH0009」。

    两种要分开：
    - 值前面粘着字段名（中文）→ 能切出 label，就是一条有定位的 `_fill`，
      **任何步骤位置都该翻**（历史轨迹批里「输入车牌号陕YH0009，车牌颜色填
      黄绿色」是第 2 步，以前被 allow_bare_input 挡掉，车牌号一直是空的）；
    - 完全没写字段名 → 只能填页面上第一个输入框，是纯猜测，仍只允许第一步用。
    """
    m = re.search(r"输入\s*[「'\"\[]?([^」『』'\"“”‘’，,。；;、\s]{1,40})[」'\"\]]?", s)
    if not m:
        return None
    label, val = clean_value(m.group(1))
    # 与 _fill 同口径：引号括住的值是字面量，不按噪音丢。
    val_quoted = re.search(r"[「'\"\[]\s*$", s[:m.start(1)]) is not None
    if not val or (not val_quoted and is_noisy(val)):
        return None
    if not _CJK_RE.search(label or "") and _PLATE_RE.match(val):
        # 值本身是车牌号 → 字段就是「车牌号」，不必猜第一个输入框、也不必喊人。
        label = "车牌号"
    if _CJK_RE.search(label):
        # 映射表确认过这个字段（侦察见过 label/placeholder）就不必再喊人确认：
        # 与 _fill 的判定口径保持一致，否则同一条用例里「输入车牌号X」挂着 TODO、
        # 「在车牌号输入框输入X」不挂，看着自相矛盾。
        conf = _sel.take(label, "field") is not None
        stmt = (f"    _fill(page, {_q(label)}, {_q(val)})"
                f"{'' if conf else _TODO_FIELD}")
    elif not allow_bare_input:
        return None
    elif _sel.current() is not None:
        # 有映射表却不知道要填哪个字段：任何 input.first 都是猜测，但按验收约定
        # 仍要跑（_fill_any 等首个可见输入框、报错带上下文），只标 low-conf 让
        # 执行页可选跳过——不再整条「未实现」。
        reason = "步骤没写字段名，已按首个可见输入框填入（_fill_any 兜底）"
        _sel.record_miss("输入", "field", "low-conf", reason)
        stmt = (f"    _fill_any(page, {_q(val)})"
                f"  # low-conf: {reason}，请确认")
    else:
        # 完全没写字段名：只能填页面上第一个可见输入框，必须人工确认。
        # _fill_any 会等首个可见 input（5s）、跳过 readonly 的组合框，失败时报
        # 「页面有几个 input」——不再拿着隐藏的 u-select input 干等 30 秒。
        stmt = (f"    _fill_any(page, {_q(val)})"
                "  # TODO: 步骤没写字段名，已填第一个可见输入框，请确认")
    at = s.find(val, m.start())
    return m.start(), stmt, s[at + len(val):] if at >= 0 else ""


def _note_field(stmt: str) -> str:
    """记账，并返回诊断文本（查表未命中、但该字段存在于**别的 tab** 时）。

    只影响生成页的「命中率 / 未命中清单」与这句 TODO，不改生成的代码——语句一律
    仍走 `_fill` / `_select_value`，真实定位在运行时由脚本里的 `_field()` 依表解析。

    为什么要单独诊断：字段查不到常常不是页面没有，而是步骤少了一句「切换到历史
    轨迹」。这种「生成层的导航缺陷」必须在脚本里直接写出来，否则跑起来只会看到
    一堆「找不到字段」，看不出根因。
    """
    m = _LOCATED_RE.search(stmt or "")
    if not m or not m.group(1):
        return ""
    label = m.group(1)
    if _sel.take(label, "field") is not None:
        return ""
    return _sel.hint(label)


def _annotate(hit):
    """有表却未命中字段：文本输入照生成并标低置信，下拉选择落 TODO。

    文本输入有真实的语义兜底链（placeholder → aria-label → id/name → label 盒），
    生成期查不到表**不等于**运行时定位不到；落 TODO 会把整条用例标「未实现」空跑，
    表现为「步骤没执行」，比跑红更难查。下拉选择不猜（选中错项会被当成成功），
    仍落 TODO。命中则只消掉泛化 TODO。
    """
    cut, stmt, tail = hit
    m = _LOCATED_RE.search(stmt or "")
    if not m or not m.group(1):
        return hit
    label = m.group(1)
    if _sel.current() is not None and _sel.take(label, "field") is None:
        ctx = _sel.ctx_for(label)
        if ctx:
            # 字段只在另一个 tab 里：补一次「点该 tab」再执行动作。
            # 以前这里直接落 TODO → 用例被标「未实现」跳过，5 条停车时长阈值用例
            # 从来没跑起来过（2026-10-28 复盘）。生成期同时切上下文，
            # 后续字段按该 tab 查表，不会又退回默认上下文。
            _sel.note_click(ctx, "tab")
            _sel.classify("auto-ctx", f"自动补切换到「{ctx}」", label, "field")
            body = stmt.replace(_TODO_FIELD, "").rstrip()
            return (cut,
                    f'    _click_named(page, {_q(ctx)})'
                    f"  # 字段「{label}」只在【{ctx}】下，自动补切换\n{body}",
                    tail)
        hint = _sel.hint(label)
        if "_fill(" in stmt:
            # 文本输入有占位符/标签兜底链，照生成、标低置信，执行页可配跳过
            # （LOWCONF_SKIP=1）；落 TODO 会让整条用例空跑，看不出到底哪里错。
            reason = "字段未在侦察映射表中命中，已按 placeholder→label 语义兜底"
            _sel.classify("low-conf", hint or reason, label, "field")
            body = stmt.replace(_TODO_FIELD, "").rstrip()
            return cut, f"{body}  # low-conf: {hint or reason}", tail
        hint = hint or "字段未在侦察映射表中命中，请按真实页面补 role/selector"
        _sel.classify("todo", hint, label, "field")
        return cut, f"    # TODO 手工补充: 字段「{label}」{hint}", tail
    note = _note_field(stmt)
    if note:
        stmt = stmt.replace(_TODO_FIELD, "") + "  # TODO: " + note
    return cut, stmt, tail


def translate_field(s: str, allow_bare_input: bool = True):
    """命中返回 (前缀结束位置, 语句, 剩余片段)；没命中返回 None。"""
    # 时间范围（开始时间…、结束时间…）先试：它是「两个控件一段值」，不能走单字段
    # 赋值，否则整段被当成「查询时段」的值 → 整步落 TODO（2026-10-29 test_20）。
    hit = _time_range(s)
    if hit:
        return _annotate(hit)
    for fn in (_set_value, _empty, _select_by, _select, _select_tail, _fill,
               _fill_verb):
        hit = fn(s)
        if hit:
            return _annotate(hit)
    hit = _fill_bare(s, allow_bare_input)
    return _annotate(hit) if hit else hit
