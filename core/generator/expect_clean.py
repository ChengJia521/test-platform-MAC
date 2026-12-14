# -*- coding: utf-8 -*-
"""预期列禁占位：把「（…以实测为准）」从预期里摘出去，模糊口径归待澄清（2026-11-06）。

## 为什么要有这一层（mac 侧交接 + 预期三原则 #2）

文案是**执行时才看得见**的东西。降级层（`fact_demote`）把查无出处的文案换成
「（文案以实测为准）」留在预期里，本意是诚实——但交付稿实测一批预期就挂着占位符：
评审看到的是一句「页面出现失败或降级提示（提示文案以实测为准）」，不知道执行完该
看什么；断言层拿到的是一段我们自己生产的字面量。

三原则早有定论：**预期只写可判定的事实，文案/口径缺口归备注/待澄清**。填得上的
（探针实测、配对步骤借值）上游已填；这一层管的是填不上还留在预期里的——

    摘掉占位符，留下可判定的谓语：「页面出现失败或降级提示（提示文案以实测为准）。」
    →「页面出现失败或降级提示。」+ 备注「提示文案需求未写，以实测为准」。

## 两种形态

- **规则口子**（`拒绝整批还是只取前 100 行，以实测为准`）：不是文案未知，是规则
  本身没定。不能换成任何落点句（那等于把「规则没定」洗成「能判了」），整段摘进
  待澄清备注，预期只留可判定事实。
- **文案占位**（`提示文案以实测为准`、`（文案待实测确认）`）：删掉占位后按句法判，
  **不看占位里的字**，只看这句话还剩没剩断言：

  1. 还剩断言（`页面出现失败或降级提示` `假设失败` `该字段会报错吗`
     `页面提示，结果区不展示`）→ 只删占位，文案未知归备注；
  2. 只剩「在哪、以什么方式」（`弹出提示` `页面显示` `输入框显示`
     `输入框为空时点击提交，输入框下方`）→ 补成「页面出现提示类反馈（X内），具体
     文案以实测为准」，把断言从「说什么」降到「在哪、出现没出现」；整行只剩占位
     的（`2、（文案以实测为准）`）直接摘空并重排编号。

- **可判定句里的同义字眼**（`页面显示「以实测为准」的提示（需按要求上传行驶证主页）`）：
  需求已写明「要看到什么」，只是不保证逐字。收口阶段（`common=False`）换成
  「出现提示类反馈（需按要求上传行驶证主页）；实际提示文字执行时补记」；需求写在
  正文里的（`提示需向车主发起授权申请`）只删占位，别把落点句插进断言中间。
- **规则性提示**（`提示请上传行驶证主页`、`提示已失效`）：产品一定会有反馈，降级层
  先摘占位再比，口径已定，按可判定处理，不再二次降级。
- **S2 反插的槽**：语义修正阶段（`case_quality_pipeline`）紧接着以 `common=False`
  再收口一次，步骤状语 + 落点词的句子补成落点句，不留「点击提交，页面提示」。

判据只认占位符/模糊口径形态与句法骨架，不碰业务词；导航类占位（`页面名待确认`）
由别处处理，本层不碰。
"""

from __future__ import annotations

import re

from core.generator import _expect_syntax as _xs
from core.generator._expect_soften import soften

__all__ = ["dangling_lines", "fill_object", "negation_only_lines", "object_summary",
           "strip", "summary"]

# 空宾语：动词后面直接断句、没有一个字说清「看到了什么」（「页面提示，列表新增 1 行」）。
# 上面的占位两遍都拦不住它——它没有「以实测为准」，只是句子本身缺宾语。执行人到
# 这一步不知道该看什么提示，判不了 PASS/FAIL，只能补一句「提示了哪类反馈」。
_BARE_VERB = re.compile(r"(页面|列表|界面|弹窗|表格|结果区|该行)(提示|显示)\s*[，,](?!\s*[「『\"“【])")
_OBJECT_FILL = "（提示了哪类反馈）"

