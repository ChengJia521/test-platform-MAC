# -*- coding: utf-8 -*-
"""需求数字阈值抽取（生成与门禁共用）：只约束可编辑/输入边界，跳过输出格式与示例。"""

from __future__ import annotations

import re

__all__ = ["extract", "values_of", "label", "unit_key", "count_hit",
           "required_points", "UPPER_WORDS", "LOWER_WORDS"]

# 计量单位（长的写前面，正则交替按顺序匹配）。
_UNITS = ("个半月", "个?月", "小时", "分钟", "天", "日", "秒", "行", "条", "个", "项", "次", "位", "年", "H", "h")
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
_RANGE_WORDS = ("范围", "区间", "介于", "取值", "限制", "阈值", "填写", "输入")
UPPER_WORDS = ("≤", "<=", "不超过", "不多于", "最多", "至多", "上限", "最长",
               "以内", "以下", "超过", "超出", "封顶")
LOWER_WORDS = ("≥", ">=", "不少于", "至少", "最少", "下限", "最短", "以上",
               "不低于", "多于", "起")
# 小句边界：窗口不跨句，否则「上一句的最长」会被算到下一句的数字头上。
_PUNC = "。；;|｜\n，,"
# 元信息后缀：这类短语说的是「说明/规则」而不是字段，不能当作用域。
_META_TAIL = ("控制", "限制", "规则", "说明", "要求", "校验", "备注", "注意", "逻辑", "规范", "约定", "区间", "范围")
# 作用域清洗时要剥掉的前缀与边界词。
# 位置/呈现类后缀：以它们结尾的短语不是可录入项。
_PLACE_TAIL = ("列表", "页面", "面板", "详情", "返回", "展示", "呈现", "反馈", "结果", "区域")
# 片段里出现这些成分，说明它是一句话的残片而不是字段名（虚词/动词短语）。
# 只收通用虚词与交互动词，不含任何业务名词。
_NOISE = ("实现", "显示", "支持", "同时", "或者", "或", "和", "与", "的", "了", "可", "能", "被", "把", "将", "按", "由", "在", "对", "为", "以")
_STRIP = ("可查询", "可设置", "可输入", "支持", "默认", "单次", "每次", "一次", "当前", "最长", "最短", "最多", "最少", "至多", "至少")
_ALIAS = {"日": "天", "h": "小时", "H": "小时", "分": "分钟", "个月": "月", "个半月": "月"}
# 强动作动词（内联避免循环依赖）：动词在末尾的行名不能当字段作用域。
_VERBS = ("查询", "搜索", "筛选", "查看", "预览", "下载", "上传", "导入", "导出", "保存", "提交", "新增", "添加", "删除", "编辑", "修改", "刷新", "发布")

