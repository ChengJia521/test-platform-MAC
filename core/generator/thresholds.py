# -*- coding: utf-8 -*-
"""需求数字阈值抽取（生成与门禁共用）：只约束可编辑/输入边界，跳过输出格式与示例。"""
from __future__ import annotations
import re
__all__ = ["extract", "values_of", "label", "unit_key", "count_hit", "required_points", "UPPER_WORDS", "LOWER_WORDS"]
_UNITS = ("个半月", "个?月", "小时", "分钟", "天", "日", "秒", "行", "条", "个", "项", "次", "位", "年", "H", "h")
_UNIT_RE = re.compile(r"(" + "|".join(_UNITS) + r")")
_ITEM = re.compile(r"(\d{1,6})\s*(" + "|".join(_UNITS) + r")")
_RANGE = re.compile(r"(\d{1,6})\s*[~～\-—至到]\s*(\d{1,6})")
_LEN_AFTER = re.compile(r"\s*(?:字符|汉字|数字|字母|字|数)")
_LEN_AFTER_RANGE = re.compile(r"\s*位?\s*(?:字符|汉字|数字|字母|字|数)")
_UNIT_AFTER = re.compile(r"\s*(" + "|".join(_UNITS) + r")")
_DECLARED = re.compile(r"(?:单位|计量单位)\s*[:：]?\s*(" + "|".join(_UNITS) + r")")
_BRACKET = re.compile(r"[\[（(【]\s*(" + "|".join(_UNITS) + r")\s*[\]）)】]")
_RANGE_WORDS = ("范围", "区间", "介于", "取值", "限制", "阈值", "填写", "输入")
UPPER_WORDS = ("≤", "<=", "不超过", "不多于", "最多", "至多", "上限", "最长",
               "以内", "以下", "超过", "超出", "封顶")
LOWER_WORDS = ("≥", ">=", "不少于", "至少", "最少", "下限", "最短", "以上",
               "不低于", "多于", "起")
_PUNC = "。；;|｜\n，,"
_META_TAIL = ("控制", "限制", "规则", "说明", "要求", "校验", "备注", "注意", "提示", "逻辑", "规范", "约定", "区间", "范围", "阈值", "跨度")
_PLACE_TAIL = ("列表", "页面", "面板", "详情", "返回", "展示", "呈现", "反馈", "结果", "区域")
_NOISE = ("实现", "显示", "支持", "同时", "或者", "或", "和", "与", "的", "了", "可", "能", "被", "把", "将", "按", "由", "在", "对", "为", "以")
_STRIP = ("可查询", "可设置", "可输入", "支持", "默认", "单次", "每次", "一次", "当前", "最长", "最短", "最多", "最少", "至多", "至少")
_ROW_META_RE = re.compile(r"(?:校验|说明|规则|要求|限制|规范|分类|信息|步骤)$")
_ROW_ID_RE = re.compile(r"^(?:[A-Za-z\u4e00-\u9fff]{1,8}[-－_]?\d+(?:\.\d+)*|\d+(?:\.\d+)*)$")
_ROW_STOP_RE = re.compile(r"不合法|非法|无效|异常|超限|超出|不足|缺失|为空|重复|冲突|失败|错误|未通过|超过|早于|晚于|大于|小于|不可|不能")
_FIELD_DECL_RE = re.compile(
    r"(?<![\u4e00-\u9fffA-Za-z0-9_/])([A-Za-z\u4e00-\u9fff][A-Za-z0-9_/\u4e00-\u9fff]{1,19})\s*(?:[\[【(（][^\]】)）]{1,16}[\]】)）])?\s*[:：]")