# 否定式断言：整句只有「无错误提示/无异常」，没有正向观测量——只能在没有异常时
# 通过，考不出缺陷。可以作为附属句，不能当主断言。
_NEG = re.compile(r"(?:无|没有|未出现|不存在)\s*(?:任何)?\s*"
                  r"(?:(?:错误|报错|异常|失败|拦截)\s*)?(?:提示|异常|报错|错误)")
_POS = re.compile(r"「[^」]+」|\d|显示|展示|提示|跳转|变为|转为|置灰|不可|新增|出现|"
                  r"可见|一致|为空|保持|不新增|不展示")

# 占位/模糊口径两种形态：
#   形态 A：括号内含「以实测为准」（可能前缀带别的字，如「拦截反馈文案」）；
#   形态 B：裸「以实测为准（…）」前导（如「文件名称结构以实测为准（需求未给示例）」）。
# 导航类占位（含 页面/位置/菜单/入口/模块）排除——位置名摘掉会拆出残句，另治。
_PH = re.compile(
    r"[（(](?![^（）()]*?(?:页面|位置|菜单|入口|模块))"
    r"([^（）()]*?以实测为准[^（）()]*?)[）)]"
    r"|以实测为准\s*[（(]([^（）()]*)[）)]"
)
# 裸槽：「（文案待实测确认）」是 S2 反插的槽。只认「待实测确认」——「（页面名待确认）」
# 是位置名占位，删掉会拆出残句，归 `_PH` 的导航类排除，不在这里动。
_BARE = re.compile(r"[（(][^（）()]*?待实测确认[）)]")
# 「文案未知」的几种写法：占位里带这些字，说明缺的是文案而不是规则。
_COPY_HINT = re.compile(r"文案|提示|报错|文字|措辞|反馈|内容|情况|置灰|变红|变灰|高亮|不可点")
# 摘掉占位后，行内还残留的「二选一/或」类模糊谓语（如「被拒绝或被截断」），
# 它描述的是不确定的行为，与已摘走的口径是同一件事，一并清掉。
_HEDGE = re.compile(r"被拒绝或被截断|或被拒绝|或被截断|或截断|或拒绝")
_NUM = re.compile(r"^(\s*)(\d+)\s*[、.．)）]\s*(.*)$")
_VOID = re.compile(r"[\s，,。；;、：:（）()「」\-—]+")
_PUNCT = re.compile(r"[，,；;。]")
# 「说什么后果」的字眼：删掉占位这句照样可判（「假设失败」「会报错吗」）。
_CONSEQ = re.compile(r"失败|拦截|拒绝|报错|异常|错误|超时|警告|需|要|应|不能|不可|已存在|已绑定|吗|么")
# 分数取值后面模型常挂的同义尾巴（「32.1」（32.1的情况））：删掉，数值断言才好比。
_FOLD = re.compile(r"「([^」]*?)」\s*[（(][^（）()]*(?:情况|信息|名称|说明)[^（）()]*[）)]")




_EMPTY_LANDING = "提示文案需实测确认"
def _strip_num(text: str) -> str:
    m = _NUM.match(str(text or ""))
    return ((m.group(3) if m else text) or "").strip()


def _clause(lead: str) -> tuple[str, int]:
    """占位所在分句及其在 `lead` 里的起点（「点击停用按钮，页面提示」→「页面提示」）。"""
    raw = re.split(r"[，,；;。]", lead)[-1] if lead else ""
    stripped = _strip_num(raw.strip())
    start = len(lead) - len(raw) + (len(raw.strip()) - len(stripped))
    return re.sub(r"^[的了]", "", stripped), start


def _ambig(m: re.Match) -> str:
    """这一处占位的模糊口径原文（去掉「以实测为准」字样）。"""
    inner = (m.group(1) if m.re.groups >= 1 and m.group(1) is not None
             else (m.group(2) if m.re.groups >= 2 else "") or "")
    return inner.replace("以实测为准", "").strip(" ，,。；;、：:")


def _consequence(clause: str) -> bool:
    """分句里有没有「什么后果」（失败/拦截/不可…）——去掉界面词、语法词后还有这些字。"""
    said = _content(clause)
    return bool(said) and bool(_CONSEQ.search(said))