# ── 输入/输出语义（2026-12-16） ─────────────────────────────
# 数值阈值只约束用户可输入/设置的边界；只收通用 UI/语义词，不写业务词。
_OUT_RE = re.compile(r"自动(?:生成|产生|编号|创建|写入|计算|回填|带出|填充|赋值|刷新|判断|汇总|统计)|系统(?:自动)?(?:生成|产生|编号|创建|写入|计算|回填|带出|填充|赋值|刷新|判断|汇总|统计)|由系统|后台(?:生成|写入|计算|处理)|默认(?:生成|带出)|计算(?:得出|生成|结果)|(?<![不未])生成|只读|禁用|置灰|非可编辑|回显|(?:不可|不能|不允许|禁止|无法)(?:修改|编辑|更改|变更|输入|填写|改)|仅(?:展示|显示|查看|供展示|供查看)|只(?:展示|显示|查看)|仅供(?:展示|显示|查看)")
_IN_RE = re.compile(r"(?:(?<![不无非未])(?:可|允许|支持|能)(?:输入|编辑|填写|修改|录入|设置|选择|多选|单选|勾选)|手动(?:输入|填写|录入|设置|修改)|用户(?:输入|填写|录入|选择)|输入框|录入项|(?<![不无非未])可(?:改|维护)|编辑(?:时|可))")
_NEG_ACTION_RE = re.compile(r"(?:不可|不得|不能|禁止|无法|不允许|无需|不用)(?:输入|编辑|填写|修改|录入|设置|选择|上传|导入|查询|搜索|筛选|查看|删除|提交|保存|新增|添加|创建|勾选)")
_ACTION_RE = re.compile(r"查询|搜索|筛选|检索|查找|上传|导入|选择|输入|填写|录入|编辑|修改|新增|添加|新建|创建|提交|保存|设置|勾选|批量|删除|更新")
_FORMAT_RE = re.compile(r"格式|组成|规则|编码|拼接|截断|前缀|后缀|固定(?:总)?长度|常规|形如|形式(?:为|是)|年月日|随机(?:数字|数|码)|流水号|序列号|自增")
_BEHAVIOR_RE = re.compile(r"不截断|不得截断|截断|固定总长度|不得按|备用唯一编号|自动降级|超出\s*\d+\s*位")
_SAMPLE_RE = re.compile(r"示例|例如|举例|比如|样例|如[:：]")
_SLA_RE = re.compile(r"响应|耗时|延迟|超时|处理时间|加载时间|返回时间|完成时间")
_CELL_RO_RE = re.compile(r"^(?:系统|只读|禁用|置灰|自动生成|系统生成|不可改)$")
_ACTION_ONLY_RE = re.compile(r"^(?:输入|填写|录入|上传|查询|搜索|设置|选择|编辑|修改|提交|保存|新增|添加|新建|创建|导入|导出|勾选|删除|更新)$")
_SYS_RE = re.compile(r"^(?:系统|自动|自动生成|系统生成)$")
_CNT_RE = re.compile(r"^(?:个|项|条|行|次|字符|字)$")
_RO_CHK_RE = re.compile(r"只读|不可(?:修改|编辑|更改|改|变)|不能(?:修改|编辑|更改)|禁止(?:修改|编辑|更改)|系统(?:自动)?生成|自动生成")
_WORDS = lambda t: tuple(sorted(set(str(t).split("|")), key=len, reverse=True))
_BOUNDARY_STRIP = _WORDS("不得超过|不得低于|不得高于|不得少于|不得多于|不高于|不低于|不多于|不少于|" + "|".join(UPPER_WORDS + LOWER_WORDS))
_META_WORDS = set(_STRIP) | (set(_META_TAIL) - {"备注"}) | set("取值|结果|列表|数据|信息|内容|记录|阈值|示例|条件|字段|项目".split("|"))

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
    if re.search(r"[（(）)、，,+＋]", s):
        return ""
    for seq in (_BOUNDARY_STRIP, _META_TAIL + _PLACE_TAIL):
        old = None
        while old != s:
            old = s
            for w in seq:
                if s.endswith(w) and len(s) > len(w):
                    s = s[:-len(w)]
                    break
    if (any(w in s for w in _NOISE) or not 2 <= len(s) <= 14
            or s in _META_WORDS or _ACTION_ONLY_RE.match(s)
            or any(w in s for w in _BOUNDARY_STRIP if len(w) >= 2)):
        return ""
    return s

def _is_action_name(name: str) -> bool:
    """是不是动作名（动词在末尾）。动作名不能当字段，得另找作用域。"""
    s = str(name or "")
    return any(s.endswith(v) for v in _VERBS)

def _scope_of(line: str, pre: str, fields: dict[str, str] | None = None,
              start: int | None = None) -> str:
    """阈值属于哪个字段：表格首格 / 本行已识别字段 / 冒号后短语 / 数字前短语。"""
    raw = str(line or "").strip()
    row_name = ""
    if raw.startswith("|"):
        cells = [c.strip() for c in raw.strip("|").split("|")
                 if c.strip() and not re.fullmatch(r"[\s:\-—]+", c.strip())]
        if len(cells) >= 2:
            row_name = _clean_scope(re.sub(r"[【\[（(].*?[】\]）)]", "", cells[0]).strip("：:"))
            if row_name and (not fields or row_name in fields) and not _is_action_name(row_name):
                return row_name
    if fields and start is not None:
        hits = [(m.end(), n) for n in fields
                for m in re.finditer(re.escape(n), raw[:start])]
        if hits:
            return max(hits)[1]
    head = raw[:start] if start is not None else pre
    for src in (head, pre):
        if "：" in src or ":" in src:
            parts = [_clean_scope(x) for x in re.split(r"[：:]", src) if x.strip()]
            best = max((x for x in parts if x), key=len, default="")
            if best:
                return best
    if row_name and not _is_action_name(row_name):
        return row_name
    scope = _clean_scope(pre)
    if scope or start is None:
        return scope
    return _subject_of(raw[:start], fields or {})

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

