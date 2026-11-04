# -*- coding: utf-8 -*-
"""预期结果的文本整形：把「能机械改好」的写法问题在落盘前修掉（2026-11-04）。

从 `repair` 拆出来的原因：这一族规则全部围着「预期句怎么写才能一眼判定」转，
和编号、标题、模块归并是两件事，混在一起顶破单文件 300 行红线。

六条规矩共用同一套窄条件：**步骤与预期逐条对齐**时才动手，值只从对应那条步骤
里取、不跨条搬；判不准的一律原样留着——错的自动修比不修更坏。

    E1 复述改写   「X 输入成功」        → 「X 的取值为「V」」（V 来自步骤）
    E2 导航复述   「进入 X 页面」       → 「页面跳转至「X」」
    E3 装饰词     「列表页正常展示，无卡片选中」→「无卡片选中」
    E4 幂等判据   「可再次下载模板」    → 「点击【下载模板】后结果与首次一致，且无报错」
    E5 取值绑定   「甲与乙正常回填」     → 「甲显示为「v1」，乙显示为「v2」」
    E6 纯动作兜底 「按修改后的条件发起查询」→ 追加「，页面无报错提示」

E5 存在的原因：模型很爱写「甲与乙正常回填」——值明明就在它自己写的步骤里，
却不搬进预期。这种句子执行人没法判，开发把回填改坏了它照样绿。
"""

from __future__ import annotations

import re

# 行首编号的四种写法。`[.．](?!\d)` 是为了放过「2.0 版本」「3.5 节」这类
# 正文里的数字——它们出现在行首时长得像编号，但不是。
_NUM_ANY = re.compile(
    r"^\s*(?:[（(]\s*\d{1,3}\s*[)）]|\d{1,3}\s*(?:[、)）]|[.．](?!\d)))\s*")

# 句末标点（保留在句尾，用 lookbehind 切分，不吃掉标点）。
_SENT_END = re.compile(r"(?<=[。；;！!？?])")


def lines(text: str) -> list[str]:
    """按行拆并丢掉空白行（R2）。"""
    return [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]


def align_expected(steps: str, expected: str) -> str:
    """预期条数与步骤数不一致时，尝试「按句对齐」（R4）。

    只在「预期只有一段、按句末标点切出的句数恰好等于步骤数」时动手；
    其余原样返回——多一句少一句都是猜，宁可留给门禁报。
    """
    s_lines = lines(steps)
    e_lines = lines(expected)
    if not s_lines or not e_lines:
        return expected
    if len(e_lines) == len(s_lines):
        return expected                      # 已经对上，不动
    if len(e_lines) != 1 or len(s_lines) < 2:
        return expected                      # 多段对不上 / 单步，不动
    body = _NUM_ANY.sub("", e_lines[0]).strip()
    parts = [p.strip() for p in _SENT_END.split(body) if p.strip()]
    if len(parts) != len(s_lines):
        return expected                      # 切完不相等 = 切错了，不动
    return "\n".join(f"{i}、{p}" for i, p in enumerate(parts, 1))


# ── E1/E2 动作复述 ────────────────────────────────────────────────────
# 「输入成功」只说了做了什么；步骤里已写清控件与取值，直接改写成「取值为 X」
# 比让模型重写可靠（2026-11-04：这类句占预期 15%）。
# 动词统一带 (?!框)：「输入框」的输入是名词一半，不是动作——
# 「在「甲」输入框输入乙」要认第二个动词，否则值会抓成「框输入乙」。
_VALUE_VERBS = r"(?:输入|填写|录入|修改为|修改成|设置为|设为|选择|切换为|切换成|填入)(?!框)"
_STEP_VALUE = re.compile(
    r"[【「]([^】」]{2,24})[】」][^。；\n]{0,16}?" + _VALUE_VERBS +
    r"[^。；\n]{0,4}?(?:[「“\"]([^」”\"]{1,40})[」”\"]"
    # 裸值在「并/且」处截断：「输入云F07017D并选择蓝色」的值是前者，
    # 贪婪到句尾会把后半句动作也吞进值里（2026-11-04 实测）。
    r"|([^，。；「」并且]{1,20}?)(?=[，。；并且]|$))")