def _is_rule(m: re.Match) -> bool:
    """规则口子（不是文案未知）：摘掉归待澄清，不做落点改写。"""
    inner = _ambig(m)
    return bool(inner) and not _COPY_HINT.search(inner)


def _abs(quoted: list[str]) -> str:
    return "原文「%s」按页面实测校对（本次按「出现提示」类反馈核对）" % quoted[0]


def _note_for(ambig: str) -> str:
    """模糊口径 → 备注写法：文案未知 vs 业务口径未定，两档；空串 = 不写备注。

    槽里只剩占位本身（「文案待实测确认」）时没有可抄的信息，「提示文案需求未写」在
    备注里早就有闸门自己记过，再写一条只是噪音；「提示文案以实测为准」带了「提示文案」
    这个对象，说明原来那对引号里至少指的是提示文字，照写。
    """
    if re.fullmatch(r"操作成功|成功|提交成功|保存成功", ambig.strip()):
        return ""                        # 泛泛的成功文案不是需求点，执行时随手看得到
    if re.search(r"文案|提示|报错|文字|情况|反馈|措辞", ambig):
        return "提示文案需求未写，以实测为准"
    if ambig and "待实测确认" not in ambig:
        return f"口径待澄清：{ambig}（需求未写死）"
    return "需求未写死，以实测为准" if ambig else ""


_landing, _says_what, _fragile = _xs.landing, _xs.says_what, _xs.fragile


def _fill_span(line: str, start: int, end: int, lead: str) -> tuple[int, int, str]:
    """「以实测为准」占位：分句里的前文保留（步骤状语/界面名），占位换成落点句。

    句子面上已经指定「要看到哪类反馈」（「提示需向车主发起授权申请」「提示请上传行驶证
    主页」「提示已失效」）时不补落点：需求口径已定，别把落点句塞进「提示…（…）」中间。
    """
    if not _xs.has_pos(_xs._clause(lead)):
        return start, end, _landing(lead)
    # 分句里占位前已经指定了「要看到哪类反馈」（提示请上传/提示已失效…）：只删占位
    return start, end, ""


def _whole_span(line: str, start: int, end: int, lead: str) -> tuple[int, int, str]:
    """裸槽：分句里除了这个槽位什么都没剩，整句换成落点句。"""
    clause, cstart = _clause(lead)
    if not clause or line[cstart:start] != clause:
        return start, end, _landing(lead)
    return cstart, start, _landing(clause and lead[cstart:])


def _clean(line: str, common: bool = True) -> tuple[str, list[str], int]:
    """摘占位/模糊口径 + 收拾残标点；返回 (清洗后行, 要归备注的模糊口径, 补落点次数)。

    两遍：先「以实测为准」占位，再裸槽「（文案待实测确认）」。补落点要替换分句时，
    区间按**整行原文**算，再从后往前替换（前面的偏移不受影响）。common=False 只改
    一处行为：步骤状语 + 落点词的句子（「点击提交，页面提示（槽）」）也补落点句。
    """
    text = str(line or "")
    notes: list[str] = []
    spans: dict[int, tuple[int, int, str, bool]] = {}

    def _sub(mm: re.Match, is_bare: bool = False) -> str:
        if not is_bare and _is_rule(mm):
            amb = _ambig(mm)
            if amb:
                notes.append(amb)            # 规则口子：摘掉、归待澄清
            return ""
        lead = str(mm.string[:mm.start()])
        tail = str(mm.string[mm.end():]).strip("\x00 \n").lstrip("，,")
        if is_bare and _says_what(lead, tail, common):
            notes.append(_ambig(mm) or "文案")   # 句子里已有断言：只删槽位
            return ""
        if (is_bare and not _clause(lead)[0]) or _fragile(lead, tail, common):
            spans[mm.start()] = (mm.start(), mm.end(), lead, is_bare)   # 先留位，整行算完再替换
            return "\x00"
        notes.append(_ambig(mm) or "文案")   # 原文可判：只删占位，文案未知归备注
        return ""
    s = _PH.sub(_sub, text)
    s = _BARE.sub(lambda mm: _sub(mm, is_bare=True), s)
    for at in sorted(spans, reverse=True):
        start, end, lead, bare = spans[at]
        a, b, new = (_whole_span if bare else _fill_span)(text, start, end, lead)
        s = s[:a] + new + s[b:]
    s = re.sub(r"\x00[^\d\n\x00]*", "", s)   # 被整段替换的占位位符（含其后的标点）
    s = s.replace("\x00", "")
    s = _HEDGE.sub("", s)                    # 清掉残留的二选一谓语
    s = s.replace("（ ）", "").replace("( )", "")
    s = re.sub(r"([，,、；;：:])(?:\s*[，,、；;：:])+", r"\1", s)
    s = re.sub(r"[，,、；;：:]+\s*。", "。", s)
    s = re.sub(r"\s+([，,。；;：:）])", r"\1", s)
    s = re.sub(r"(具体文案以实测为准)[，,]?\s*(?:具体文案以实测为准)+", r"\1", s)
    s = re.sub(r"[，,]\s*[。，,]", "。", s)
    s = re.sub(r"。+", "。", s)
    return s.strip(), notes, len(spans)


