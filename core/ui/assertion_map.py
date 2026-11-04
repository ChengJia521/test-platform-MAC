"""预期结果 → 可观测断言（确定性，不经 LLM）——编排入口。

为什么要有它：改造前「预期结果」只生成 `# 预期: …` 注释，脚本跑绿了也不能说明
功能对——这轮把能确定性转的预期直接转成 `expect(...)`，转不了的留
`# TODO: 需人工补断言`（再由 web_agent 的 `expected_to_assertion` 工具用 LLM 补）。

对齐方式：用例模板规定「步骤 1、2、3」与「预期 1、2、3」一一对应，
所以按下标把第 i 条预期挂到第 i 步末尾；条数不一致时全部挂到末尾并在
注释里说明（不硬凑对应关系）。

分层（各管一段，单文件 ≤300 行红线）：
- `assertion_tokens`  预期文本 → 可断言字面量的抽取与判定；
- `assertion_rules`   确定性规则链（句式 → 断言，本地、可复现、零成本）；
- 本模块              编排：⓿覆盖行 → ①确定性 → ②LLM 缓存 → ③TODO 兜底，
                      以及定位器纠偏（_sanitize）与按步骤挂载（per_step）。
"""

from __future__ import annotations

import re

from core.ui.assertion_rules import _deterministic          # noqa: F401  兼容旧引用
from core.ui.assertion_rules import _field_from_step        # noqa: F401  借主语用
from core.ui.assertion_tokens import (                      # noqa: F401  兼容旧引用
    align_value, field_role, split_expect, tokens,
)

# 证据门（单双引号、动态计数、构件名）拆到 assertion_evidence。
from core.ui.assertion_evidence import cache_evidence as _cache_evidence  # noqa: E402
# 兼容别名：web_agent/tools_recon.py 与 scripts/fill_assertions.py 仍从这里 import
# 那两个正则（它们各自有真值门，拆模块时不能把这两个名字弄丢）。
from core.ui.assertion_evidence import COUNT_LIT_RE as _COUNT_LIT_RE      # noqa: E402
from core.ui.assertion_evidence import TEXT_LIT_RE as _TEXT_LIT_RE        # noqa: E402


def is_status_phrase(text) -> bool:
    """整条预期是否只是一句状态话术（…成功/完成/生效）——这类要靠结构断言兜。"""
    from core.ui.assertion_tokens import _NOISE, _STATUS_RE
    src = str(text or "").strip()
    return bool(_STATUS_RE.match(src)) and src not in _NOISE


def _sanitize(code: str) -> str:
    """断言代码的定位器纠偏：`locator("table").first` 命中隐藏的日历表。

    真机实测：页面第一个 <table> 是日期组件的日历（hidden），断言「表格可见」
    永远失败；业务表格必须按可见性+排除日历表来挑。

    第二件事：`expect(_field(...)).to_have_value("X")` 对自定义下拉容器
    （select-container，真实是 div）会报「not an input」，一律改走
    `_expect_value`（输入框读 value、容器读文本，且容忍截断/格式化）。
    """
    out = str(code or "")
    for q in ('"', "'"):
        out = out.replace("page.locator(%stable%s)" % (q, q), "_visible_table(page)")
    out = _HAVE_VALUE_ASSERT.sub(
        lambda m: '_expect_value(page, "%s", "%s")' % (m.group(1), m.group(2)), out)
    out = _NOT_EMPTY_ASSERT.sub(
        lambda m: '_expect_not_empty(page, "%s")' % m.group(1), out)
    # 否定断言必须只看**可见**文本：Playwright 的 to_contain_text 默认读 textContent，
    # 而其它页签的字段仍在 DOM 里（v-show 隐藏），于是 `not_to_contain_text(某字段)`
    # 在默认页签上必然假失败（页面上根本没渲染它，但 DOM 里有）。
    out = _NEG_TEXT_ASSERT.sub(
        lambda m: ".not_to_contain_text(%s, use_inner_text=True)" % m.group(1), out)
    return out


_HAVE_VALUE_ASSERT = re.compile(
    r'expect\(_field\(page, "([^"]+)"(?:, kind="select")?\)\)\.to_have_value\("([^"]*)"\)')