_ECHO_END = re.compile(
    r"^[^，。；]{1,20}(?:输入|填写|录入|修改|设置|选择|切换)(?:成功|完成)$")
_ECHO_VAL = re.compile(
    r"^[^，。；]{1,20}(?:修改为|设置为|输入为|选择为|切换为)[^，。；]{1,24}$")
# 「停车时长阈值输入4」：值和控件都在预期自己身上，没有引号也没有「成功」。
_ECHO_NUM = re.compile(
    r"^([^\d，。；]{2,20}?)(?:输入|填写|录入|修改为|修改成|设置为|选择为)\s*(\d{1,8})$")
# 「进入 X 页面」是提示步骤复述：页面到没到是可观测的，但「进入」这个词什么都没断。
# 名字里已经带「」/【】的不动（「打开「甲」页」本身就是可核的），带「并」的是多
# 动作长句，拆开必错——2026-11-04 实测把它拆成了「跳转至「甲页面并展示条数」」，
# 反倒造出一条查不到出处的文案，A 维度当场掉分。
_ECHO_NAV = re.compile(
    r"^(?:进入|打开|跳转至|跳转到)([^，。；、并]{2,20}?)(?:页面|页|界面)?$")


def rewrite_echo(steps: str, expected: str) -> str:
    """动作复述式预期 → 「控件取值为 X」；逐条对齐才动手，判不准原样留。"""
    s_lines, e_lines = lines(steps), lines(expected)
    if not s_lines or len(s_lines) != len(e_lines):
        return expected
    out = []
    for s, e in zip(s_lines, e_lines):
        num = _NUM_ANY.match(e)
        body = (e[num.end():] if num else e).strip().rstrip("。；")
        pre = num.group(0) if num else ""
        # 「A 与 B 填写成功」：多控件复述，值全部取得到才重写。
        if _ECHO_END.match(body):
            core = re.sub(r"(?:输入|填写|录入|修改|设置|选择|切换)(?:成功|完成)$",
                          "", body).strip()
            toks = [t.strip() for t in _TOK_SEP.split(core) if t.strip()]
            if len(toks) >= 2 and all(len(t) >= 2 for t in toks):
                vals = [_value_of(t, s) for t in toks]
                if all(vals):
                    out.append(pre + "，".join(f"{t}的取值为「{v}」"
                                              for t, v in zip(toks, vals)))
                    continue
        hit = _STEP_VALUE.search(s)
        if hit and (_ECHO_END.match(body) or _ECHO_VAL.match(body)):
            val = (hit.group(2) or hit.group(3) or "").strip()
            if not val or _PLACEHOLDER_VAL.match(val):
                out.append(e)          # 值是「非法字符」这类类别占位：绑上去等于把含糊抄一遍
                continue
            ctrl = hit.group(1).strip()
            # 【请…】这种是输入框的占位提示，不是控件名；剥掉写进预期才读得通。
            ctrl = re.sub(r"^请输入|^请选择|^请填写|^点击", "", ctrl).strip() or ctrl
            out.append(f"{pre}{ctrl}的取值为「{val}」")
            continue
        bare = _ECHO_NUM.match(body)
        if bare:
            out.append(f"{pre}{bare.group(1).strip().rstrip('的')}"
                       f"的取值为「{bare.group(2)}」")
            continue
        nav = _ECHO_NAV.match(body)
        if nav and not re.search(r"[「」【】]", nav.group(1)):
            out.append(f"{pre}页面跳转至「{nav.group(1).strip()}」")
        else:
            out.append(e)
    return "\n".join(out) if out != e_lines else expected


# ── E3 装饰词 ─────────────────────────────────────────────────────────
# 「正常展示」不提供信息；同句删完还有可核断言才删，删空了原样留着（真模糊
# 交给审计分档），后处理不能把断言删空来骗分。
_DECOR = re.compile(r"(?:(?:[，,]|并|且)\s*)?(?:页面|界面|结果列表页|功能区|区域|列表页)?"
                    r"(?:正常(?:展示|显示|渲染|运行|加载|回填|填写|输入|刷新|响应"
                    r"|返回|打开|弹出|关闭|提示|保存|提交|带出)"
                    r"|(?:回填|回显|展示|显示|填入|保存|提示)正确)")
