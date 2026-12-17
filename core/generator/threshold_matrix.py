# -*- coding: utf-8 -*-
"""需求写明的数值阈值 → 边界用例（「每个阈值都要测端点与越界」，2026-11-04）。
V3.2 的三条纪律里，「每个阈值测三个点」是最能量化的一条。平台此前只做到
长度上下限（`field_spec` 的字符数约束），叙述型阈值（「单次≤ 7天」
「最长为 72 小时」「最长回溯 6 个月内」「至多 20 个同时展示」）抽不出来，
于是既没用例、也没法核对 —— 基准台 trio 只能算到 3/9。
本层与 `scripts/bench_metrics` 共用 `core.generator.thresholds` 这一个抽取器：
生成与度量必须是同一套判据，否则「覆盖率涨了」只是度量换了算法。
## 三条口径
1. **只补缺的**：先用与度量相同的判据（数字+单位同现）看现有用例覆盖了哪些
   取值，只补没覆盖的那个点。已经有人写了 7 天/72 小时，就不再补一遍。
2. **动作要有据**：时间类阈值用本段推导出的动作（读/写都成立）；计数类阈值
   （行/条/个/项/次）必须该段存在写路径，否则超限行为无从触发 —— 产待澄清，
   不编一个点不动的按钮。
3. **预期按需求判定**：越界就写「不能按该取值发起」，备注补「若实际是自动截断
   而非拒绝，本条应报缺陷」。以需求为准的断言，实现偏离时正是缺陷。
"""
from __future__ import annotations
import re
from core.generator import thresholds as _th
from core.generator.act_kind import accepted, is_read, no_effect
from core.generator.case_skeleton import case as _case, pending as _pending
from core.generator.action_plan import has_write_path
from core.generator.threshold_span import is_backward, is_span, over_kind
__all__ = ["build", "summary"]
# 计数类阈值（行数/条数/个数）：超限表现为「超出部分不被处理」，不是「拒绝」。
_CNT_UNITS = ("行", "条", "个", "项", "次")
_FILE_ACTS = ("导入", "上传")
_SEL_ACTS = ("勾选", "选择", "选中", "批量")
# 以这些词结尾的作用域说的是**位置/呈现**而不是输入项（「查询结果返回」
# 「定位呈现」），不能写成「把它设置为 N」。遇到就退回中性表述或转待澄清。
_UNFIT_TAIL = ("返回", "展示", "显示", "结果", "列表", "页面", "反馈", "详情", "统计", "控制", "说明", "提示", "面板", "区域")
_MULTI_MARKS = re.compile(r"多选|复选|可勾选|至少选择|最多选择|选择\s*\d+\s*(?:位|个|项)")
_TPL_RE = r"模板字段|模板校验|Excel 模板|导入模板|模板文件|模板对应列|模板列"
_QUERY_RE = r"查询|搜索|筛选|检索"
_FORM_RE = r"表单|提交|保存|新增|创建|报名|预约|申请|登记"
_FORM_ACT_RE = r"提交|保存|确认|发布|新增|创建|预约|报名|申请|登记"
_BAD_RE = r"填写|录入|输入|设置|展示|显示|配置"
_COUNT_RE = r"数据|批量|上传|导入|处理|选择|展示|显示|结果|同时"
_HANDLE_RE = r"仅解析|只解析|仅成功解析|只成功解析|仅处理|只处理|截断|跳过|仅前|只取前"
_REJECT_RE = r"拒绝上传|拒绝导入|整体拒绝|不允许上传|不允许导入|禁止上传|禁止导入|上传失败|导入失败"
_FORM_ANY_RE = _FORM_RE + r"|确认|发布"
def _fit(scope: str) -> str:
    """能当输入项用的作用域名；不能就返回空。"""
    s = str(scope or "").strip()
    return "" if (not s or s.endswith(_UNFIT_TAIL)) else s
def _local(it: dict) -> str:
    return f'{it.get("line") or ""} {it.get("clause") or ""}'
def _ctx(it: dict) -> tuple[str, str]:
    near = f'{it.get("scope") or ""} {it.get("clause") or ""}'
    return near, f'{near} {it.get("line") or ""}'
def _add_pending(out: list, stat: dict, title: str, msg: str, module: str, menu: str) -> None:
    out.append(_pending(title, msg, module, menu, f"阈值待确认：{title}")); stat["pending"] += 1
def _mode_of(it: dict, body: str, plan: dict) -> str:
    """约束载体/输入方式：template/multi/rows/span_query/span_submit/number。"""
    near, hay = _ctx(it); unit = str(it.get("unit") or "")
    if unit == "行" and re.search(r"上传|导入|文件|模板", hay): return "rows"
    if re.search(_TPL_RE, hay): return "template"
    if _MULTI_MARKS.search(hay): return "multi"
    if is_span(it):
        if re.search(_QUERY_RE, near): return "span_query"
        if re.search(_FORM_ANY_RE, near): return "span_submit"
        if re.search(_QUERY_RE, hay) and not re.search(_FORM_ANY_RE, hay): return "span_query"
        act = str((plan or {}).get("action") or "")
        return "span_query" if (act and is_read(act)) else "span_submit"
    return "count" if (unit in _CNT_UNITS and re.search(_COUNT_RE, hay)) else "number"
