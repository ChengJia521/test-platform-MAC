# -*- coding: utf-8 -*-
"""需求里写明的数值阈值 → 结构化边界（生成期与度量共用一份真源，2026-11-04）。

## 为什么要独立成模块

V3.2 的核心纪律之一是「需求写明的每个阈值，端点与越界都要有用例」。平台此前
只做到「测得到」：`field_spec` 能从表格里认出长度上下限，但叙述型阈值
（「单次≤ 7天」「支持的最长为 72 小时」「最长回溯 6 个月内」「至多 20 个同时
展示」）一个都没抽出来 —— 于是既不会生成用例，也没法在门禁里核对，基准台的
trio 覆盖率只能算到 3/9。

度量与生成必须是**同一个抽取器**，否则「覆盖率」和「生成器」各认一套写法，
分数涨了内容没涨。所以抽取放在 core（生产链路用），基准台反向引用它。

## 识别口径（只认结构与语言模式，不认业务词）

候选 = 数字 + 计量单位；且该数字的**同一小句内**必须出现边界词：
  · 上界：≤ / <= / 不超过 / 最多 / 至多 / 上限 / 最长 / 以内 / 以下 / 超过 / 超出
  · 下界：≥ / >= / 不少于 / 至少 / 最少 / 下限 / 最短 / 以上 / 不低于 / 多于
只写「默认/示例/常见」而无边界词的不算阈值 —— 那是默认值或举例，不是边界。
（这条判据挡掉了「默认填充近24H」这类句子；默认值该由正向用例体现，不该
被当成边界去造越界用例。）

## 作用域（阈值绑在哪个字段上）

· 表格行 → 首格（需求表格第一列就是字段，这是最可靠的结构证据）；
· 非表格行 → 数字前的短名词短语，去掉边界词与连接词后取尾部。
取不到就留空，由调用方降级为待澄清 —— 绝不替产品编一个字段名。
"""

from __future__ import annotations

import re

__all__ = ["extract", "values_of", "label", "unit_key", "count_hit",
           "required_points", "UPPER_WORDS", "LOWER_WORDS"]

# 计量单位（长的写前面，正则交替按顺序匹配）。
_UNITS = ("个半月", "个?月", "小时", "分钟", "天", "日", "秒", "行", "条",
          "个", "项", "次", "位", "年", "H", "h")
_UNIT_RE = re.compile(r"(" + "|".join(_UNITS) + r")")
_ITEM = re.compile(r"(\d{1,6})\s*(" + "|".join(_UNITS) + r")")
_RANGE = re.compile(r"(\d{1,6})\s*[~～\-—至到]\s*(\d{1,6})")
# 「个/位」后面紧跟这些词 = 长度单位（个字符/位数字），不是计数阈值。
_LEN_AFTER = re.compile(r"\s*(?:字符|汉字|数字|字母|字|数)")
_LEN_AFTER_RANGE = re.compile(r"\s*位?\s*(?:字符|汉字|数字|字母|字|数)")
_UNIT_AFTER = re.compile(r"\s*(" + "|".join(_UNITS) + r")")
_DECLARED = re.compile(r"(?:单位|计量单位)\s*[:：]?\s*(" + "|".join(_UNITS) + r")")
_BRACKET = re.compile(r"[\[（(【]\s*(" + "|".join(_UNITS) + r")\s*[\]）)】]")

# 区间写法的边界词（「范围：5~10000」「取值 5 至 10」）——不写这些词的数字
# 区间多半是耗时/等待/日期跨度，不是可测的取值边界。
_RANGE_WORDS = ("范围", "区间", "介于", "取值", "限制")
UPPER_WORDS = ("≤", "<=", "不超过", "不多于", "最多", "至多", "上限", "最长",
               "以内", "以下", "超过", "超出", "封顶")
LOWER_WORDS = ("≥", ">=", "不少于", "至少", "最少", "下限", "最短", "以上",
               "不低于", "多于", "起")
