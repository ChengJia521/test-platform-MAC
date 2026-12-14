# -*- coding: utf-8 -*-
"""章节归属核对：字段串章节 / 操作无出处（2026-12-09）。

为什么需要：`fact_refs` 只判「这个名字在整本需求里有没有」，判不出「名字在、
章节不对」。实测（某项目 4.1 一章）模型把别的功能的规则写进本章用例，这些词整本
查得到、事实核对报 0 处，但用例根本不属于这一章。

**字段串章节**：引号里是 PRD 里某功能**字段表**定义的字段，本块（本章功能 +
随本页带来的背景段）的字段表里没有它。归属按**功能前缀**算（4.1.6 → 4.1），
本章子节与背景章节不算串章节。
**操作无出处**：其余引号词（按钮/页签/状态…）整本有出处、但本块原文里没有。

只标不删：`annotate` 写进备注（可重入）；`check_cases` 只算不写，供生成期回给
模型自查。结构判据，不认业务词、不调模型。
"""

from __future__ import annotations

import re

from core.generator.traceability import _field_base

_QUOTE = re.compile(r"[「\"“]([^」\"”\n]{1,24})[」\"”]")
_MARK = "核对提示："

# 字段表：某格以基础数据类型词开头、首格（或拆行占位后的首个非空格）是字段名。
# 与 fact_refs._cells 同口径但更严：只认「类型列」形态，场景表（异常-1|必填项缺
# 失提交|…）第二格是长描述，不会命中。
_TYPES = ("文本", "枚举", "数值", "级联", "文件", "日期", "布尔", "整数",
          "多行文本", "时间", "图片", "系统")
_TYPE_WORDS = re.compile(r"^(?:%s)" % "|".join(_TYPES))
_SEP_ROW = re.compile(r"^\|[-:|\s]+\|?$")
_HEADER_ROW = re.compile(r"^\|?(?:字段名|字段|项目)\|")
_BAD_FIELD = re.compile(r"[\d.]")

# 取值/档位不是操作；模块/入口名任何一章都可能引用。
_VALUE_LIKE = re.compile(r"^\d+|[页档]$")
_ENTRY_TAIL = ("数据", "主数据", "模块", "中心")
# 页面/区块类名词：任何一章都可能引用（「基础信息」区、「上传区」），不是某章
# 独有的操作，不当操作核算。
_PAGE_NOUNS = ("信息", "页面", "列表", "弹窗", "详情", "表单", "入口", "页签",
               "标签", "菜单", "区域", "模块", "按钮", "图标", "栏")

# 需求原文拼装标记（与 chapter_scope 同字面）：拆行、取本批章节都靠它。
_CHANGE = "【本次发版改动"


def _looks_page(name: str) -> bool:
    """页面/区块类引号词（「基础信息」「上传区」「详情弹窗」）不是操作名。"""
    return str(name or "").endswith(_PAGE_NOUNS)


def _clean(s: str) -> str:
    return re.sub(r"\s+", "", str(s or ""))


def _norm_text(text: str) -> str:
    """去空白 + 在 md 空单元格边界（「||」）拆行。

    章节正文的表格常被清洗成一行（「…说明||字段名|文本|…」），不拆行的话
    整张表落在段落中间，「以 | 开头」的行判据一条都命中不了。拆成「\\n||」
    而不是「\\n|」：左格是「说明」列的长文本、右一格才是字段名。
    """
    t = _clean(text)
    return re.sub(r"\|\|(?=[^|])", "\n||", "\n" + t).lstrip("\n")


def _family(ch: str) -> str:
    """功能前缀：4.1.6 → 4.1；4.11.4 → 4.11。归属按功能算，不按子节算。"""
    parts = str(ch or "").split(".")
    return ".".join(parts[:2]) if len(parts) >= 2 else str(ch or "")


def _quoted(case: dict) -> list[str]:
    blob = "\n".join(str(case.get(k) or "") for k in
                     ("前置条件", "测试步骤", "预期结果", "用例标题"))
    out: list[str] = []
    for m in _QUOTE.finditer(blob):
        s = m.group(1).strip()
        if s and s not in out:
            out.append(s)
    return out


def _table_fields(chunk: str) -> list[str]:
    """表格字段表里的字段名（chunk 须已过 _norm_text）。表头/分隔/场景表都不收。"""
    out: list[str] = []
    for line in str(chunk or "").splitlines():
        s = line.strip()
        if not s.startswith("|") or s.count("|") < 2:
            continue
        if _SEP_ROW.match(s) or _HEADER_ROW.match(s):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if not any(_TYPE_WORDS.match(c) for c in cells[1:]):
            continue
        # 首格是「说明」列的长文本、字段名在下一格（空单元格边界拆行后常见）：
        # 只取第一个**短**单元格当字段名，长文本不冒充字段。
        head = next((c for c in cells if c and len(c) <= 20), "")
        base = _field_base(head) if head else ""
        if 2 <= len(base) <= 20 and not _BAD_FIELD.search(base) and base not in out:
            out.append(base)
    return out


