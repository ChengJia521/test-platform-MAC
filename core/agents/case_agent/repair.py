# -*- coding: utf-8 -*-
"""用例格式自愈：把「能机械修好」的写法问题在落盘前修掉（2026-11-01）。

为什么要有这一层：门禁（`spec.spec_issues`）只能**报** S3（步骤未按「1、」编号）
与 E4（步骤/预期未一一对应），却修不了。实测一批 88 条里有 27 条内容不错、
只是把编号写成 `1.` 或把预期合并成一段——这类问题靠模型返修要整批重写
（单轮 30~160s），靠人改要逐条点开，而它本质是**纯机械变换**。

三条纪律：

1. **只做确定性变换**。猜不准的地方一律不动（交给门禁报出来让人看）——
   错的自动修比不修更坏：把步骤和预期强行配对，会让执行的人按错的标准判失败。
2. **幂等**。修好的结果再跑一次必须一模一样，否则「合并重写」时会被二次加工
   （分批生成每块各落一次盘、最后统一合并，同一条用例至少过两遍）。
3. **不改变语义**。只碰行首编号、空行、以及「预期能不能按句对齐到步骤」，
   不改任何一个字的正文。

本模块负责**编号/行/标题/模块**这一族，预期句本身的整形在 `expect_repair`
（E1 复述改写 / E3 装饰词 / E4 幂等判据 / E5 取值绑定），依赖方向单向：
本模块引用它，它不反过来引用本模块。

修的四件事：

    R1 编号统一   `1.` / `1)` / `（1）` / `1、` 四种写法 → 统一 `1、`
    R2 空行剔除   中间的空行、行首尾空白
    R3 序号重排   丢号（1、3、5、）与重号（1、1、2、）按行序重排成 1、2、3、
    R4 行内拆号   整批写成「1、甲 2、乙 3、丙」的一行 → 拆成三行（逐条对齐的前提）
"""

from __future__ import annotations

import re

from core.agents.case_agent.expect_repair import (  # noqa: F401  对外仍按 repair.X 取用
    _NUM_ANY, _SENT_END, align_expected, bind_values, lines, polish,
    rewrite_echo, strengthen_idem, trim_decor,
)
from core.generator.case_shape import repair as _shape_repair  # noqa: E402


_INLINE_NUM = (re.compile(r"[ \t　]+(?=\d{1,3}\s*、[^\d、])"),
               re.compile(r"(?<=[。；;])(?=\d{1,3}\s*、[^\d、])"))


def split_inline(text: str) -> str:
    """把挤在一行里的多步编号拆成多行（R4，幂等）。

    模型偶尔整批写成「1、甲 2、乙 3、丙」——按行拆只剩 1 条步骤，预期却有 4 条，
    逐条对齐（R4/复述改写/取值绑定）全线失效，审计也只看得见第一句。
    只在**空白或句末标点之后**动刀，且编号后必须跟正文：正文里「按 1、2、3 的
    顺序点击」「共 3 条」这类写法拆不得。
    """
    out = str(text or "")
    for pat in _INLINE_NUM:
        out = pat.sub("\n", out)
    return out


def _lines(text: str) -> list[str]:
    return lines(text)


def renumber(text: str) -> str:
    """把各种编号式统一成「N、」并按行序重排（R1 + R3）。

    没有编号的多行也照样补号（R4 之外的兜底）：步骤/预期不带号本身就是 S3
    违规，补号是最小改动。单行加号同样处理——1 步 1 预期也是合法形态。
    """
    raw = str(text or "").strip()
    marker = ""
    mm = re.match(r"^【执行受阻[^】]*】", raw)
    if mm:
        marker = mm.group(0)
        raw = raw[mm.end():].lstrip()
        if not raw:
            return marker
    out: list[str] = []
    for ln in _lines(split_inline(raw)):
        m = _NUM_ANY.match(ln)
        body = (ln[m.end():] if m else ln).strip()
        if not body:
            continue
        out.append(f"{len(out) + 1}、{body}")
    return marker + "\n".join(out)


# 标题长度上限（规范 ≤40 字）。超了不是内容问题，是排版问题——评审在 xlsx 里
# 一行看不全就得拖滚动条，交付审计也会判「命名不合规」。截到断点处而不是硬切，
# 免得留下「…拆分为两个查询tabl」这种半截词。
_TITLE_MAX = 40
_TITLE_CUT = ("、", "，", "且", "并", "：", " ", "-")


def fit_title(text: str) -> str:
    """标题超长 → 在断点处截断，保留【正向/异常/边界】前缀。"""
    s = str(text or "").strip()
    # 括号没配平就砍到它前面——这半截括号不带任何信息。
    # 必须放在长度判断**之前**：早先的代码截断时没这一步，留下的残稿本身
    # 已经不超 40 字，长度判断一过就直接返回，半个括号就永远修不掉了
    # （2026-11-17 实测 -262 稿 6 条，全是 35~40 字）。
    if s.count("（") > s.count("）"):
        s = s[:s.rindex("（")].rstrip()
    if len(s) <= _TITLE_MAX:
        return s
    cut = s[:_TITLE_MAX]
    # 截断点仍可能落在「（模块名）」里：「…后查询不报错（规则管理」。
    # 读者以为还有下文，跨版本比对也当成另一条（2026-11-17 实测 10 条）。
    if cut.count("（") > cut.count("）"):
        cut = cut[:cut.rindex("（")]
    for sep in _TITLE_CUT:
        i = cut.rfind(sep)
        if i >= _TITLE_MAX // 2:
            return cut[:i].strip()
    return cut.rstrip("，、：。")