# 「刚填过 → 非空」的弱断言同样对 div 容器不成立（not an input）
_NOT_EMPTY_ASSERT = re.compile(
    r'expect\(_field\(page, "([^"]+)"\)\)\.not_to_have_value\(""\)')
# 否定文案断言（单双引号都要认）：给它们补 use_inner_text=True
_NEG_TEXT_ASSERT = re.compile(r"\.not_to_contain_text\((['\"][^'\"]*['\"])\)")


def one(text, module: str = "", step: str = "") -> tuple[str, str, str]:
    """一条预期 → (断言代码, 类别, 说明)。

    四级链路，顺序不许调换：
    ⓿ 覆盖行（`data/kb/assertions/<项目>.json` 里 `override=true` 的条目）——
       有真机截图/探针证据、专门用来纠正「规则把文档措辞断死」的定稿断言；
    ① 确定性规则（`_deterministic`，见 assertion_rules；导航类 visible_text 例外，
       先让有证据的缓存命中——它看过真机，规则只是按句式推「落地了」）；
    ② LLM 断言缓存（同文件，非覆盖行，由 `scripts/fill_assertions.py` 批量灌入，
       命中即 kind="llm"）；
    ③ 都转不出 → `# TODO: 需人工补断言（…）｜待补原因：<原因>`，
       原因必须写在断言区（不是只写在报告里），人工接手时不用再猜。

    step 是这一步的原文：断言真值要和「实际输入值」对齐，不然后者永远输给
    用例预期里那个抄错的值（见 align_value）。
    """
    # ⓿ 覆盖行（有真机证据的定稿断言）优先于确定性规则：规则只按句式猜，猜出来的
    #    真值偶尔是需求文档的措辞，页面上压根没这句。这类条目只有看过截图/探针
    #    才知道该改成什么，所以让它整体优先。
    try:
        from core.ui import assertion_cache as _ov
        ov = _ov.lookup_override(text)
    except Exception:                       # noqa: BLE001  没有表就当没有覆盖行
        ov = None
    if ov and not _cache_evidence(text, str(ov.get("code") or ""), module):
        note = str(ov.get("note") or "按真机证据回填")
        if ov.get("weak"):
            note = "弱断言（结构）：" + note
        return _sanitize(str(ov["code"])), "llm", note
    code, kind, note = _deterministic(text, module, step)
    # 导航规则只按句式推「落地了」；证据缓存是看过真机/探针的定稿断言，先给它
    # 一次机会，没命中再回落到规则结果。其余确定性分支照旧优先。
    if kind != "todo" and kind != "visible_text":
        return _sanitize(code), kind, note
    try:
        from core.ui import assertion_cache as _cache
        hit = _cache.lookup_as_assertion(text)
    except Exception:                       # noqa: BLE001  缓存层坏了退回 TODO
        hit = None
    drop = ""
    if hit:
        drop = _cache_evidence(text, str(hit.get("code") or ""), module)
        if drop:
            hit = None                      # 无证据的 LLM 断言下架，退回 TODO
    if hit:
        note = str(hit.get("note") or "LLM 按预期原文回填")
        if hit.get("weak"):
            note = "弱断言（结构）：" + note
        return _sanitize(str(hit["code"])), "llm", note
    if kind == "visible_text":
        return _sanitize(code), kind, note
    # 借主语：预期写「输入框显示X」却没写控件名，而**配对的步骤**写了
    # （「在「订单号」输入框输入X」）。步骤与预期一一对应是平台硬约束，借不算猜。
    # 只放在这一层、这个位置：缓存（有真机证据的定稿断言）必须先有机会命中，
    # 否则文本推断会顶掉证据（test_28：缓存是 value=""，借出来是 value="abc"）。
    if note == "字段取值未写字段名":
        _f = _field_from_step(step)
        if _f:
            code2, kind2, note2 = _deterministic("「%s」%s" % (_f, text), module, step)
            if kind2 != "todo":
                return _sanitize(code2), kind2, note2 + f"（控件名取自步骤：{_f}）"
    # 待补原因写进注释：报告里能按原因分组，人工补的时候直接看这一行。
    hint = re.sub(r"^#\s*TODO:\s*需人工补断言（(.*)）$", r"\1", code) or "未分类"
    tail = f"｜待补原因：{note}"
    try:
        from core.ui import assertion_cache as _cache2
        cache = _cache2.current()
        why = cache.skip_reason(text) if cache is not None else ""
    except Exception:                       # noqa: BLE001
        why = ""
    if why:
        tail += f"｜LLM 也转不了：{why}"
    if drop:
        tail += f"｜LLM 断言已下架：{drop}"
    return (f"# TODO: 需人工补断言（{hint}）{tail}", "todo", note)