def _form_act(it: dict, body: str, plan: dict, strict: bool = False) -> str:
    loc = _local(it); form = bool(strict and re.search(r"字段名\s*\|\s*类型\s*\|\s*必填", str(body or "")) and re.search(r"多选|复选|至少选择", loc))
    w = next((w for hay in (loc, str(body or "")) for w in ("提交", "保存") if w in hay), ""); act = str((plan or {}).get("action") or "")
    return w or ("提交" if re.search(r"校验拦截|校验不通过|校验失败|提交时|保存时|必填", loc) or form else act if re.fullmatch(_FORM_ACT_RE, act) else "" if strict else "提交")
def _act_of(it: dict, body: str, plan: dict, mode: str) -> str:
    near, hay = _ctx(it); pa = str((plan or {}).get("action") or "")
    if mode == "template": return "导入" if "导入" in hay and "上传" not in hay else "上传"
    if mode in ("multi", "span_submit"): return _form_act(it, body, plan, strict=True)
    if mode == "span_query": return pa if pa and is_read(pa) else "查询"
    if mode == "rows":
        return next((w for w in ("上传", "导入") if w in hay), pa if pa in _FILE_ACTS else "上传")
    if mode == "count" and (not _fit(it.get("scope")) or not has_write_path(hay)): return ""
    local = near if re.search(_QUERY_RE, near) or re.search(_FORM_RE, near) else hay
    if re.search(_QUERY_RE, local): return pa if pa and is_read(pa) else "查询"
    if re.search(_FORM_RE, local): return _form_act(it, local, plan)
    if mode == "count" and (w := next((w for w in _FILE_ACTS + _SEL_ACTS if w in local), "")): return w
    if len(set(re.findall(rf"{_QUERY_RE}|{_FORM_ACT_RE}|上传|导入", str(body or "")))) > 1: return ""
    return pa if pa and not re.fullmatch(_BAD_RE, pa) else ""
def _rows_policy(it: dict, body: str) -> str:
    raw = str(it.get("raw") or ""); i = str(body or "").find(raw)
    pool = re.sub(r"不(?:会)?(?:整体拒绝|拒绝上传|拒绝导入|拒绝)", "", f'{_local(it)} {it.get("source") or ""} {str(body or "")[i:i + 100] if raw and i >= 0 else ""}')
    return "partial" if re.search(_HANDLE_RE, pool) else "reject" if re.search(_REJECT_RE, pool) else "all" if re.search(r"全部(?:被)?解析|均被解析|全部解析成功", pool) else "unknown"
_KEYS = ("用例标题", "前置条件", "测试步骤", "预期结果")
def _case_text(c: dict, keys=("用例标题", "测试步骤")) -> str:
    txt = re.sub(r"(?m)^\s*\d+、", "", "\n".join(str(c.get(k) or "") for k in keys))
    return re.sub(r"\d{4}-\d{2}-\d{2}(?:\s+\d{2}:\d{2})?|\d{2}:\d{2}", " ", txt)
def _field_segments(it: dict, txt: str, mode: str = "") -> list[str]:
    scope = str(it.get("scope") or "")
    if not scope: return []
    out, active = [], False
    for line in str(txt or "").splitlines():
        active = False
        for raw in re.split(r"[，,；;。]", line):
            seg = re.sub(r"第\s*\d+\s*行|第\s*\d+\s*步|步骤\s*\d+|\d{4}-\d{2}-\d{2}(?:\s+\d{2}:\d{2})?|\d{2}:\d{2}|(?:共|总计|合计|通过|未通过|失败)\s*\d+\s*(?:条|行|个|项)", " ", raw)
            active = (active and (bool(re.search(r"第\s*\d+\s*行", raw)) or bool(re.search(r"开始时间|结束时间|跨度|时间范围", raw)))) or scope in seg
            if active and seg.strip(): out.append(seg)
    return out
def _value_hit(it: dict, v: int, txt: str, mode: str = "") -> bool:
    unit = str(it.get("unit") or "")
    pre = r"(?<![\d.])(?<!超)(?<!超过)(?<!低于)(?<!小于)(?<!大于)(?<!高于)(?<!前)(?<!第)(?<!共)"
    units = r"天|小时|分钟|秒|周|月|年|位|个|项|条|行|次|元"
    verb = r"填入|填写|输入|录入|设置|设为|选择|勾选|清空|不选择|保持已选|上传|导入|开始时间|结束时间|跨度"
    for seg in _field_segments(it, txt, mode):
        if (mode == "multi" and not re.search(r"选择|勾选|清空|选中", seg)) or (is_span(it) and not re.search(r"开始|结束|起止|跨度", seg.replace(str(it.get("scope") or ""), ""))): continue
        if not re.search(verb, seg): continue
        if (unit and re.search(pre + rf"{v}\s*{re.escape(unit)}", seg)) or re.search(pre + rf"{v}(?![\d.])(?!\s*(?:{units}))", seg): return True
    return False