def _action_hit(text: str) -> bool:
    return bool(_IN_RE.search(text) or _ACTION_RE.search(_NEG_ACTION_RE.sub("", text)))

def _field_modes(text: str) -> dict[str, str]:
    """只复用 req_structure/boundary_spec 的既有字段解析。"""
    from core.generator import boundary_spec as _bs
    from core.generator import req_structure as _rs
    try:
        parsed = _rs.parse(str(text or ""))
    except Exception:
        return {}
    modes: dict[str, str] = {}
    for f in parsed.get("fields") or []:
        name = str(f.get("name") or "").strip()
        if not name:
            continue
        meta = f'{f.get("control", "")} {f.get("required", "")} {f.get("default", "")}'
        ro = (bool(_SYS_RE.match(str(f.get("required") or "").strip()))
              or bool(_OUT_RE.search(meta)) or bool(_RO_CHK_RE.search(str(f.get("check") or "")))
              or _bs._kind(meta, str(f.get("value") or "")) == "readonly")
        modes[name] = "in" if not ro or modes.get(name) == "in" else "ro"
    return modes

def _row_info(line: str, fields: dict[str, str]) -> tuple[str, str]:
    if not str(line or "").strip().startswith("|"):
        return "", ""
    cells = [c.strip() for c in line.strip().strip("|").split("|")
             if c.strip() and not re.fullmatch(r"[\s:\-—]+", c.strip())]
    if not cells:
        return "", ""
    name = _clean_scope(re.sub(r"[【\[（(].*?[】\]）)]", "", cells[0]).strip("：:"))
    ro = any(_OUT_RE.search(c) or _BEHAVIOR_RE.search(c) or _CELL_RO_RE.match(c.strip())
             for c in cells)
    inn = any(_action_hit(c) for c in cells)
    mode = "mixed" if ro and inn else "ro" if ro else "in" if inn else fields.get(name, "")
    return mode, name

def _clause_spans(line: str):
    st = 0
    for m in list(re.finditer(r"[，,；;。|｜\n]", line)) + [None]:
        en = m.start() if m else len(line)
        if en > st:
            yield st, en, line[st:en]
        st = m.end() if m else len(line)

def _subject_of(clause: str, fields: dict[str, str]) -> str:
    names = [n for n, m in fields.items() if m == "ro" and n in clause]
    if names:
        return max(names, key=len)
    m = re.search(r"([A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff0-9/]{1,14}?)"
                  r"(?:由|：|:)?(?:系统|自动|只读)", clause)
    if m:
        return _clean_scope(m.group(1))
    m = re.search(r"(?:自动|系统)生成(?:的)?([A-Za-z\u4e00-\u9fff]"
                  r"[A-Za-z\u4e00-\u9fff0-9/]{1,14})", clause)
    return _clean_scope(m.group(1)) if m else ""