def _quotes(lines: list[str]) -> list[str]:
    """残引号补全：「提示状态」显示…」是保值替换切坏的残句，整句无验收价值。

    只在「右边有孤立的」」且左边缺「「」时补，正常成对的引号不动。
    """
    out = []
    for ln in lines:
        if ln.count("」") > ln.count("「"):
            for _ in range(ln.count("」") - ln.count("「")):
                first = ln.find("「")
                j = ln.find("」")
                if j != -1 and (first == -1 or j < first):   # 句首孤立右引号：删掉
                    ln = ln[:j] + ln[j + 1:]
                    continue
                break
        out.append(ln)
    return out


def _fold(m: re.Match) -> str:
    """「X」（X的情况）→「X」：模型给取值加了同义尾巴，去掉后数值断言才好比。

    只认「（情况/信息/名称/说明）」这类无信息的尾巴；真加说明的（「（需…）」）不动。
    """
    return f"「{m.group(1)}」"


def strip(cases: list[dict], common: bool = True) -> tuple[list[dict], dict]:
    """把预期里的文案占位符/模糊口径处理掉；返回 (用例, 统计)。只动「预期结果」一列。

    common=False 是语义修正阶段（S2 反插槽之后）的收口：老口径下「点击提交，页面提示」
    只删槽就放行，交付稿里仍是一句判不了的「页面提示」。这里把步骤状语 + 落点词的句子
    补成落点句，句子里已有「说什么」（「页面提示X，列表…」）的照旧只删槽。
    """
    stats = {"stripped": 0, "lines": 0, "carriers": 0, "soft": 0, "details": []}
    for c in cases or []:
        if not isinstance(c, dict):
            continue
        expect = str(c.get("预期结果") or "")
        notes: list[str] = []
        if not common and "以实测为准" in expect:
            _sl, _sn = soften(expect.splitlines())   # 可判定句里的同义字眼先换成能判的说法
            if _sn:
                expect = "\n".join(_sl)
                c["预期结果"] = expect
                _q = re.findall(r"「([^」]{2,12})」", str(c.get("备注") or ""))
                if _q:
                    notes.append("泛化文案")   # 原样引用的做法文案，换成泛称了，备注要有出处

                stats["soft"] = int(stats.get("soft") or 0) + _sn
        kept: list[str] = []
        dropped = 0
        for ln in expect.splitlines():
            new, got, filled = _clean(ln, common)
            notes.extend(got)
            stats["carriers"] += filled
            new = _quotes([_FOLD.sub(_fold, new)])[0]
            new = re.sub(r"(提示|显示)([^，,。；;\n」「]{0,8})」", r"\1「\2」", new)   # 残引号补全
            body = _VOID.sub("", _strip_num(new))
            if body:
                kept.append(new)          # 摘完还有实质内容 → 留
            elif new.strip(" ，,；;"):
                dropped += 1              # 这一行只剩占位：摘空，重排编号
            else:
                kept.append(ln)           # 这一行本来就没有占位（只是同一条里别处有）
        # 重排编号（摘行后会跳号）
        out, n = [], 0
        for ln in kept:
            m = _NUM.match(ln)
            if m:
                n += 1
                out.append(f"{m.group(1)}{n}、{m.group(3).strip()}")
            else:
                out.append(ln)
        new_expect = "\n".join(out)
        if new_expect == expect:
            continue
        c["预期结果"] = new_expect
        note = str(c.get("备注") or "").strip()
        for amb in dict.fromkeys(notes):     # 去重保序
            add = (_abs(_q) if amb == "泛化文案" else _note_for(amb))
            if not add:                      # 槽里没有具体文案：这是模型/闸门自己的标记，
                continue                     # 备注只写「〇〇需求未写，以实测为准」这种有用的
            if add.split("（")[0] in note:   # 同档备注已有（不要求整句逐字相同）
                continue
            note = (note + "；" if note else "") + add
        c["备注"] = note
        stats["stripped"] += 1
        stats["lines"] += dropped
        stats["details"].append(str(c.get("用例标题") or "")[:30])
    return cases, stats