def _clean_exp(case: dict) -> str:
    return re.sub(r"不进入[^，,。；;\n]*未通过[^，,。；;\n]*|未出现[^。；;\n]*|未通过\s*0\s*(?:条|行|个|项)|未通过列表为空|无错误提示|未提示超过[^，,。；;\n]*", " ", _case_text(case, ("预期结果",)))
def _flags(t: str) -> tuple[bool, bool]:
    p = bool(re.search(r"校验通过|验证通过|提交成功|保存成功|上传成功|全部(?:被)?解析|通过\s*[1-9]\d*\s*条|被放行|可正常", t))
    f = bool(re.search(r"校验未通过|校验不通过|校验失败|失败原因|未通过\s*[1-9]\d*\s*条|被拦截|被拒绝|拒绝上传|禁止上传|不可提交|未成功|未创建|未写入|不被解析|字段校验结果为空|拒绝导入|上传失败|导入失败|[<>]\s*\d|非正|不合法", t))
    return p, f
def _direction(case: dict, v: int, rows: set[int]) -> str:
    exp = _clean_exp(case); rowdir = {}; clauses = []; pass_cnt = False
    flags = [(_flags(line), line) for line in exp.splitlines()]
    pass_any = any(p for (p, f), _ in flags); fail_any = any(f for (p, f), _ in flags)
    for (lp, lf), line in flags:
        for cl in re.split(r"[，,；;。]", line):
            if not cl.strip(): continue
            clauses.append(cl); p, f = _flags(cl)
            pass_cnt = pass_cnt or bool(re.search(r"(?<!未)通过\s*[1-9]\d*\s*条|校验通过\s*[1-9]", cl))
            for m in re.finditer(r"第\s*(\d+)\s*行", cl):
                d = "fail" if f and not p else "pass" if p and not f else "fail" if lf and not p else "pass" if lp and not f else ""
                if d: rowdir[int(m.group(1))] = d
    rows = {r for r in rows if r}
    if rows:
        ds = {rowdir[r] for r in rows if r in rowdir}
        if len(ds) == 1: return next(iter(ds))
        if len(ds) > 1: return "unknown"
        if rowdir and pass_cnt: return "pass"
    vds = {("pass" if p and not f else "fail") for cl in clauses if re.search(rf"(?<![\d.]){v}(?![\d.])", cl) for p, f in [_flags(cl)] if (p and not f) or (f and not p)}
    if len(vds) == 1: return next(iter(vds))
    return "pass" if pass_any and not fail_any else "fail" if fail_any and not pass_any else "unknown"
_ROW_EXCL = re.compile(r"(?:第|步骤|前|仅|只|超|超过|超出|最多|至多|不超过|上限|下限|展示|显示|统计|共|总计|合计|通过|未通过|失败|解析|处理|读取|截取|忽略|剩余)\s*$")
_NAME_RE = re.compile(r"「[^」]+」|『[^』]+』|(?:[A-Za-z][A-Za-z0-9]{0,3}|[\u4e00-\u9fa5]{1,8}?)(?:模板|文件)")
def _uploads(t: str) -> list[str]:
    t = re.sub(r"(?m)^\s*\d+\s*、", "", str(t or "")); skip = r"(?:上传|导入)(?:页|页面|行数|上限|下限|控制|说明|入口|按钮)|「[^」]*」|『[^』]*』"; return [s for s in re.split(r"[。；;\n]", t) if re.search(r"上传|导入", re.sub(skip, "", s)) and not re.search(r"(?:不|未|尚未|禁止|无法|没有)(?:执行|进行)?(?:上传|导入)", s)]
def _row_counts(c: dict) -> set[int]:
    txt = _case_text(c, ("前置条件", "测试步骤")); ups = _uploads(txt)
    if not ups: return set()
    def scan(s: str):
        def nm(m):
            n = re.sub(r"^(?:上传|导入|准备|下载|打开|使用|该|的)+", "", m.group(0).strip("「」『』")); return n if n not in ("模板", "文件") and not re.search(r"其中|之一|某个|任一|任意|^这个|^那个|\d+\s*行$", n) and not re.search(r"\d+\s*行$", s[:m.start()]) else ""
        return sorted([(m.start(), "n", int(m.group(1))) for m in re.finditer(r"(?<![\d.])(\d{1,6})\s*行", s) if not _ROW_EXCL.search(s[max(0, m.start() - 8):m.start()])] + [(m.start(), "f", n) for m in _NAME_RE.finditer(s) if (n := nm(m))])
    pmap: dict[str, set[int]] = {}; last = ""; pend = []
    for sent in re.split(r"[。；;\n]", txt):
        for _, kind, val in scan(sent):
            if kind == "f":
                last = val
                if pend: pmap.setdefault(last, set()).update(pend); pend.clear()
            elif last: pmap.setdefault(last, set()).add(val)
            else: pend.append(val)
    out = set()
    for seg in ups:
        toks = scan(seg); cs = {v for _, k, v in toks if k == "n"}; ns = {v for _, k, v in toks if k == "f"}
        out |= cs | {v for nm, vs in pmap.items() if any(nm in n or n in nm for n in ns) for v in vs}; out |= next(iter(pmap.values())) if not cs and not ns and len(pmap) == 1 else set()
    return out