# 小句边界：窗口不跨句，否则「上一句的最长」会被算到下一句的数字头上。
_PUNC = "。；;|｜\n，,"
# 元信息后缀：这类短语说的是「说明/规则」而不是字段，不能当作用域。
_META_TAIL = ("控制", "限制", "规则", "说明", "要求", "校验", "备注", "注意",
              "逻辑", "规范", "约定", "区间", "范围")
# 作用域清洗时要剥掉的前缀与边界词。
# 位置/呈现类后缀：以它们结尾的短语不是可录入项。
_PLACE_TAIL = ("列表", "页面", "面板", "详情", "返回", "展示", "呈现", "反馈",
               "结果", "区域")
# 片段里出现这些成分，说明它是一句话的残片而不是字段名（虚词/动词短语）。
# 只收通用虚词与交互动词，不含任何业务名词。
_NOISE = ("实现", "显示", "支持", "同时", "或者", "或", "和", "与", "的", "了",
          "可", "能", "被", "把", "将", "按", "由", "在", "对", "为", "以")
_STRIP = ("可查询", "可设置", "可输入", "支持", "默认", "单次", "每次", "一次",
          "当前", "最长", "最短", "最多", "最少", "至多", "至少")
_ALIAS = {"日": "天", "h": "小时", "H": "小时", "分": "分钟", "个月": "月",
          "个半月": "月"}
# 通用交互动词（与 act_kind 同一套口径，此处内联避免循环依赖）。
# 中文构词里「动词在末尾」= 动作名（「X下载」「X返回」），「动词在开头」=
# 字段名（「查询时段」「上传时间」）。这条规律用来判断表格首格能不能当字段。
# 只收**强动作**：表格首格写「查询结果返回」「列表刷新」时末尾也带动词，但那是
# 功能点名、正是阈值该挂的作用域。弱动作（返回/取消/重置）已在 action_plan 里
# 明确不作主操作，这里同样不算——否则「查询结果返回」会被当成动作名丢掉。
_VERBS = ("查询", "搜索", "筛选", "查看", "预览", "下载", "上传", "导入", "导出",
          "保存", "提交", "新增", "添加", "删除", "编辑", "修改", "刷新",
          "发布")


def unit_key(unit: str) -> str:
    """同义单位归一（H/h→小时、日→天、个月→月），只用于比较，不改原文写法。"""
    return _ALIAS.get(str(unit or ""), str(unit or ""))


def _window(body: str, start: int, end: int,
            left: int = 14, right: int = 8) -> tuple[str, str]:
    """数字前后的小句窗口（不跨标点）——边界词常在前面十几个字处。"""
    seg = body[max(0, start - left):start]
    for p in _PUNC:
        k = seg.rfind(p)
        if k >= 0:
            seg = seg[k + 1:]
    tail = body[end:min(len(body), end + right)]
    for p in _PUNC:
        k = tail.find(p)
        if k >= 0:
            tail = tail[:k]
    return seg.strip(), tail.strip()


def _kind(pre: str, post: str) -> str:
    """上界 / 下界；判定不出返回空（调用方据此跳过）。"""
    both = pre + post
    up = any(w in both for w in UPPER_WORDS)
    low = any(w in both for w in LOWER_WORDS)
    if up and not low:
        return "upper"
    if low and not up:
        return "lower"
    # 上下界词同时出现（「≥5 且 ≤20」这种同句写法）：按数字所在侧的用语判。
    if up and low:
        return "upper" if any(w in pre for w in UPPER_WORDS) else "lower"
    return ""