# 「正常发起查询」删不得（会剩「查询并展示…」不成句），换成同义的可核说法。
_SOFT_ACT = re.compile(r"正常(?:发起|执行|进行)(查询|操作|提交|保存)")


def trim_decor(expected: str) -> str:
    """删掉纯装饰性的「正常…」短语，前提是删完还剩可核断言。

    编号要先剥出来再处理，否则 `_DECOR` 会把「1、」后面的顿号一起吃掉。
    """
    from core.generator.audit8_judge import _H_ENTITY

    out = []
    for ln in lines(expected):
        m = _NUM_ANY.match(ln)
        pre, body = (m.group(0), ln[m.end():]) if m else ("", ln)
        body = _SOFT_ACT.sub(r"\1请求已发出", body)
        if _DECOR.search(body):
            cand = _DECOR.sub("", body, count=1).strip(" ，,、并且")
            if _H_ENTITY.search(cand):
                body = cand
        out.append(pre + body)
    return "\n".join(out)


# ── E4 幂等判据 ───────────────────────────────────────────────────────
# 「可再次 X」只是把步骤又说了一遍；幂等的判据就是一个比较：第二次的结果
# 和第一次一不一样。
_IDEM_WEAK = re.compile(r"^(?:可|能|支持|允许)(?:再次|重复|二次|多次)|实现(?:二次|再次)")
_IDEM_TPL = "{act}后结果与首次一致，且无报错提示"
_IDEM_ACT = re.compile(r"(?:点击|输入|上传|选择|打开)\s*【[^】]{1,20}】")


def strengthen_idem(steps: str, expected: str) -> str:
    """「可再次 X」→ 幂等判据；逐条对齐且句中无数字/控件名才动手。"""
    s_lines, e_lines = lines(steps), lines(expected)
    if not s_lines or len(s_lines) != len(e_lines):
        return expected
    out = []
    for s, e in zip(s_lines, e_lines):
        m = _NUM_ANY.match(e)
        pre, body = (m.group(0), e[m.end():]) if m else ("", e)
        body = body.strip()
        if (_IDEM_WEAK.search(body) and len(body) <= 40
                and not re.search(r"\d|[「」【】]", body)):
            hit = _IDEM_ACT.search(s)
            act = hit.group(0) if hit else _NUM_ANY.sub("", s).strip().rstrip("。；")
            out.append(pre + _IDEM_TPL.format(act=act))
        else:
            out.append(e)
    return "\n".join(out) if out != e_lines else expected


# ── E5 取值绑定 ───────────────────────────────────────────────────────
# 「甲与乙正常回填」：值就在同一条步骤里却没搬进预期；搬过来即可核，
# 一个字的业务事实都不用加。
_PRED = re.compile(
    r"(?:正常|正确)?(?:按[^，。]{0,10}?(?:值|条件))?"
    r"(?:回填|回显|填充|展示|显示|带出|同步|更新|生效)$")
_TOK_SEP = re.compile(r"[与和及、]")
_VAL_VERB = re.compile(
    r"(?:输入|填写|录入|选择|修改为|修改成|设置为|设为|切换为|切换成)(?!框)"
    r"[^，。；「」]{0,6}?"
    # 裸值到标点为止并在「并/且」处截断（非贪婪）：否则会把「框输入」
    # 或后半句动作当成值（2026-11-04 实测两次踩坑）。
    r"(?:[「“\"]([^」”\"]{1,40})[」”\"]|([^，。；「」并且]{1,40}?)(?=[，。；并且]|$))")
_VAL_LEAD = re.compile(r"^\s*[「“\"]([^」”\"]{1,40})[」”\"]")


# 值是「类别占位」而不是具体取值：绑上去等于把含糊抄一遍，不动。
_PLACEHOLDER_VAL = re.compile(r"^(?:非法|合法|有效|无效|指定|自定义|测试)[^」]{0,6}$")