def _dist_tag(base: str, mod: str, used: set[str] | None = None) -> str:
    """跨模块同名的区分后缀，加得进去且不撞车才算数。

    模块名可能很长（「甲组-乙类」这种两段名），直接拼上去必超 40 字，
    下一次落盘又被 fit_title 截成半个括号——截完 dedup 再补一遍，标题越滚越长
    （2026-11-17 实测出现过 49 字带两层括号的）。所以按「全名 → 层级首段 →
    层级末段 → 横线末段」依次试，都放不下就不加：区分手段不止标题，还有
    「页面菜单」列。

    `used` 是本次同标题已用掉的区分词：两个模块可能共用末段
    （「甲页」与「乙组 > 甲页」），都降级成末段就撞成同名，
    下游 V8 按标题去重会静默删掉一条（2026-11-17 实测 1028→1027）。
    """
    used = used or set()
    head = mod.split(">")[0].strip()
    for cand in (mod, head, mod.split(">")[-1].strip(), mod.split("-")[-1].strip()):
        if not cand or cand in base or cand in used:
            continue                  # 已经带过这层区分、或别人占了，换下一个
        tag = f"（{cand}）"
        if len(base) + len(tag) <= _TITLE_MAX:
            return tag
    return ""


def repair_case(case: dict) -> dict:
    """修一条用例的格式问题；返回新 dict，不改入参。"""
    row = dict(case or {})
    steps = renumber(row.get("测试步骤", ""))
    expected = renumber(row.get("预期结果", ""))
    if steps and expected:
        # 编号句形态先修（残句/条数不等）：E1~E6 全要求逐条对齐，条数不等时
        # 整组规则都会原样返回，残句也认不出。只借步骤原文的动作补最低判据。
        expected = _shape_repair(steps, expected)
        # 对齐 → 复述改写 → 装饰词 → 幂等 → 取值绑定，顺序不能换：
        # 后一步都依赖前一步把句子切成与步骤一一对应的形态。
        expected = polish(steps, expected)
    if steps:
        row["测试步骤"] = steps
    if expected:
        row["预期结果"] = expected
    if str(row.get("用例标题") or "").strip():
        row["用例标题"] = fit_title(row["用例标题"])
    return row


def repair(cases: list[dict]) -> list[dict]:
    """整批格式自愈（幂等：修好的结果再跑一次不变）。

    末尾顺带瘦身备注列：备注只留本条 T 编号 + 执行受阻标记 + 清理句，台账复述/
    判据参考/控件与入口警示在「待澄清清单」页已有完整一份（2026-12-14 评审返工，
    实测单条 230~273 字，真判定理由被埋掉）。幂等，重复落盘不变。
    """
    out = [repair_case(c) if isinstance(c, dict) else c for c in (cases or [])]
    try:
        from core.generator import note_slim
        note_slim.slim(out)
    except Exception:  # noqa: BLE001  瘦身是增强，失败不该挡落库
        pass
    return out


def _page_signature(cases: list[dict]) -> dict[str, set[str]]:
    """模块 → 它下面用例出现过的页面菜单集合（归并的硬旁证）。"""
    sig: dict[str, set[str]] = {}
    for c in cases or []:
        if not isinstance(c, dict):
            continue
        mod = str(c.get("模块") or "").strip()
        page = str(c.get("页面菜单") or "").strip()
        if mod and page:
            sig.setdefault(mod, set()).add(page)
    return sig


def _same_page(sig: dict[str, set[str]], a: str, b: str) -> bool:
    """两个模块是否指向同一页面。任一没登记页面时不否决（无信号≠不同页）。

    这是归并的必要旁证：两类对象的同名功能块模块名高度相似（前缀整段是同一串
    字），光看名字会并错；但它们页面菜单不同，据此否决（2026-11-10 实测：A 类
    对象的碎片块被并进 B 类对象的模块，其用例整块显示在错误对象下）。
    """
    pa, pb = sig.get(a) or set(), sig.get(b) or set()
    if not pa or not pb:
        return True
    return bool(pa & pb)