def _constraint_mode(line: str, start: int, end: int,
                     fields: dict[str, str], scope: str, row_mode: str) -> str:
    """数值所在小句：out=系统输出/只读/格式，in=可编辑输入，unknown=未定。"""
    state = out_subject = ""
    for cs, ce, clause in _clause_spans(line):
        cur = cs <= start < ce
        out_pos = [m.start() for m in _OUT_RE.finditer(clause)]
        out_pos += [m.start() for m in _BEHAVIOR_RE.finditer(clause)]
        if _CELL_RO_RE.match(clause.strip()):
            out_pos.append(0)
        in_pos = [m.start() for m in _IN_RE.finditer(clause)]
        if _SAMPLE_RE.search(clause) or _SLA_RE.search(clause):
            if cur:
                return "out"
            continue
        has_out, has_in = bool(out_pos), bool(in_pos)
        has_fmt, act = bool(_FORMAT_RE.search(clause)), _action_hit(clause)
        if cur:
            rel = start - cs
            if has_out and has_in:
                return "out" if min(abs(p - rel) for p in out_pos) <= min(
                    abs(p - rel) for p in in_pos) else "in"
            if has_out or has_in:
                return "out" if has_out else "in"
            if has_fmt and state == "out":
                return "out"
            if state == "in":
                return "in"
            if state == "out":
                if act or (out_subject and scope and scope != out_subject
                           and fields.get(scope) != "ro"):
                    return "in"
                return "out"
            if row_mode == "ro":
                return "in" if act else "out"
            if row_mode == "in":
                return "in"
            if row_mode == "mixed":
                return "in" if act else ("out" if has_out else "unknown")
            fmode = fields.get(scope) if scope else ""
            if fmode == "ro" and not act:
                return "out"
            if fmode == "in":
                return "in"
            if has_fmt and re.search(r"生成|自动|系统|格式|规则|编码", clause):
                return "out"
            return "unknown"
        if has_out and has_in:
            state = "out" if max(out_pos) > max(in_pos) else "in"
            if state == "out":
                out_subject = _subject_of(clause, fields) or out_subject
        elif has_out:
            state, out_subject = "out", _subject_of(clause, fields) or out_subject
        elif has_in or act:
            state = "in"
    return "unknown"

def _ambiguous_constraint(scope: str, unit: str, clause: str,
                          fields: dict[str, str]) -> bool:
    return ((unit == "位" or (bool(scope) and bool(_CNT_RE.match(unit))))
            and not _action_hit(clause) and fields.get(scope) != "in")

def extract(text: str) -> list[dict]:
    """需求原文 → 阈值列表（有序、去重）。"""
    out: list[dict] = []
    seen: set[tuple] = set()
    fields = _field_modes(text)
    for line in str(text or "").splitlines():
        if not re.search(r"\d", line):
            continue
        row_mode, _row_name = _row_info(line, fields)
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
            scope = _scope_of(line, pre, fields, m.start())
            clause = _clause(line, m.start(), m.end())
            if _constraint_mode(line, m.start(), m.end(), fields, scope,
                                row_mode) == "out":
                continue
            _add(out, seen, {"kind": "range", "lo": lo, "hi": hi, "unit": unit,
                             "raw": f"{lo}~{hi}{unit}", "scope": scope,
                             "line": line, "clause": clause,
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
            scope = _scope_of(line, pre, fields, m.start())
            clause = _clause(line, m.start(), m.end())
            mode = _constraint_mode(line, m.start(), m.end(), fields, scope,
                                    row_mode)
            if mode == "out" or (mode == "unknown" and
                                 _ambiguous_constraint(scope, unit, clause, fields)):
                continue
            _add(out, seen, {"kind": kind, "value": v, "unit": unit,
                             "raw": f"{v}{unit}", "scope": scope,
                             "line": line, "clause": clause,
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
    """(必须有的取值, 至少命中一个的越界取值)——生成与度量共用。"""
    if it["kind"] == "range":
        return [it["lo"], it["hi"]], [v for v in (it["lo"] - 1, it["hi"] + 1) if v >= 0]
    v = int(it["value"])
    if it["kind"] == "lower":
        return [v], [x for x in (v - 1,) if x >= 0]
    return [v], [v + 1]

def count_hit(it: dict, blob: str) -> set[int]:
    """用例正文命中这条阈值的取值（数字+单位同现，只看数字会误判）。"""
    unit = re.escape(str(it.get("unit") or ""))
    hit: set[int] = set()
    for v in values_of(it):
        pat = rf"(?<![\d.]){v}\s*{unit}" if unit else rf"(?<![\d.]){v}(?![\d.])"
        if re.search(pat, blob):
            hit.add(v)
    return hit
