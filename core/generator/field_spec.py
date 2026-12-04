"""字段规格提取（通用规则，2026-10-31）。

只做一件事：把 PRD 正文里的**字段级约束**抽成结构化规格。展开成用例在
field_matrix.py，两层分开是因为「认语言模式」和「按类目出用例」改起来互不影响。

识别的七类约束（FIELD_RULES）：必填 / 长度上限 / 长度下限 / 非负数字 /
字母数字组成 / 日期格式 / 枚举取值 / 唯一性。

规则只依赖「必填」「不超过 N 个字符」「5~20 个字符」「非负」「YYYY-MM-DD」
「取值：A/B/C」这类通用语言模式，**不写死任何字段名**——字段名只是顺带取出来的
变量。表格行、冒号行、序号行、引号行四种写法都能认。

长度约束有三种写法，处理口径不同（都是「PRD 没写就不猜」）：
- 只写上限（不超过/最多 N）→ 只出上限边界，不造下限；
- 只写下限（至少/不少于 N）→ 只出下限边界，上限走待澄清；
- 区间（5~20 个字符）→ 上下限都拿到，边界双向（恰好 + 越界各两条）。
"""

from __future__ import annotations

import re

# 语言模式（正则/关键词表）在 field_spec_words，这里原样转出：
# 测试与外部按 `field_spec._len_range` 这类名字取用时行为不变。
from core.generator.field_spec_rows import (  # noqa: F401
    _HEADER_TOKENS, _REQUIRED_CELL, _RULE_MARKS, _cells, _is_column_header,
    _is_header, _looks_like_field_rule, _not_field_row, _parse_columns,
    _required_in_cell, _tight,
)
from core.generator.field_spec_words import (  # noqa: F401
    _ALNUM_KWS, _CTRL_KWS, _DATE_KWS, _ENUM_KWS, _ENUM_SPLIT, _ENUM_TAIL, _LEAD_NO,
    _LEN_RANGE_RE, _LEN_UNITS, _LEN_UNIT_CHAR, _LEN_UNIT_POS, _LEN_WORDS,
    _LEN_WORD_NEAR, _MAX_LEN_RES, _MIN_LEN_RES, _NAME_MAX, _NONNEG_KWS, _QUOTED,
    _REQUIRED_KWS, _STRUCT_LABELS, _UNIQUE_KWS, _VAGUE_KWS, len_unit_ok,
)

# 七类约束（顺序即用例展开顺序，由 field_matrix 使用）。
FIELD_RULES = {
    "required": "必填：空值提交被拦截",
    "max_len": "长度上限 N：恰好 N 可保存 + N+1 被拦截（正反双向）；"
               "区间写法上下限都取，另补下限侧两条",
    "min_len": "长度下限：PRD 只给下限时只出下限边界，上限口径待确认",
    "nonneg": "非负数字：负数与非数字字符被拦截",
    "alnum": "字母/数字组成：含特殊字符被拦截",
    "date": "日期格式：非 YYYY-MM-DD 被拦截",
    "enum": "枚举取值：越界值在表单与导入两处都被拦截",
    "unique": "唯一性：重复值被拦截 + 编辑改重（排除自身）",
}

def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


# 单位守卫（「≤ N」的 N 是不是字符数）在 field_spec_words.len_unit_ok，
# 与 `_MAX_LEN_RES` 那批正则同住一个文件。


def _max_len(text: str) -> int:
    raw = str(text or "")
    for rx in _MAX_LEN_RES:
        for m in rx.finditer(raw):
            try:
                n = int(m.group(1))
            except (TypeError, ValueError):
                continue
            if 0 < n <= 10000 and len_unit_ok(raw, m):
                return n
    return 0


def _min_len(text: str) -> int:
    raw = str(text or "")
    for rx in _MIN_LEN_RES:
        for m in rx.finditer(raw):
            try:
                n = int(m.group(1))
            except (TypeError, ValueError):
                continue
            if 0 < n <= 10000 and len_unit_ok(raw, m):
                return n
    return 0