def _clean_scope(text: str) -> str:
    """名词短语 → 能直接写进用例的字段名；判不出来就返回空。"""
    s = str(text or "").strip(" ：:、-—·")
    for p in _STRIP:
        if s.startswith(p) and len(s) > len(p) + 1:
            s = s[len(p):]
    s = re.sub(r"^[）)】\]」』“”\s]+|[（(【\[「『“”\s]+$", "", s)
    s = re.sub(r"[≤≥<>＜＞=~～]", "", re.sub(r"\s+", "", s))
    if any(w in s for w in _NOISE):
        return ""
    for suf in _META_TAIL:
        if s.endswith(suf) and len(s) > len(suf) + 1:
            s = s[:-len(suf)]
            break
    # 位置/呈现类后缀（「结果列表」「详情页面」）说的是「在哪儿看到」，不是
    # 「改哪儿」——剥掉；剥完还剩得下一个名词（「查询结果返回」→「查询结果」）
    # 就留着，那正是阈值该挂的功能点。
    for suf in _PLACE_TAIL:
        if s.endswith(suf):
            s = s[:-len(suf)]
            break
    # 剥完只剩两字（「阈值区间」→「阈值」）说明这个短语本身是元信息，不是字段名。
    if not (3 <= len(s) <= 14) or s in _STRIP:
        return ""
    return s


def _is_action_name(name: str) -> bool:
    """是不是动作名（动词在末尾）。动作名不能当字段，得另找作用域。"""
    s = str(name or "")
    return any(s.endswith(v) for v in _VERBS)


def _scope_of(line: str, pre: str) -> str:
    """阈值属于哪个字段：表格首格优先（除非它是动作名），其次数字前的名词短语。"""
    raw = str(line or "").strip()
    if raw.startswith("|"):
        cells = [c.strip() for c in raw.strip("|").split("|")]
        cells = [c for c in cells if c and not re.fullmatch(r"[\s:\-—]+", c)]
        if len(cells) >= 2:
            name = re.sub(r"[【\[（(].*?[】\]）)]", "", cells[0]).strip("：:")
            name = _clean_scope(name)
            if name and not _is_action_name(name):
                return name
    # 冒号两侧都试，取更长的那个：冒号前常是主体（「模板上传控制：单次 ≤ 100行」），
    # 冒号后常是具体项（「查询时段：默认 …」），谁长谁信息多。
    if "：" in pre or ":" in pre:
        parts = [x for x in re.split(r"[：:]", pre) if x.strip()]
        best = max((_clean_scope(x) for x in parts), key=len, default="")
        if best:
            return best
    return _clean_scope(pre)


def _declared_unit(line: str, span_end: int) -> str:
    """区间写法常常把单位写在别处：「范围：5~10000 | 单位：分钟」「阈值[分钟]」。"""
    m = _UNIT_AFTER.match(line, span_end)     # 数字与单位之间允许空格
    if m:
        return unit_key(m.group(1))
    m = _DECLARED.search(line) or _BRACKET.search(line)
    return unit_key(m.group(1)) if m else ""


def _add(out: list, seen: set, it: dict) -> None:
    key = (it["kind"], it["unit"], it.get("value"), it.get("lo"), it.get("hi"))
    if key in seen:
        return
    seen.add(key)
    out.append(it)