_ALIAS = {"日": "天", "h": "小时", "H": "小时", "分": "分钟", "个月": "月", "个半月": "月"}
_VERBS = ("查询", "搜索", "筛选", "查看", "预览", "下载", "上传", "导入", "导出", "保存", "提交", "新增", "添加", "删除", "编辑", "修改", "刷新", "发布", "填写", "选择", "设置", "输入", "录入", "勾选")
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
def _window(body: str, start: int, end: int, left: int = 14, right: int = 8) -> tuple[str, str]:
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
    s = str(text or "").strip(" ：:、-—·")
    for p in _STRIP:
        if s.startswith(p) and len(s) > len(p) + 1:
            s = s[len(p):]
    s = re.sub(r"^[）)】\]」』“”\s]+|[（(【\[「『“”\s]+$", "", s)
    s = re.sub(r"[≤≥<>＜＞=~～]", "", re.sub(r"\s+", "", s))
    if re.search(r"[（(）)、，,+＋；;。|｜]", s):
        return ""
    for seq in (_BOUNDARY_STRIP, _META_TAIL + _PLACE_TAIL):
        old = None
        while old != s:
            old = s
            for w in seq:
                if s.endswith(w) and len(s) > len(w):
                    s = s[:-len(w)]
                    break
    if (any(w in s for w in _NOISE) or not 2 <= len(s) <= 14 or s in _META_WORDS
            or _ACTION_ONLY_RE.match(s) or any(w in s for w in _BOUNDARY_STRIP if len(w) >= 2)):
        return ""
    return s
def _is_action_name(name: str) -> bool:
    return any(str(name or "").endswith(v) for v in _VERBS)
def _scope_of(line: str, pre: str, fields: dict[str, str] | None = None, start: int | None = None) -> str:
    raw = str(line or "").strip()
    row_name = ""
    if raw.startswith("|"):
        cells = [c.strip() for c in raw.strip("|").split("|") if c.strip() and not re.fullmatch(r"[\s:\-—]+", c.strip())]
        if len(cells) >= 2:
            cell0 = re.sub(r"[【\[（(].*?[】\]）)]", "", cells[0]).strip("：:")
            cand = _clean_scope(cell0)
            if _ROW_ID_RE.match(cell0.strip()):
                trig = _ROW_STOP_RE.split(cells[1], 1)[0].strip(" ：:")
                cand = trig if _clean_scope(trig) and 2 <= len(trig) <= 14 else _clean_scope(trig)
            if cand and not _ROW_META_RE.search(cand) and not _ROW_META_RE.search(cell0) and not _is_action_name(cand):
                row_name = cand
    if start is not None:
        head = raw[:start]
        if "|" in head:
            head = head.rsplit("|", 1)[-1]
        for m in reversed(list(_FIELD_DECL_RE.finditer(head))):
            n = m.group(1); c = _clean_scope(n)
            if (not _is_action_name(n) and not _ROW_META_RE.search(n) and not n.endswith("字段")
                    and c and start - m.end() <= 80):
                return c
    blocks = _table_field_blocks(line)
    if len(blocks) > 1:
        for seg_start, seg_end, seg_name in blocks:
            if seg_start <= (start or 0) < seg_end:
                return seg_name
    if fields and start is not None:
        hits = [(m.end(), n) for n in fields for m in re.finditer(re.escape(n), raw[:start])]
        if hits:
            return max(hits)[1]
    if row_name and not _is_action_name(row_name):
        return row_name
    head = raw[:start] if start is not None else pre
    colons = list(re.finditer(r"[：:]", head))
    if colons and start is not None and start - colons[-1].end() <= 40:
        c = colons[-1]
        before = head[:c.start()]
        cut = max(before.rfind(x) for x in "。；;|｜")
        parts = [_clean_scope(before[cut + 1:]), _clean_scope(head[c.end():])]
        best = max((x for x in parts if x), key=len, default="")
        if best:
            return best
    if "：" in pre or ":" in pre:
        parts = [_clean_scope(x) for x in re.split(r"[：:]", pre) if x.strip()]
        best = max((x for x in parts if x), key=len, default="")
        if best:
            return best
    scope = _clean_scope(pre)
    if scope or start is None:
        return scope
    return _subject_of(raw[:start], fields or {})