def _len_range(text: str) -> tuple[int, int]:
    """区间写法 → (下限, 上限)；不是合法长度区间返回 (0, 0)。

    三道守卫（缺一不解析，识别不了就当没有约束，绝不凭印象编边界）：
      1. 数字区间 `\\d+[~至-]\\d+`；
      2. 紧邻后缀是明确长度单位（个字符/字符/个字/位数字/个数字/位数/位）；
      3. 长度语义词（长度/字符数/位数/字数）——「位」类后缀必须靠它成立，
         字符计量后缀（个字符/字符/个字）本身就是长度语义，可单独成立。
    反例（必须全部不命中）：「等待 5-10 分钟」「2026-10-01」「取第 5-20 位字符」。
    「几千万」这类语义区间不处理（只认数字）。
    """
    raw = str(text or "")
    for m in _LEN_RANGE_RE.finditer(raw):
        # 「第 X 位」说的是位置不是长度：前面紧挨着「第」直接跳过。
        if raw[:m.start()].rstrip().endswith("第"):
            continue
        try:
            lo, hi = int(m.group(1)), int(m.group(2))
        except (TypeError, ValueError):
            continue
        if not (1 <= lo < hi <= 10000):
            continue
        unit = m.group(3) or ""
        has_word = any(w in raw for w in _LEN_WORDS)
        if unit in _LEN_UNIT_CHAR:
            return lo, hi                     # 「5~20 个字符」自证长度
        if unit in _LEN_UNIT_POS:
            if has_word:
                return lo, hi                 # 「5-20 位数字」靠「位数」成立
            continue
        # 没有后缀单位：只有「长度为 5 至 20」这种紧邻长度词的写法才算。
        if _LEN_WORD_NEAR.search(raw[:m.start()]):
            return lo, hi
    return 0, 0


def _enum_values(text: str) -> list[str]:
    """取「取值：A/B/C」式枚举值；取不到就返回空（不当枚举处理）。"""
    raw = str(text or "")
    low = raw.lower()
    pos, kw_len = -1, 2
    for kw in _ENUM_KWS:
        i = low.find(kw)
        if i >= 0 and (pos < 0 or i < pos):
            pos, kw_len = i, len(kw)
    if pos < 0:
        return []
    tail = raw[pos + kw_len:].strip()
    tail = re.sub(r"^(?:为|是|包括|包含)?\s*[：:\s]*", "", tail)
    tail = re.sub(r"[（(【\[].*$", "", tail)     # 括号里是补充说明，不是取值
    tail = _ENUM_TAIL.sub("", tail).strip(" ：:。.；;")
    if not tail:
        return []
    vals = [v.strip() for v in _ENUM_SPLIT.split(tail) if 1 <= len(v.strip()) <= 12]
    return vals if len(vals) >= 2 else []


def categories(text: str) -> list[str]:
    """约束文本命中的类目（有序、去重）。"""
    low = str(text or "").lower()
    hits: list[str] = []
    if any(k in low for k in _REQUIRED_KWS):
        hits.append("required")
    if _max_len(text) or _len_range(text)[1]:
        hits.append("max_len")          # 区间也走长度类目（上下限都拿到了）
    elif _min_len(text):
        hits.append("min_len")
    if any(k in low for k in _NONNEG_KWS):
        hits.append("nonneg")
    if any(k in low for k in _ALNUM_KWS):
        hits.append("alnum")
    if any(k in low for k in _DATE_KWS):
        hits.append("date")
    if _enum_values(text):
        hits.append("enum")
    if any(k in low for k in _UNIQUE_KWS):
        hits.append("unique")
    return hits


def _split_name_body(line: str) -> tuple[str, str]:
    """一行 → (字段名候选, 约束文本)。认表格行、冒号行、引号行三种形态。"""
    raw = str(line or "").strip()
    if not raw or raw.startswith("#"):
        return "", ""
    if "|" in raw:                                  # markdown 表格行
        cells = [c.strip() for c in raw.strip("|").split("|")]
        cells = [c for c in cells if c and not re.fullmatch(r"[\s:\-]+", c)]
        if len(cells) >= 2:
            return _tight(_LEAD_NO.sub("", cells[0]))[:_NAME_MAX], " ".join(cells[1:])
        return "", ""
    body = _LEAD_NO.sub("", raw)
    for sep in ("：", ":"):
        if sep in body:
            head, rest = body.split(sep, 1)
            head = head.strip()
            # 名字短、且本身不含约束词，才当字段名（避免把整句当名字）
            if head and len(head) <= _NAME_MAX and not categories(head):
                return head, rest.strip()
            break
    m = _QUOTED.search(body)
    if m and categories(body):
        return m.group(1)[:_NAME_MAX], body
    return "", body