def extract(text: str) -> list[dict]:
    """需求原文 → 阈值列表（有序、去重）。

    每条含：kind(range/upper/lower)、value 或 lo/hi、unit、raw（原文写法）、
    scope（所属字段，可能为空）、source（出处片段，进澄清清单用）。
    """
    out: list[dict] = []
    seen: set[tuple] = set()
    for line in str(text or "").splitlines():
        if not re.search(r"\d", line):
            continue
        # 区间：5~10000、5至10000
        for m in _RANGE.finditer(line):
            lo, hi = int(m.group(1)), int(m.group(2))
            if lo >= hi or hi - lo > 100000:
                continue
            if line[max(0, m.start() - 1):m.start()] in "-:":
                continue                       # 日期/时间的一部分
            if _LEN_AFTER_RANGE.match(line, m.end()):
                continue                       # 「5-20 位数字」是长度区间
            pre, post = _window(line, m.start(), m.end())
            if not any(w in pre + post for w in _RANGE_WORDS + UPPER_WORDS
                       + LOWER_WORDS):
                continue
            unit = _declared_unit(line, m.end())
            _add(out, seen, {"kind": "range", "lo": lo, "hi": hi, "unit": unit,
                             "raw": f"{lo}~{hi}{unit}", "scope": _scope_of(line, pre),
                             "line": line,
                             "clause": _clause(line, m.start(), m.end()),
                             "source": _snip(line, m.start(), m.end())})
        # 单值：≤ 7天 / 最长 72 小时 / 至多 20 个
        for m in _ITEM.finditer(line):
            if line[max(0, m.start() - 1):m.start()] in "-:.":
                continue                       # 日期/时间的一部分
            # 「不超过 20 个字符」「6 位数字」是**长度**约束，归 field_spec
            # （它会出恰好/越界两条长度边界）。这里再当计数阈值抽一遍，
            # 就会多出「阈值超限口径未定义：20个」这种假缺口。
            if m.group(2) in ("个", "位") and _LEN_AFTER.match(line, m.end()):
                continue
            v, unit = int(m.group(1)), unit_key(m.group(2))
            pre, post = _window(line, m.start(), m.end())
            kind = _kind(pre, post)
            if not kind or v <= 0:
                continue
            _add(out, seen, {"kind": kind, "value": v, "unit": unit,
                             "raw": f"{v}{unit}", "scope": _scope_of(line, pre),
                             "line": line,
                             "clause": _clause(line, m.start(), m.end()),
                             "source": _snip(line, m.start(), m.end())})
    return out


def _clause(body: str, start: int, end: int) -> str:
    """数字所在的小句（到最近的句读为止）——「动作与阈值相邻」的证据边界。"""
    left = max(body.rfind(p, 0, start) for p in _PUNC) if body[:start] else -1
    rights = [body.find(p, end) for p in _PUNC]
    right = min([r for r in rights if r >= 0], default=len(body))
    return body[left + 1:right].strip()


def _snip(line: str, start: int, end: int, pad: int = 10) -> str:
    return re.sub(r"\s+", " ", line[max(0, start - pad):end + pad]).strip()


def values_of(it: dict) -> list[int]:
    """这条阈值必须出现的取值（trio）：区间=两端点+两侧越界，单向=端点+越界。"""
    if it["kind"] == "range":
        return [max(0, it["lo"] - 1), it["lo"], it["hi"], it["hi"] + 1]
    v = int(it["value"])
    if it["kind"] == "lower":
        return [v] + ([v - 1] if v - 1 >= 0 else [])
    return [v, v + 1]


def label(it: dict, value: int) -> str:
    """取值 + 单位，写成需求里那种能直接照做的形式。"""
    return f"{value}{it.get('unit') or ''}"


def required_points(it: dict) -> tuple[list[int], list[int]]:
    """(必须有的取值, 至少命中一个就算够的越界取值)——trio 的判定口径。

    生成（threshold_matrix）与度量（bench_metrics）共用这一份，否则「覆盖率」
    和「生成器」各认一套，「指标涨了」就只是换了算法。
    """
    if it["kind"] == "range":
        return [it["lo"], it["hi"]], [v for v in (it["lo"] - 1, it["hi"] + 1) if v >= 0]
    v = int(it["value"])
    if it["kind"] == "lower":
        return [v], [x for x in (v - 1,) if x >= 0]
    return [v], [v + 1]


def count_hit(it: dict, blob: str) -> set[int]:
    """用例正文里命中这条阈值的哪些取值（返回取值本身，方便与 trio 比对）。

    判据是「数字 + 单位同现」——只看数字会把「7」误判成命中（正文里到处都是
    7 天/7 行/第 7 项），这正是旧口径 trio 虚高的原因（2026-11-04）。
    """
    unit = re.escape(str(it.get("unit") or ""))
    hit: set[int] = set()
    for v in values_of(it):
        pat = rf"(?<![\d.]){v}\s*{unit}" if unit else rf"(?<![\d.]){v}(?![\d.])"
        if re.search(pat, blob):
            hit.add(v)
    return hit