def _tpl_toks(body: str):
    lines = "\n".join(l for l in str(body or "").splitlines() if re.search(_TPL_RE + r"|模板", l))
    return lines, {f for f in (re.sub(r"[\[【（(].*", "", x) for x in re.findall(r"[^\s、，,；;：:（）()|。]+", lines)) if re.fullmatch(r"[\u4e00-\u9fa5]{2,}", f)}
def _tpl_aliases(it: dict, c: dict, body: str) -> set[str]:
    scope = str(it.get("scope") or ""); lines, toks = _tpl_toks(body)
    base = next((f for f in toks if f.startswith(scope) and len(f) > len(scope) and "跨度" not in f), scope)
    names = {scope, base}; suf = base[len(scope):] if base.startswith(scope) and len(base) > len(scope) else ""
    if not suf:
        m = re.search(re.escape(scope) + r"([\u4e00-\u9fa5]{1,4})(?=[\d（(\s]|校验|范围|阈值|为|[:：])", str(c.get("用例标题") or ""))
        t = m.group(1) if m else ""; steps = str(c.get("测试步骤") or "")
        suf = next((t[:i] for i in range(len(t), 1, -1) if t[:i] in steps), t if len(t) >= 2 else "")
    if len(suf) >= 2:
        names.add(scope + suf)
        if sum(1 for n in toks if n.endswith(suf)) <= 1: names.add(suf)
    if is_span(it): names |= {"开始时间", "结束时间"} | set(re.findall(r"[\u4e00-\u9fa5]{1,6}(?:开始时间|结束时间)", lines + "\n" + str(c)))
    return names
def _tpl_values(it: dict, c: dict, body: str) -> dict[int, set[int]]:
    aliases = _tpl_aliases(it, c, body)
    if not aliases: return {}
    unit = str(it.get("unit") or ""); out = {}
    are = "|".join(re.escape(n) for n in sorted(aliases, key=len, reverse=True))
    _, toks = _tpl_toks(body)
    oth = "|".join(re.escape(n) for n in sorted(toks - aliases, key=len, reverse=True) if len(n) >= 2)
    oth = (oth + "|" if oth else "") + r"其他字段|其余字段|另一字段|非目标字段"
    brk = re.compile(rf"(?:{oth})|[，,、；;]\s*(?!(?:{are})\s*(?:为|设为|设置为|[:：=]))[\u4e00-\u9fa5]{{2,8}}(?:字段)?\s*(?:为|设为|设置为|[:：=])")
    for line in _case_text(c, _KEYS).splitlines():
        for sent in re.split(r"[。；;]", line):
            if re.search(r"页面|表单|查询条件", sent) and not re.search(r"对应列|模板中|模板文件|模板对应列|第\s*\d+\s*行|模板字段|模板校验|模板列", sent): continue
            marks = list(re.finditer(r"第\s*(\d+)\s*行", sent))
            chunks = [(int(m.group(1)), sent[m.end():marks[i+1].start() if i+1 < len(marks) else None]) for i, m in enumerate(marks)] if marks else [(0, sent)]
            active = False
            for row, ch in chunks:
                hit = re.search(are, ch)
                if hit:
                    active, sub = True, ch[hit.end():]
                    m = brk.search(sub); sub = sub[:m.start()] if m else sub
                elif active and not re.search(oth, ch): sub = ch
                else:
                    active = active and not re.search(oth, ch)
                    continue
                for m in re.finditer(r"(?<![\d.第])(\d{1,8})(?![\d.])", sub):
                    v = int(m.group(1)); pre = sub[max(0, m.start()-8):m.start()]; post = sub[m.end():m.end()+6]
                    u = re.match(r"\s*(天|小时|分钟|秒|周|月|年|位|个|项|条|行|次|元)", post)
                    if re.search(r"(?:上限|下限|最多|最少|最长|最短|低于|高于|超过|小于|大于|不超过|不得|范围|区间|共|总计|合计|统计|通过|失败|第|≤|≥|<|>|[~～至到\-])\s*[（(]?\s*$", pre) or re.match(r"\s*[~～\-]|\s*(?:至|到)\s*\d", post) or (unit and u and u.group(1) != unit) or (unit not in ("条", "行", "个", "项", "次") and re.match(r"\s*(?:条|行|张|位|个|项|次)", post)): continue
                    out.setdefault(v, set()).add(row)
    return out