def _value_of(token: str, step: str) -> str:
    """步骤里 `token` 后面紧跟的取值（带引号优先，其次动词后的裸值）。

    还有一种常见写法把动词放在控件**前面**：「选择甲颜色蓝色」——
    控件名紧跟裸值，此时要认「动词+控件+值」这个整体（2026-11-04 实测）。
    """
    i = step.find(token)
    if i < 0:
        return ""
    seg = step[i + len(token):]
    lead = _VAL_LEAD.match(seg)
    if lead:
        return lead.group(1).strip()
    m = _VAL_VERB.search(seg)
    if m:
        v = (m.group(1) or m.group(2) or "").strip().strip("。；")
        if v and not _PLACEHOLDER_VAL.match(v):
            return v
    m = re.search(r"(?:输入|填写|录入|选择|填入|设置为?|修改为|切换为?)"
                  + re.escape(token)
                  + r"[「“\"]?([^，。；「」并且]{1,20}?)(?=[，。；并且]|$)", step)
    return (m.group(1).strip() if m and not _PLACEHOLDER_VAL.match(m.group(1))
            else "")


def bind_values(steps: str, expected: str) -> str:
    """「A 与 B 正常回填」→ 把步骤里的值绑上去；全部控件都取到值才重写。"""
    s_lines, e_lines = lines(steps), lines(expected)
    if not s_lines or len(s_lines) != len(e_lines):
        return expected
    from core.generator.audit8_judge import _H_ENTITY

    out = []
    for s, e in zip(s_lines, e_lines):
        m = _NUM_ANY.match(e)
        pre, body = (m.group(0), e[m.end():]) if m else ("", e)
        body = body.strip().rstrip("。；")
        if _H_ENTITY.search(body):
            out.append(e)                    # 已经有落点，不碰
            continue
        core = _PRED.sub("", body).strip()
        toks = [t.strip() for t in _TOK_SEP.split(core) if t.strip()]
        if len(toks) < 2 or any(len(t) < 2 for t in toks):
            out.append(e)
            continue
        vals = [_value_of(t, s) for t in toks]
        if not all(vals):
            out.append(e)
            continue
        out.append(pre + "，".join(f"{t}显示为「{v}」" for t, v in zip(toks, vals)))
    return "\n".join(out) if out != e_lines else expected


# ── E6 纯动作兜底 ─────────────────────────────────────────────────────
# 整句只有动作、没有结果时**不编结果**，只补任何动作都成立的最低判据：
# 「页面无报错提示」。有落点、可复现，堵住「改坏了照样绿」。
_ACTION_ONLY = re.compile(
    r"^(?:按[^，。]{0,24}?)?(?:发起|执行|进行|触发|完成)"
    r"|(?:通过|由)?点击(?:后有?响?应?)良?好?$|点击有响应")


def ensure_observable(expected: str) -> str:
    """整句没有可观测落点时，补「页面无报错提示」这条最低判据（幂等）。"""
    from core.generator.audit8_judge import _H_ENTITY

    out = []
    for ln in lines(expected):
        m = _NUM_ANY.match(ln)
        pre, body = (m.group(0), ln[m.end():]) if m else ("", ln)
        body = body.strip()
        if body and len(body) <= 28 and not _H_ENTITY.search(body) \
                and (_ACTION_ONLY.search(body) or body.endswith("响应")):
            body = body.rstrip("。；") + "，页面无报错提示"
        out.append(pre + body)
    return "\n".join(out)


def polish(steps: str, expected: str) -> str:
    """按 E1→E6 依次整形（幂等：同一段文本跑两遍结果一致）。"""
    exp = align_expected(steps, expected)
    exp = rewrite_echo(steps, exp)
    exp = trim_decor(exp)
    exp = strengthen_idem(steps, exp)
    return ensure_observable(bind_values(steps, exp))

__all__ = ["lines", "align_expected", "rewrite_echo", "trim_decor",
           "strengthen_idem", "bind_values", "polish", "_NUM_ANY"]