def merge_modules(cases: list[dict]) -> tuple[list[dict], dict]:
    """把「页面-变更点」式的碎片模块并回它所属的页面。

    模型常按变更点自己起模块名（甲页面-结果列表、甲页面-条件默认值、甲页面-table
    拆分），本是一个页面被切成三四个 sheet，每个 sheet 三四条，正/异/边界永远凑不齐
    （2026-11-04 实测：11 个模块里 6 个偏科，评审没法按页执行）。

    只在**结构信号 + 页面旁证**同时成立时才并：名字有「-」分段、前缀子串落在某个
    更长模块名里，且两者页面菜单有交集。不认业务词，也不需要知道页面叫什么。
    """
    rows = [c for c in (cases or []) if isinstance(c, dict)]
    names = [str(c.get("模块") or "").strip() for c in rows]
    uniq = sorted({n for n in names if n}, key=len, reverse=True)
    sig = _page_signature(rows)
    mapping: dict[str, str] = {}
    for name in uniq:
        head = re.split(r"[-—–]", name, 1)[0].strip()
        if head == name or len(head) < 3:
            continue                       # 没有分段前缀，或前缀太短不可靠
        for other in uniq:
            if other == name or len(other) < len(head):
                continue
            # 同族碎片（甲-X 与 甲-Y）不互相归并，否则会 A→B、B→A 对折成一团。
            if other.startswith(head + "-") or other.startswith(head + "—"):
                continue
            # 子串判据：前缀要整段出现在目标名里。用字符集包含会把短前缀判成
            # 长名字的子集，把不同页面的模块并到一起（已实测踩坑）。
            if head not in other:
                continue
            if not _same_page(sig, name, other):
                continue
            mapping[name] = other
            break
    if not mapping:
        return rows, {"merged": 0, "detail": {}}
    for c in rows:
        nm = str(c.get("模块") or "").strip()
        if nm in mapping:
            c["模块"] = mapping[nm]
            if str(c.get("页面菜单") or "").strip() == nm:
                c["页面菜单"] = mapping[nm]
    return rows, {"merged": len(mapping),
                  "detail": {k: v for k, v in list(mapping.items())[:4]}}


_SUFFIX = re.compile(r"[（(][^（()）]*>[^（()）]*[）)]$")


def _title_key(title: str) -> str:
    """标题归一：去【维度】前缀、去「（模块 > 子模块）」后缀、去空白。

    后缀是跨模块改名时补的（`_dist_tag`）。不剥就会把同一条写成两个不同标题，
    同页同场景重复落进交付稿（2026-12-03 实测 UI-033 与 UI-200 步骤预期一字不差）。
    """
    t = re.sub(r"^【[^】]{1,6}】", "", str(title or "").strip())
    t = _SUFFIX.sub("", t)
    return re.sub(r"\s+", "", t)


def dedup_titles(cases: list[dict]) -> tuple[list[dict], dict]:
    """同名用例治理（V8 重复覆盖，2026-11-04）：标题要能区分场景。

    - 同模块内标题完全相同 → 只留第一条：同页同场景写两遍，第二条执行的是
      同样的操作、核同样的落点，不可能发现新缺陷；
    - 跨模块标题相同 → **不删**（不同页面的同类场景是真覆盖），给标题补
      「（模块名）」区分——不改的话执行人拿到两张表，分不清「全部为空直接
      查询」测的是哪张表。

    判据只认标题文本，与 V8 门禁同一把键，保证「门禁报的 = 这里治的」。
    """
    rows = [c for c in (cases or []) if isinstance(c, dict)]
    out: list[dict] = []
    cross: dict[str, str] = {}
    used: dict[str, set[str]] = {}
    dropped: list[str] = []
    renamed: dict[str, str] = {}
    for c in rows:
        title = str(c.get("用例标题") or "").strip()
        mod = str(c.get("模块") or "").strip()
        key = _title_key(title)
        if not key:
            out.append(c)
            continue
        # 同模块查重：与同 sheet 已保留的某条标题完全相同 → 真重复，删。
        if _seen(c, out, mod, key):
            dropped.append(title)
            continue
        # 跨模块同名：真覆盖，但标题必须能区分 → 补模块名（放得下才补）。
        if key in cross:
            tag = _dist_tag(title, mod, used.get(key)) if mod and mod not in title else ""
            if tag:
                new = f"{title}{tag}"
                renamed[title] = new
                c = dict(c)
                c["用例标题"] = new
                used.setdefault(key, set()).add(tag[1:-1])
        cross.setdefault(key, mod)
        out.append(c)
    return out, {"dropped": len(dropped), "renamed": len(renamed),
                 "detail_drop": dropped[:6], "detail_rename": renamed}


def _seen(case: dict, kept: list[dict], mod: str, key: str) -> bool:
    """该用例是否与**同模块**已保留的某条标题完全相同。"""
    for k in kept:
        if str(k.get("模块") or "").strip() != mod:
            continue
        if _title_key(k.get("用例标题")) == key:
            return True
    return False


def stats(before: list[dict], after: list[dict]) -> dict:
    """对比修复前后「步骤/预期条数是否匹配」，给日志用。

    只统计条数对齐率——它是最能代表「能不能直接执行」的单一指标，
    也正好对应门禁 E4。
    """
    def _aligned(rows: list[dict]) -> int:
        n = 0
        for c in rows or []:
            if not isinstance(c, dict):
                continue
            s = len(_lines(c.get("测试步骤", "")))
            e = len(_lines(c.get("预期结果", "")))
            if s and s == e:
                n += 1
        return n
    b, a = _aligned(before), _aligned(after)
    return {"对齐前": b, "对齐后": a, "修复": max(0, a - b),
            "总数": len([c for c in (after or []) if isinstance(c, dict)])}