def _rows_ok(it: dict, v: int, c: dict, body: str) -> bool:
    e = re.sub(r"不按[^，,。；;\n]*|不视为[^，,。；;\n]*|不算[^，,。；;\n]*|并非[^，,。；;\n]*|不是[^，,。；;\n]*", " ", _clean_exp(c)); need, edge = _th.required_points(it); pol = _rows_policy(it, body)
    if not e.strip(): return False
    allp = bool(re.search(r"全部(?:被)?解析|均被解析|全部数据进入后续处理", e)); rej = bool(re.search(r"整体[^，。；;\n]{0,6}拒绝|拒绝(?:上传|导入)|不允许(?:上传|导入)|禁止(?:上传|导入)|(?:上传|导入)失败|0\s*行解析成功|均不被解析|不被解析|字段校验结果为空", e))
    parts = {int(m.group(1)) for m in re.finditer(r"(?:仅|只)(?:成功)?(?:解析|处理|读取)(?:前)?\s*(\d+)\s*(?:行|条|数据)?", e)}
    if v in need: return not rej and not parts and not ((pc := {int(x) for x in re.findall(r"(?:成功解析|解析成功|校验通过|校验数据)\s*(\d+)\s*(?:条|行)?", e)}) and v not in pc) and bool(allp or pc or re.search(r"解析成功|上传成功|校验通过", e))
    return v in edge and ((parts == {_edge_of(it, v)[1]} and not rej and not allp) if pol == "partial" else (rej and not parts and not allp) if pol == "reject" else (allp and not rej and not parts) if pol == "all" else False)
def _op_match(case: dict, mode: str, it: dict, act: str) -> bool:
    txt = _case_text(case, _KEYS[0::2] + _KEYS[3:])
    steps, scope = _case_text(case), str(it.get("scope") or "")
    if mode == "rows": return bool(_uploads(str(case.get("测试步骤") or "")))
    if mode == "template": return bool(re.search(r"上传|导入|模板|字段校验", txt))
    if mode == "multi": return bool(re.search(r"选择|勾选|清空", txt)) and not re.search(rf"将「?{re.escape(scope)}」?\s*设置为\s*\d", steps)
    if mode in ("span_query", "span_submit"): want = _QUERY_RE if mode == "span_query" else _FORM_ANY_RE; return bool(re.search(r"开始时间|结束时间|时间范围|时间区间|至", steps)) and bool(re.search(want, txt)) and (mode == "span_query" or not re.search(r"导入|上传", steps))
    if re.search(_QUERY_RE, act): return bool(re.search(_QUERY_RE, txt))
    if act and not re.fullmatch(_BAD_RE, act):
        return act in txt or bool(re.search(_FORM_ACT_RE, txt))
    return True
def _missing(it: dict, hit: set[int]) -> list[tuple[int, bool]]:
    """还缺哪些点：[(取值, 是否越界)]，最多两个（端点一个、越界一个）。"""
    need, edge = _th.required_points(it); out = [(v, False) for v in need if v not in set(hit)]
    if not (set(edge) & set(hit)) and edge:
        out.extend([(v, True) for v in edge] if it["kind"] == "range" else [(edge[0], True)])
    return out[:4] if it["kind"] == "range" else out[:2]
def _hit(it: dict, existing, mode: str, act: str, body: str = "") -> set[int]:
    out: set[int] = set(); vals = _th.values_of(it); edge = set(_th.required_points(it)[1])
    for c in existing or []:
        if not _op_match(c, mode, it, act): continue
        if mode == "rows":
            rc = _row_counts(c)
            out |= {v for v in vals if v in rc and _rows_ok(it, v, c, body)}
        elif mode == "template":
            ev = _tpl_values(it, c, body)
            out |= {v for v in vals if v in ev and (_direction(c, v, ev[v]) in ("unknown", "fail" if v in edge else "pass"))}
        else:
            txt = _case_text(c)
            out |= {v for v in vals if _value_hit(it, v, txt, mode) and (_direction(c, v, set()) in ("unknown", "fail" if v in edge else "pass"))}
    return out
def _instant(it: dict) -> bool:
    return bool(re.search(r"即时校验|实时校验|立即提示|输入时校验|选择时校验|即时提示", f'{_local(it)} {it.get("source") or ""}'))
def _bound(it: dict, v: int, edge: bool) -> tuple[str, str, str, int, str, str, str]:
    side, limit = _edge_of(it, v)
    word = ("超过" if v > limit else "低于") if edge else "取"
    return (_fit(it.get("scope")) or str(it.get("scope") or it["raw"]), _th.label(it, v), side, limit, _th.label(it, limit), f"需求原文「{it['source'][:36]}」", word)
def _backward(it: dict) -> bool:
    return is_backward(it) or bool(re.search(r"回溯|历史|过去|往前|当前自然月", f'{_local(it)} {it.get("source") or ""}'))