_CELL_SKIP = "可选|必填|选填|文本|数字|输入框|日期|时间|日期时间|下拉|多选|单选|正整数|非空|是|否|只读|可编辑|无|有|文件|说明|备注|类型|必填项"
def _table_field_blocks(line: str) -> list[tuple[int, int, str]]:
    if not str(line or "").lstrip().startswith("|"):
        return []
    fields: list[tuple[int, int, str]] = []
    for m in re.finditer(r"\|([^|]+)", line):
        raw = re.sub(r"\[[^\]]*\]|【[^】]*】|（[^）]*）|\([^)]*\)", "", m.group(1)).strip("：: ")
        if (not raw or raw in _CELL_SKIP.split("|") or re.search(r"[：:0123456789~～≤≥<>，,;；。/\\\s]", raw)
                or re.search(r"(?:选择器|控件|按钮|拦截|提示|报错|异常|失败|成功|通过|拒绝|允许|展示|隐藏|可用)$", raw)
                or _UNIT_RE.fullmatch(raw) or _ROW_META_RE.search(raw)
                or _is_action_name(raw) or not _clean_scope(raw)):
            continue
        fields.append((m.start(1), m.end(1), _clean_scope(raw)))
    return [(s, fields[i + 1][0] if i + 1 < len(fields) else len(line), name)
            for i, (s, _end, name) in enumerate(fields)]
def _unit_segment(line: str, start: int) -> tuple[int, int]:
    decls = [(m.start(), m.end()) for m in _FIELD_DECL_RE.finditer(line)
             if m.group(1) not in ("单位", "计量单位") and not _is_action_name(m.group(1))
             and not _ROW_META_RE.search(m.group(1)) and not m.group(1).endswith("字段")
             and _clean_scope(m.group(1))]
    prev, nxt = [d for d in decls if d[0] <= start], [d for d in decls if d[0] > start]
    if prev:
        return prev[-1][0], nxt[0][0] if nxt else len(line)
    if str(line).lstrip().startswith("|"):
        for a, b, _ in _table_field_blocks(line):
            if a <= start < b:
                return a, b
        return 0, nxt[0][0] if nxt else len(line)
    left = max((line.rfind(p, 0, start) for p in "；;。\n"), default=-1)
    rights = (line.find(p, start) for p in "；;。\n")
    return left + 1, min((r for r in rights if r >= 0), default=len(line))
def _declared_unit(line: str, span_end: int, span_start: int | None = None) -> str:
    m = _UNIT_AFTER.match(line, span_end)     # 数字与单位之间允许空格
    if m:
        return unit_key(m.group(1))
    if span_start is None:
        prior = line[:span_end].rsplit("|", 1)[-1]
        found = list(_BRACKET.finditer(prior)) or list(_DECLARED.finditer(prior))
        return unit_key(found[-1].group(1)) if found else ""
    a, b = _unit_segment(line, span_start)
    segment = line[a:b]
    brackets = list(_BRACKET.finditer(segment[:max(0, span_end - a)]))
    if brackets:
        return unit_key(brackets[-1].group(1))
    declared = list(_DECLARED.finditer(segment))
    return unit_key(min(declared, key=lambda d: abs(d.start() + a - span_end)).group(1)) if declared else ""
def _add(out: list, seen: set, it: dict) -> None:
    key = (it["kind"], it["unit"], it.get("value"), it.get("lo"), it.get("hi"))
    if key in seen:
        return
    seen.add(key)
    out.append(it)
def _action_hit(text: str) -> bool:
    return bool(_IN_RE.search(text) or _ACTION_RE.search(_NEG_ACTION_RE.sub("", text)))
def _field_modes(text: str) -> dict[str, str]:
    from core.generator import boundary_spec as _bs, req_structure as _rs
    try:
        parsed = _rs.parse(str(text or ""))
    except Exception:
        return {}
    modes: dict[str, str] = {}
    for f in parsed.get("fields") or []:
        name = str(f.get("name") or "").strip()
        if not name: continue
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
    if not cells: return "", ""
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
            scope = _scope_of(line, pre, fields, m.start())
            unit = _declared_unit(line, m.end(), m.start())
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
            # 长度约束归 field_spec；这里当计数会多出超限口径假缺口。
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