_GLOBAL: dict[tuple, dict[str, set[str]]] = {}


# 引号里的枚举取值既不是字段也不是操作：它们在原文里按「/」拼成一个单元格
# （「自有/合作」「营运/非营运/危化品运输」），单拎一个词当然「本章没写过」。
_ENUM_CELL = re.compile(r"[一-龥A-Za-z]{1,8}(?:/[一-龥A-Za-z]{1,8}){1,}")


def _is_enum(ref: str, blk: "_Block") -> bool:
    key = _clean(ref)
    if not key or key.endswith(("页", "档")):
        return False                     # 「10条/页」是分页档位，按取值处理
    return any(key in c.split("/") for m in _ENUM_CELL.finditer(blk.block_text)
               for c in m.group(0).split("/") if key == c.strip())


# 「…字段」为/是/填 值」：值为本块原文没写过的词时，那是取值不是操作。
_PICK_VALUE = re.compile(r"为「?" + r"([^」\s，。；;]{1,12})")


def _pick_value(ref: str, case: dict) -> bool:
    """引号词在用例里是「某字段的**取值**」（「选择「字段」为某值」「查看「X」的计数」），
    而不是点/跳类操作——值写没写在原文里由事实核对管，这里不报串章节。"""
    key = _clean(ref)
    if not key:
        return False
    blob = _clean("\n".join(str(case.get(k) or "") for k in
                            ("测试步骤", "预期结果")))
    # 「…为 X」「…为「X」」：X 一路吃到句读/步骤分隔为止
    if re.search(r"为「?[^\s，。；;]{0,12}?" + re.escape(key), blob):
        return True
    # 「查看「某状态」的计数」：紧跟着「的」+ 查看/计数/取值 → 被观察的对象，
    # 多半是本章已写过的状态在别的容器里计数，不当操作核。
    return bool(re.search(r"(?:查看|核对|确认)「" + re.escape(ref) + r"」的"
                          r"(?:计数|取值|数量|条数|状态)", blob))


_GLOBAL: dict[tuple, dict[str, set[str]]] = {}


# 引号里的枚举取值既不是字段也不是操作：它们在原文里按「/」拼成一个单元格
# （「自有/合作」「营运/非营运/危化品运输」），单拎一个词当然「本章没写过」。
_ENUM_CELL = re.compile(r"[一-龥A-Za-z]{1,8}(?:/[一-龥A-Za-z]{1,8}){1,}")


def _is_enum(ref: str, blk: "_Block") -> bool:
    key = _clean(ref)
    if not key or key.endswith(("页", "档")):
        return False                     # 「10条/页」是分页档位，按取值处理
    return any(key in c.split("/") for m in _ENUM_CELL.finditer(blk.block_text)
               for c in m.group(0).split("/") if key == c.strip())


# 「…字段」为/是/填 值」：值为本块原文没写过的词时，那是取值不是操作。
_PICK_VALUE = re.compile(r"为「?" + r"([^」\s，。；;]{1,12})")


def _pick_value(ref: str, case: dict) -> bool:
    """引号词在用例里是「某字段的**取值**」（「选择「字段」为某值」「查看「X」的计数」），
    而不是点/跳类操作——值写没写在原文里由事实核对管，这里不报串章节。"""
    key = _clean(ref)
    if not key:
        return False
    blob = _clean("\n".join(str(case.get(k) or "") for k in
                            ("测试步骤", "预期结果")))
    # 「…为 X」「…为「X」」：X 一路吃到句读/步骤分隔为止
    if re.search(r"为「?[^\s，。；;]{0,12}?" + re.escape(key), blob):
        return True
    # 「查看「某状态」的计数」：紧跟着「的」+ 查看/计数/取值 → 被观察的对象，
    # 多半是本章已写过的状态在别的容器里计数，不当操作核。
    return bool(re.search(r"(?:查看|核对|确认)「" + re.escape(ref) + r"」的"
                          r"(?:计数|取值|数量|条数|状态)", blob))