def _template_one(it: dict, v: int, edge: bool, act: str, res: str, module: str, menu: str, body: str = "") -> dict:
    scope, val, side, limit, lim, src, word = _bound(it, v, edge)
    if is_span(it):
        pool = _local(it)
        def col(tag: str) -> str:
            m = re.search(rf"([\u4e00-\u9fa5]{{1,4}}){tag}时间", pool)
            return re.sub(r"^(?:[在将为由从对按和与及中]|的)+", "", m.group(1) if m else "") + tag + "时间"
        sc, ec = col("开始"), col("结束")
        fill = (f"在同一行分别：在「{sc}」对应列填入开始时间（结束时间设为当前时刻，开始时间设为结束时间 − {val}），在「{ec}」对应列填入结束时间（设为当前时刻）" if _backward(it)
                else f"在同一行分别：在「{sc}」对应列填入开始时间（开始时间设为当前时刻），在「{ec}」对应列填入结束时间（结束时间设为开始时间 + {val}）")
        target = f"「{sc}」与「{ec}」组成的跨度"
    else:
        scope = next((f for f in re.findall(r"[^\s、，,；;：:（）()|。]+", "\n".join(l for l in body.splitlines() if re.search(_TPL_RE + r"|模板", l))) if f.startswith(scope) and len(f) > len(scope) and "跨度" not in f), scope)
        target = f"「{scope}」"
        fill = f"在「{scope}」对应列填入 {v}" + (f"（单位：{it.get('unit')}）" if it.get("unit") else "")
    steps = [f"打开模板，{fill}，其余必填列填写合法数据后{act}模板。", f"查看字段校验结果中该行{target}的校验结论。"]
    expects = [f"模板文件{act}后进入字段校验并展示逐行校验结果。",
               f"该行{target}校验通过（取值等于需求{side} {lim}），不进入校验未通过列表。" if not edge else
               f"该行{target}校验未通过，失败原因指向 {val} {word}需求写明的{side} {lim}，该行不进入后续处理。"]
    note = f"{src}；模板内部字段在对应列填写后{act}校验，{'属合法取值' if not edge else '提示文案以实测为准'}"
    return _case(f"【边界】{scope}-{word}{side}（{val}）时{'校验失败' if edge else '校验通过'}", module, menu, steps, expects, "P1", note=note, act=act, res=res)
def _multi_one(it: dict, v: int, edge: bool, act: str, res: str, module: str, menu: str, body: str = "") -> dict:
    scope, val, side, limit, lim, src, word = _bound(it, v, edge)
    pick = f"在「{scope}」中选择 {v} 个有效项（{val}）。" if v > 0 else f"在「{scope}」中不选择任何项（或清空已选项）并保持已选 {val}。"
    blocked = edge and bool(re.search(r"禁止点击|不可点击|无法点击|不允许点击|禁止提交|无法提交", f'{_local(it)} {it.get("source") or ""} {body}'))
    steps = [f"进入包含「{scope}」的业务流程页面，打开对应的填写表单，并将其他必填项填写为合法值。", pick] + ([] if blocked else [f"点击【{act}】。"])
    pre = f"页面显示「{scope}」所在业务流程的填写表单，其他必填项已填写为合法值。"
    if edge:
        msg = "页面提示选择数量超过上限。" if side == "上限" else "页面提示选择数量不足。"
        state = f"「{scope}」已选项目数量为 {v}（{val}）。" + (msg if _instant(it) else "")
        if blocked: state += "提交按钮不可点击，未触发提交。"
        expects = [pre, state] if blocked else [pre, state, f"「{scope}」已选 {v} 项，{val} {word}需求写明的{side} {lim}，{msg}{no_effect(act, res)}"]
        title = f"【边界】{scope}-{word}{side}（{val}）时" + ("不可继续提交" if blocked else "被拦截")
        note = f"{src}；需求写明超限后禁止点击，不构造无法执行的提交步骤" if blocked else f"{src}；多选数量字段按选择/清空操作验证，提示文案以实测为准"
    else:
        expects = [pre, f"「{scope}」中已选中 {v} 个有效项（{val}）。", f"「{scope}」数量满足需求{side} {lim}，校验通过；{accepted(act, res)}"]
        title = f"【边界】{scope}-取{side}（{val}）时可正常使用"
        note = f"{src}；多选数量字段按选择操作验证，属合法取值"
    return _case(title, module, menu, steps, expects, "P1", note=note, act=act, res=res)
def _rows_one(it: dict, v: int, edge: bool, act: str, res: str, module: str, menu: str, body: str) -> dict:
    scope, val, side, limit, lim, src, word = _bound(it, v, edge); pol = _rows_policy(it, body)
    steps = [f"准备 {val}数据，点击【{act}】提交该模板文件（其余字段合法）。", "查看页面提示及字段校验/解析结果。"]
    if not edge: expects = [f"文件上传成功，共 {val} 数据全部被解析，未提示超过上限。", "页面无错误提示，全部数据进入后续处理。"]; note = f"{src}；行数恰等于{side} {lim}，属合法取值；提示文案以实测为准"
    elif pol == "partial": expects = [f"{val} 超过需求写明的{side} {lim}，系统提示超限，不按整个文件上传失败判定。", f"系统仅解析前 {lim} 数据，超出的 {v - limit} 条被忽略，不进入后续处理。"]; note = f"{src}；需求写明超限仅处理前 {lim}，不得断言整体上传失败"
    elif pol == "all": expects = [f"{val} 超过需求写明的{side} {lim}，需求写明全部解析，系统提示超限后仍全部解析。", f"全部 {val} 数据均被解析，无数据被忽略。"]; note = f"{src}；需求写明超限全部解析，不得断言拒绝或部分解析"
    else: expects = [f"{val} 超过需求写明的{side} {lim}，文件整体上传被拒绝并提示超限。", f"所有 {val} 数据均不被解析，字段校验结果为空。"]; note = f"{src}；需求写明超限整体拒绝上传，不得断言部分解析"
    return _case(f"【边界】{scope}-{word if edge else '取'}{side}（{val}）", module, menu, steps, expects, "P1", note=note, act=act, res=res)