def summary(stats: dict) -> str:
    n = int((stats or {}).get("stripped") or 0)
    if not n:
        return "预期无文案占位符"
    carrier = int((stats or {}).get("carriers") or 0)
    return (f"{n} 条预期的「（…以实测为准）」占位已处理"
            + (f"（其中 {carrier} 处补成「在哪、出现没出现」的可判定句"
               if carrier else "")
            + f"（摘空 {int(stats.get('lines') or 0)} 行" +
            ("，规则类反馈改记实际提示文字）" if int(stats.get("soft") or 0) else "）"))


# ── 空宾语/否定式：从「只报」到「补一句能判的」（2026-12-09）────────────────
def dangling_lines(text: str) -> list[str]:
    """「页面提示，」「页面显示，」这类动词后没有宾语的句子（去编号，原文）。"""
    out = []
    for line in str(text or "").splitlines():
        if _BARE_VERB.search(line) and _OBJECT_FILL not in line:
            out.append(_strip_num(line))
    return out


def negation_only_lines(text: str) -> list[str]:
    """整句只写「无错误提示」、没有正向观测量的行（当不了主断言）。"""
    out = []
    for line in str(text or "").splitlines():
        s = _strip_num(line)                 # 先去掉「1、」编号：数字会被当成观测量
        body = _NEG.sub("", s)
        if _NEG.search(s) and not _POS.search(body):
            out.append(s)
    return out


def fill_object(cases: list[dict]) -> tuple[list[dict], dict]:
    """给「页面提示，列表…」补「提示了哪类反馈」；返回 (用例, 统计)。只动预期列。

    补的是执行人这一步的判断依据（有提示、在哪判），不是编造文案——文案仍归
    待澄清。幂等：补过的行动词后是「（」，不再命中。
    """
    stat = {"filled": 0, "lines": 0, "details": []}
    for c in cases or []:
        if not isinstance(c, dict):
            continue
        n = 0
        out = []
        for line in str(c.get("预期结果") or "").splitlines():
            new, k = _BARE_VERB.subn(
                lambda m: f"{m.group(1)}{m.group(2)}{_OBJECT_FILL}，", line)
            n += k
            out.append(new)
        if not n:
            continue
        c["预期结果"] = "\n".join(out)
        stat["filled"] += 1
        stat["lines"] += n
        stat["details"].append(str(c.get("用例标题") or "")[:30])
    return cases, stat


def object_summary(stat: dict) -> str:
    n = int((stat or {}).get("filled") or 0)
    if not n:
        return "提示/显示后无宾语的句子 0 条"
    return (f"{n} 条用例的「提示，/显示，」已补「提示了哪类反馈」"
            f"（{int(stat.get('lines') or 0)} 处）")