def per_step(step_texts: list[str], expected, module: str = "",
             remark: str = "") -> list[dict]:
    """把预期条目按序号挂到步骤上：返回 [{step_no, exp, code, kind, note}]。

    条数与步数一致 → 按下标一一对应（用例模板的硬约定）；
    不一致 → 全部挂到 `step_no=0`（表示「末尾统一断言」，不硬凑对应）。

    `remark` 是该用例的备注列：平台把「哪一句真值未定」记在这里
    （`待产品确认（T-03）文案待确认·预期第2句`），本函数按句号**只废那一句**。
    以前标记写在预期正文里，一条用例 4 句预期只要有 1 句待确认，4 句全落 TODO；
    改成句级之后另外 3 句照常断言。
    """
    items = split_expect(expected)
    if not items:
        return []
    aligned = len(items) == len(step_texts)
    # 步骤比预期多 1：用例把最后一步写成了两句（「切换到「××」table」
    # +「查看返回后选中的 table 与取值」），预期仍按序对应前 N-1 步、最后一条落到
    # 末步。整段挂末尾会让「上传后应有 xxx.xlsx」跑到最后一步去断 → 100% 假失败。
    # 只收「多条预期」的情形：单条预期对多步时按序无从谈起，仍走「挂末尾」。
    tail1 = len(items) >= 2 and len(items) + 1 == len(step_texts)
    from core import pending_mark as _pmark
    undecided = _pmark.pending_lines(remark)
    out = []
    for i, exp in enumerate(items, 1):
        # 按序号对应时，把该步原文交给断言层：真值以「实际输入值」为准。
        if aligned:
            step_no = i
        elif tail1:
            step_no = i if i < len(items) else len(step_texts)
        else:
            step_no = 0
        step = (step_texts[step_no - 1]
                if step_no and step_no <= len(step_texts) else "")
        # 备注点名这一句真值未定 → 只废这一句，不连带整条用例。
        if _pmark.WHOLE in undecided or i in undecided:
            out.append({"step_no": step_no, "exp": exp,
                        "code": "# TODO: 需人工补断言（备注标注待产品确认，该句真值未定）",
                        "kind": "todo", "note": "备注标注该句待确认"})
            continue
        code, kind, note = one(exp, module=module, step=step)
        # 整句转不出 → 才拆句。整句能断就不拆：拆了断言会变碎，看不出作者原意。
        # 实测多分句 TODO 里 37% 靠这一步救回，救回的多是结构类分句（弹窗/页签/字段值）。
        if kind == "todo":
            from core.ui import assertion_split as _sp
            alt = _sp.orchestrate(exp, module=module, step=step, one=one)
            if alt:
                code, kind, note = alt
        out.append({"step_no": step_no, "exp": exp,
                    "code": code, "kind": kind, "note": note})
    return out


def summary(rows: list[dict]) -> dict:
    """统计：确定性多少条、LLM 回填多少条、仍待人工多少条。

    三类互斥且合计 = 预期条目总数，报告里的四类口径（见
    `script_generator.generate` 的 assert_stats）就建立在这三个数上。
    """
    total = len(rows)
    todo = sum(1 for r in rows if r["kind"] == "todo")
    llm = sum(1 for r in rows if r["kind"] == "llm")
    weak_action = sum(1 for r in rows if r["kind"] == "weak")
    llm_weak = sum(1 for r in rows if r["kind"] == "llm"
                   and str(r.get("note") or "").startswith("弱断言"))
    return {"assert_total": total, "assert_ok": total - todo,
            "assert_todo": todo, "assert_llm": llm, "assert_llm_weak": llm_weak,
            # 四类互不重叠：weak 只算「本步动作推导」的结构断言；
            # LLM 产出的弱断言已含在 assert_llm 里，用 assert_llm_weak 单列。
            "assert_weak": weak_action,
            "assert_det": total - todo - llm - weak_action}