def _edge_of(it: dict, v: int) -> tuple[str, int]:  # 越界值对应的是哪一侧、那一侧的上/下限是多少。
    if it["kind"] == "range": return ("上限", it["hi"]) if v >= it["hi"] else ("下限", it["lo"])
    return ("上限" if it["kind"] == "upper" else "下限"), int(it["value"])
def _span_one(it: dict, v: int, edge: bool, act: str, res: str, module: str, menu: str, body: str = "", submit: bool = False) -> dict | None:
    """区间型阈值的边界用例。返回 None 表示需求没写超限表现、只能转待澄清。"""
    scope, val, side, limit, lim, src, word = _bound(it, v, edge)
    obj = f"「{scope}」" if scope else "该时间范围"
    span = (f"结束时间设为当前时刻，开始时间设为结束时间 − {val}" if _backward(it) else f"开始时间设为当前时刻，结束时间设为开始时间 + {val}")
    state = f"{obj}的起止时间已设置，当前跨度为 {val}。"
    steps = ([f"进入包含{obj}的业务流程页面，打开对应的填写表单，并将其他必填项填写为合法值。", f"将{obj}的{span}。", f"点击【{act}】。"] if submit
             else [f"将{obj}的{span}。", f"点击【{act}】。"])
    pre = f"页面显示包含{obj}的业务流程填写表单，其他必填项已填写为合法值。"
    if submit and edge and _instant(it): state += f"跨度 {val} {word}需求写明的{side} {lim}，页面提示不满足约束。"
    if not edge:
        expects = [pre, state, f"{obj}跨度为 {val}，等于需求{side} {lim}，表单校验通过；{accepted(act, res)}"] if submit else [state, f"跨度恰为 {val}（需求{side} {lim}），查询被放行；{accepted(act, res)}"]
        title = f"【边界】{scope}-取{side}（{val}）可正常提交" if submit else f"【边界】{scope or it['raw']}-取{side}（跨度 {val}）可正常查询"
        note = f"{src}；业务提交中的时间跨度约束，属合法取值" if submit else f"{src}；取值等于{side} {lim}，属合法取值"
        return _case(title, module, menu, steps, expects, "P1", note=note, act=act, res=res)
    kind = over_kind(it, body)
    if kind == "unknown": return None
    if kind == "handle":
        expects = [pre, state, f"跨度 {val} {word}需求写明的{side} {lim}，校验通过并按需求继续处理；{accepted(act, res)}"] if submit else [state, f"跨度 {val} {word}需求写明的{side} {lim}，查询仍被放行。返回数据覆盖整个 {val} 区间（首条定位时间不晚于开始时间，末条定位时间不早于结束时间）。"]
        title = f"【边界】{scope}-{word}{side}（{val}）由业务继续处理" if submit else f"【边界】{scope or it['raw']}-{word}{side}（跨度 {val}）由后端分段拼接"
        note = f"{src}；业务提交中的时间跨度按对应业务流程触发校验，提示文案以实测为准" if submit else f"{src}；需求写明超限由后端分段请求拼接，故不判拦截，判覆盖完整性；若出现拒绝即为缺陷"
        return _case(title, module, menu, steps, expects, "P1", note=note, act=act, res=res)
    if submit:
        return _case(f"【边界】{scope}-{word}{side}（{val}）时不可提交", module, menu, steps, [pre, state, f"跨度 {val} {word}需求写明的{side} {lim}，{obj}校验不通过，提交被拦截且记录未创建；{no_effect(act, res)}"], "P1", note=f"{src}；业务提交中的时间跨度按对应业务流程触发校验，提示文案以实测为准", act=act, res=res)
    tail = "，不发起查询请求" if kind == "reject" else ""
    note = f"{src}；按{side} {lim} 判定" + ("；需求只写了约束未写超限表现，本条按「不能发起」判，以实测为准" if kind == "hard" else "")
    return _case(f"【边界】{scope or it['raw']}-{word}{side}（跨度 {val}）时不可查询", module, menu, steps, [state, f"跨度 {val} {word}需求写明的{side} {lim}，{obj}出现校验反馈{tail}。{no_effect(act, res)}"], "P1", note=note, act=act, res=res)