_TIER_SPLIT_RE = re.compile(r"[；;]")


def _multi_tier_max(text: str) -> list[int]:
    """一行内给**同一字段**写了两档以上长度上限 → 返回各档值；不是就返回空。

    病灶（2026-11-14 某项目实测）：「个人 ≤100；非个人 ≤30」被 `_max_len` 取首个
    命中抽成单值 100，非个人的 30 直接丢了；模型又按正文各自补边界，两路口径
    互相矛盾被评审当场抓住。多个不同上限=哪一档都定不准，与其猜一档产用例，
    不如整行转待澄清让产品写明各档边界与提示文案。

    四条判据全中才算，缺一律维持原状（宁可漏判也不误伤，误判会把可用规格变成
    废待澄清）：
    ① 分号分段，**每段各有一个**上限（少一段=不是「每档一个上限」的写法）；
    ② 每段**只有一个**上限命中——一段里两个上限是「甲字段≤100、乙字段≤18」
      那种多字段行，跟分档无关（4.8.5 查询区行实测就是这种）；
    ③ 单位守卫 `len_unit_ok` 必须在**整行**上判：它在段内判会失真——「个人
      ≤100」单拎出来既无长度单位也无长度语义词，按段判等于全判不成（第一版
      实测正反例全挂在这）；整行判与 `_max_len` 用的是同一份证据，口径一致；
    ④ 各段值互不相同（「≤100；≤100」是同值重复，单值照常可用）。
    """
    raw = str(text or "")
    cuts = [m.start() for m in _TIER_SPLIT_RE.finditer(raw)]
    if len(cuts) < 1:
        return []
    segs = len(cuts) + 1
    hits: dict[int, list[int]] = {}
    for rx in _MAX_LEN_RES:
        for m in rx.finditer(raw):
            try:
                n = int(m.group(1))
            except (TypeError, ValueError):
                continue
            if not (0 < n <= 10000) or not len_unit_ok(raw, m):
                continue
            seg = sum(1 for c in cuts if c < m.start())
            found = hits.setdefault(seg, [])
            if n not in found:
                found.append(n)
    if len(hits) != segs:
        return []                       # 有整段没写上限
    if any(len(v) != 1 for v in hits.values()):
        return []                       # 某段两个上限=多字段行，不是分档
    vals = [v[0] for _, v in sorted(hits.items())]
    return vals if len(set(vals)) >= 2 else []


# 叙述型分区行：「查询区：主体名称（文本，最长 100 字符…）、统一信用代码（…）」
# ——冒号前是**版面分区标题**不是字段名。2026-11-15 实测：它被当成叫「查询区」
# 的字段、把第一个上限 100 挂上去，产出「【边界】查询区-恰好100字符时可保存」
# ——页面上没有这个字段，评审抓住的口径矛盾三行就出自这里（交接待修复2）。
# 判据只认形态：正文里 ≥2 个「名字（内容）」并列、且**每个括号里都真有约束**
# （categories 非空）；名字与冒号前同名的不展开（那是主字段带括注的写法）。
_ITEM_RE = re.compile(r"([\u4e00-\u9fa5A-Za-z0-9]{2,14})（([^（）]{2,80})）")


def _variants(name: str, body: str, line: str) -> list[tuple[str, str]]:
    """一行 → [(字段名, 约束文本)]；叙述分区行展开成子项，其余原样一条。"""
    if "|" in line or not name or not body:
        return [(name, body)]
    items = _ITEM_RE.findall(body)
    if len(items) < 2:
        return [(name, body)]
    # 连词开头的不是并列子项名（「与说明文件（≤50）」——那是前一项的伴句），
    # 挡掉它免得展开出一个半截假字段。
    kept = [(n.strip(), b) for n, b in items
            if categories(b) and n.strip() != name
            and n.strip()[0] not in "与和及或并"]
    return kept or [(name, body)]