def _book_fields(chapters: dict) -> dict[str, set[str]]:
    """整本字段 → 功能前缀（按章节库内容缓存，生成期间反复调用只算一次）。"""
    key = (len(chapters), tuple(sorted(chapters)),
           sum(len(str((n or {}).get("text") or "")) for n in chapters.values()))
    if key in _GLOBAL:
        return _GLOBAL[key]
    by_fam: dict[str, list[str]] = {}
    for ch, node in chapters.items():
        text = _norm_text((node or {}).get("text") or "")
        if text:
            by_fam.setdefault(_family(ch), []).append(text)
    out: dict[str, set[str]] = {}
    for fam, texts in by_fam.items():
        for f in _table_fields("\n".join(texts)):
            out.setdefault(_clean(f), set()).add(fam)
    if len(_GLOBAL) > 6:
        _GLOBAL.clear()
    _GLOBAL[key] = out
    return out


def _book_repasses(chapters: dict) -> list[tuple[str, set[str]]]:
    """整本引号原名 → 功能前缀：引号只包住提示的一部分时，按整串回查。

    「某字段不能为空」这类提示，原文里常是一整句；用例只引了前半句，逐字查不到。
    这里收原文里的引号名与加粗名（2~24 字、无步骤编号），供 _Block.has 回查。
    """
    by_fam: dict[str, list[str]] = {}
    for ch, node in chapters.items():
        by_fam.setdefault(_family(ch), []).append(str((node or {}).get("text") or ""))
    out: list[tuple[str, set[str]]] = []
    for fam, texts in by_fam.items():
        names = {m.group(1).strip() for txt in texts
                 for m in re.finditer(r"[「\"“]([^」\"”\n]{2,24})[」\"”]", txt)}
        names |= {m.group(1).strip() for txt in texts
                  for m in re.finditer(r"\*\*([^*\n]{2,24})\*\*", txt)}
        out += [(n, {fam}) for n in names
                if 2 <= len(n) <= 24 and not re.match(r"^\d+[、.]", n)]
    return out


class _Block:
    """本块 = 本章功能 + 背景章节：操作出处只查这两处的原文。"""

    def __init__(self, chapters: dict, own: str, background, background_text: str):
        self.chapters = dict(chapters or {})
        self.family = _family(own)
        # 背景 = 调用方给的章节 + 拼接原文里的【k 标题】段 + 本章同功能的其他
        # 子节。生成期把兄弟子节当背景段带上（字段表就在这里），只认前两项会漏，
        # 字段全部被判成「来自别章」（2026-12-09 实测：17 条里误报 9 条）。
        self.bg = {str(x) for x in (background or [])}
        self.bg.update(re.findall(r"【(\d+(?:\.\d+)*)\s", str(background_text or "")))
        self.bg |= {c for c in self.chapters
                    if _family(c) == self.family and c != own
                    and (self.chapters.get(c) or {}).get("text")}
        # 拼接原文去成一行后行首不再带「|」：把「||」处重新拆成行，与章节库里的
        # 形态一致，否则字段名与类型列粘连，枚举取值查不到。
        self._raw_bg = _norm_text(background_text)
        fams = {self.family} | {_family(k) for k in self.bg}
        self.texts = {ch: _norm_text((n or {}).get("text") or "")
                      for ch, n in self.chapters.items()
                      if _family(ch) in fams and (n or {}).get("text")}
        self.family_text = "\n".join(t for ch, t in self.texts.items()
                                     if _family(ch) == self.family)
        self.fields = set(_table_fields(self.family_text))
        self.block_text = self._raw_bg + "\n" + self.family_text + "\n" + "\n".join(
            self.texts.get(k, "") for k in self.bg)
        # 拼接原文里的【k 标题】段一律算背景（重点段之后没有别的标题段，重点
        # 章节自身已在 self.family 里）——只取之后的部分会把重点章节也算进去，
        # 又把字段表挡在外面。没给原文（单条补生成）时退回全文。
        self._own_head = bool(re.search(r"【\d+(?:\.\d+)*\s", str(background_text or "")))
        self._repasses = _book_repasses(self.chapters)
        self._bg_fams = {_family(k) for k in self.bg}

    def has(self, name: str) -> bool:
        """名字在本块（本章原文 + 背景原文 + 同功能字段表）里有没有出处。"""
        key = _clean(name)
        if not key:
            return True
        if key in self._raw_bg or any(key in self.texts.get(k, "") for k in self.bg):
            return True
        if self._own_head:
            # 拼接原文在：只认本块（别把别章原文当出处）；引号只裹了提示一部分
            # 时，按整本引号原名回查（原文整句提示只裹了一半）。
            own = self._bg_fams
            return any(fams & own and len(n) >= 4 and n in key
                       for n, fams in self._repasses)
        return self.in_book(name)

    def in_book(self, name: str) -> bool:
        key = _clean(name)
        return bool(key) and any(key in _clean((n or {}).get("text") or "")
                                 for n in self.chapters.values())