def _one(it: dict, v: int, edge: bool, act: str, res: str, module: str, menu: str, body: str = "", mode: str = "number") -> dict | None:
    """一条阈值边界用例：先按约束载体/操作语义分流，再套对应模板。"""
    if mode in ("template", "multi", "rows"): return {"template": _template_one, "multi": _multi_one, "rows": _rows_one}[mode](it, v, edge, act, res, module, menu, body)
    scope, val, side, limit, lim, src, word = _bound(it, v, edge)
    if mode == "count":  # 数据计数：超限表现为「超出部分不被处理」
        steps = [f"准备 {val}数据，点击【{act}】。"]
        tail = "无超限提示" if not edge else f"仅前 {lim} 被处理，并出现超限提示"
        expects = [f"{val}数据全部被处理，{tail}。" if not edge else f"{val} {word}需求写明的{side} {lim}，" + tail + "。"]
        title = f"【边界】{scope}-{word}{side}（{val}）"
        note = f"{src}；按{side} {lim} 判定。若实际是整体拒绝而非截断，本条应报缺陷；提示文案以实测为准"
    else:  # 时间/数值类：作为条件取值
        if is_span(it): return _span_one(it, v, edge, act, res, module, menu, body, mode == "span_submit")
        obj = f"「{scope}」" if scope else "该条件"
        steps = [f"将{obj}设置为 {val}。", f"点击【{act}】。"]
        state = f"{obj}的取值回显为 {val}，未被截断或改写。"
        if edge:
            title = f"【边界】{scope}-{word}{side}（{val}）时被拦截"
            state = f"{obj}已填入 {val}。" + (f"{val} {word}需求写明的{side} {lim}，页面提示不满足约束。" if _instant(it) else "")
            expects = [state, f"{val} {word}需求写明的{side} {lim}，该取值被拒绝。" + no_effect(act, res)]
            note = f"{src}；按{side} {lim} 判定。若实现是自动截断到 {lim} 而非拒绝，本条应报缺陷；提示文案以实测为准"
        else:
            title = f"【边界】{scope}-取{side}（{val}）时可正常使用"
            expects = [state, f"{obj}取值 {val} 满足需求{side} {lim}，校验通过；{accepted(act, res)}"]
            note = f"{src}；取值等于{side} {lim}，属合法取值；文案以实测为准"
    return _case(title, module, menu, steps, expects, "P1", note=note, act=act, res=res)
def build(body: str, module: str = "", menu: str = "", plan: dict | None = None, existing: list[dict] | None = None, done: set | None = None) -> tuple[list[dict], dict]:
    """按本段阈值补边界用例；返回 (新增用例, 统计)。existing 传已有用例（模型稿+补全层产出），只补缺的；
    done 传已处理阈值集合——同一阈值常在多章重复出现，不共享会在多章各生成一份边界用例。"""
    items = _th.extract(body)
    plan = plan or {}
    res = str(plan.get("result") or "结果")
    out: list[dict] = []
    stat = {"thresholds": len(items), "full": 0, "added": 0, "pending": 0, "missing": []}
    for it in items:
        key = (it["kind"], it["unit"], it.get("value"), it.get("lo"), it.get("hi"))
        if done is not None and key in done: continue
        if done is not None: done.add(key)
        mode = _mode_of(it, body, plan)
        act = _act_of(it, body, plan, mode)
        miss = _missing(it, _hit(it, existing, mode, act, body))
        if not miss:
            stat["full"] += 1
            continue
        if not act:
            msg = f"需求写明「{it['source'][:40]}」，但找不到触发该阈值的" + ("业务提交操作（如保存、提交按钮），无法判断校验时机与结果，请补充字段所在页面及提交操作路径" if mode in ("multi", "span_submit") else "业务操作（查询/提交等），无法判断校验时机与结果，请补充字段所在页面及执行操作")
            _add_pending(out, stat, f"待澄清：阈值操作路径未定义：{it['raw']}", msg, module, menu)
            continue
        made: list[dict] = []
        for v, edge in miss:
            if mode == "rows" and edge and _rows_policy(it, body) == "unknown":
                _add_pending(out, stat, f"待澄清：超限处理策略未定义：{it['raw']}", f"需求写明「{it['source'][:40]}」，但未写明超过上限后的处理策略（整体拒绝 / 仅解析前 N 行 / 截断 / 跳过非法行 / 提示），请补充", module, menu)
                continue
            c = _one(it, v, edge, act, res, module, menu, body, mode)
            if c is None:
                _add_pending(out, stat, f"待澄清：阈值超限口径未定义：{it['raw']}", f"需求写明「{it['source'][:40]}」，但没写超限后的表现（拒绝 / 截断 / 分段拼接 / 放行取整），越界用例无法判定，请确认口径", module, menu)
                continue
            made.append(c)
        if made:
            out.extend(made)
            stat["added"] += len(made)
            stat["missing"].append(it["source"][:40])
    return out, stat
def summary(stat: dict) -> str:
    """一行日志（进任务日志，评审可复核）。"""
    if not stat or not stat.get("thresholds"): return "阈值边界：本段未识别到数值阈值"
    pend = f"，转待澄清 {stat['pending']} 条" if stat.get("pending") else ""
    return f"阈值边界：识别 {stat['thresholds']} 个阈值，已覆盖 {stat['full']} 个，补用例 {stat['added']} 条{pend}"