def _row_specs(line: str, variants: list[tuple[str, str]],
               seen: set) -> list[dict]:
    """叙述分区行展开后的逐子项抽取（extract 主循环的旁路，判定同口径）。"""
    out: list[dict] = []
    for name, body in variants:
        if _is_header(name, body) or _not_field_row(line, name):
            continue
        cats = categories(body)
        tiers = _multi_tier_max(body)
        if tiers:
            continue          # 分档子项转待澄清由主路径负责，旁路不产假用例
        lo, hi = _len_range(body)
        max_len = _max_len(body) or hi
        min_len = _min_len(body) or lo
        key = (name.lower(), tuple(cats))
        if not cats or key in seen:
            continue
        seen.add(key)
        out.append({
            "name": name, "cats": cats, "vague": False,
            "max_len": max_len, "min_len": min_len,
            "span": bool(hi and max_len == hi and min_len == lo),
            "enum": _enum_values(body),
            "source": _clean(line)[:120],
        })
    return out


def extract(text: str, gaps: list | None = None) -> list[dict]:
    """PRD 正文 → 字段规格列表。同一（字段, 类目集合）只保留首次出现。

    `gaps` 非空时把「有约束但没写明字段名」的行收集进去，由调用方转成
    T-xx 待澄清。**不再用「该字段」兜底**：那个占位会一路进用例标题
    （「【异常】该字段-输入负数时被拦截」），真实产物里占 7~8%，
    评审一眼就是废用例——宁可少一条用例、多一条待澄清，也不要一条假用例。
    """
    specs: list[dict] = []
    seen: set[tuple] = set()
    header: str = ""                # 最近的已知列头行（按列语义解析用）
    for line in str(text or "").splitlines():
        if _is_column_header(line):
            header = line
            continue
        parsed = _parse_columns(header, line) if header else None
        if parsed is not None:
            name, body = parsed          # 列语义归一后的字段/约束文本
            from_columns = True
        else:
            name, body = _split_name_body(line)
            from_columns = False
        variants = _variants(name, body, line)
        if len(variants) > 1:
            specs.extend(_row_specs(line, variants, seen))
            continue
        if not body or _is_header(name, body) or _not_field_row(line, name):
            continue
        cats = categories(body)
        if not from_columns and len(_cells(line)) >= 4:
            # 有独立「必填」列时只按列判：正文里的「必填」多为**别的字段**的说明。
            # 列语义路径已在 _parse_columns 按列归位，无需再剥。
            cats = [c for c in cats if c != "required"]
        if _required_in_cell(line) and "required" not in cats:
            cats = ["required"] + cats
        vague = (not cats) and any(k in body for k in _VAGUE_KWS)
        if not cats and not vague:
            continue
        key = (name.lower(), tuple(cats))
        if key in seen:
            continue
        seen.add(key)
        if not name:
            # 有约束、没字段名，分两种情况：
            # ① 短的字段约束（「必填，不超过20个字符」）—— 确实缺字段名，报给产品；
            # ② 长的业务规则句（「订单金额=小计-抵扣+运费；运费规则：满88免运费」）——
            #    `_split_name_body` 只要看到约束词就当规格，实际是规则正文。
            #    这类既不产用例也不报缺口，报出去是纯噪音（10 份真实 PRD 实测 8 条
            #    gap 全是这种误判）。
            if gaps is not None and _looks_like_field_rule(body):
                gaps.append({"cats": cats, "body": _clean(line)[:100]})
            continue
        # 区间写法与「不超过/至少」互为主备：单独写法优先，缺哪一侧用区间那侧补。
        lo, hi = _len_range(body)
        max_len = _max_len(body) or hi
        min_len = _min_len(body) or lo
        tiers = _multi_tier_max(body)
        if tiers:
            # 分档写法（「个人 ≤100；非个人 ≤30」）不产边界用例、转待澄清：
            # 只把值抽成单条会吞掉一档，拆成每档一条又会造出「非个人 31 字被
            # 拦截」这种对另一档**根本不成立**的用例（同一字段两条互相打脸，
            # 正是 2026-11-14 被评审抓住的口径矛盾）。各档边界与适用条件只有
            # 产品能定，这里绝不猜。
            if gaps is not None:
                gaps.append({"cats": cats, "body": _clean(line)[:120],
                             "tiers": tiers, "name": name})
            continue
        specs.append({
            "name": name,
            "cats": cats,
            "vague": vague,
            "max_len": max_len,
            "min_len": min_len,
            # span=True 表示上下限是 PRD 明文写的区间 → 边界必须双向。
            "span": bool(hi and max_len == hi and min_len == lo),
            "enum": _enum_values(body),
            "source": _clean(line)[:120],
        })
    return specs