def check_cases(cases: list[dict], chapters: dict, chapter: str,
                background: list[str] | None = None,
                background_text: str = "", max_per_case: int = 3) -> list[dict]:
    """逐条核对；返回 [{标题, 位置(从 1 起), 串章节:[(名字, 所在功能)], 无出处操作, 提示}]。

    `chapter`：本批所属章节号；`background` / `background_text`：随本页带来的
    背景章节。没有章节号就不判，宁可漏报。
    """
    blk = _Block(chapters, chapter, background, background_text)
    if not blk.family:
        return []
    book = _book_fields(blk.chapters)
    field_keys = [f for f in book if len(f) >= 2 and not _BAD_FIELD.search(f)]
    items: list[dict] = []
    for i, case in enumerate(cases or [], 1):
        wrong, no_source = [], []
        for n in _quoted(case):
            key = _clean(n)
            if len(key) < 2 or key.endswith(_ENTRY_TAIL) or _VALUE_LIKE.search(key) \
                    or _is_enum(n, blk):
                continue
            # 引号只裹了提示的一部分（原文整句提示只裹了一半）：整串
            # 回查到原文的，按提示文案处理（出处归事实核对），不当字段/操作核。
            if any(len(n) >= 4 and n in key for n, _f in blk._repasses):
                continue
            fams = book.get(key) or set()
            if not fams:                     # 包含写法（「VIN 输入框」）回推归属
                fams = set().union(*[book[f] for f in field_keys
                                     if f != key and f in key] or [set()])
            if fams:
                if blk.family in fams or key in blk.block_text \
                        or any(f in key for f in blk.fields):
                    continue
                wrong.append((n, "、".join(sorted(fams))))
                continue
            if _looks_page(n):
                continue                     # 「基础信息」「上传区」是页面区块，不是操作
            if blk.in_book(n) and not blk.has(n):
                # 「选择「字段」为某值」：前一句动的是本章字段、这句是填进去
                # 的值 → 取值出处归事实核对，不当操作核。回撤词写在本章原文里
                # 但全章没写则照报（「点击「下一步」」这种才是要拦的）。
                if _pick_value(n, case):
                    continue
                no_source.append(n)          # 整本也没有的是编造，归事实核对
        if not (wrong or no_source):
            continue
        hint = [f"「{n}」是 {fs} 章的字段，本章未提及" for n, fs in wrong[:max_per_case]]
        hint += [f"「{n}」本章原文没写过，可能来自别章" for n in no_source[:max_per_case]]
        items.append({"标题": str(case.get("用例标题") or "").strip(), "位置": i,
                      "串章节": wrong[:max_per_case],
                      "无出处操作": no_source[:max_per_case], "提示": "；".join(hint)})
    return items


def annotate(cases: list[dict], chapters: dict, chapter: str,
             background: list[str] | None = None,
             background_text: str = "") -> dict:
    """算完写进备注（只加不改，可重入），返回 {flagged, items}。"""
    res = check_cases(cases, chapters, chapter, background, background_text)
    by_title = {r["标题"]: r for r in res}
    for case in cases or []:
        r = by_title.get(str(case.get("用例标题") or "").strip())
        if not r:
            continue
        note = str(case.get("备注") or "")
        # 旧提示可能一串几条（「核对提示：A；B；文案以实测为准」）：从标记截到
        # 「文案以实测为准」之前——后者的空格形态必须留在原文里。
        note = re.sub(_MARK + r".*?(?=；\s*文案以实测为准|$)", "", note)
        extra = _MARK + r["提示"] + "（请评审确认归属）"
        case["备注"] = (note.rstrip("；") + "；" + extra).strip("；")
    return {"flagged": len(res), "items": res}


def summary(res: list[dict]) -> str:
    if not res:
        return "未发现字段串章节或操作无出处"
    n_field = sum(len(r["串章节"]) for r in res)
    n_act = sum(len(r["无出处操作"]) for r in res)
    return (f"{len(res)} 条用例有可疑引用：字段串章节 {n_field} 处、"
            f"操作无出处 {n_act} 处")


def feedback(res: list[dict], limit: int = 8) -> list[str]:
    """回给模型的自查清单（写进 write_cases 回执）：按位置点名，不带标题。"""
    return [f"第{r.get('位置', '?')}条：{r['提示']}" for r in res[:limit]]


__all__ = ["annotate", "check_cases", "feedback", "summary"]
