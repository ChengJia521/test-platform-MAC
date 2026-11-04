# -*- coding: utf-8 -*-
"""矩阵扩展三类：查询组合 / 状态流转 / 跨字段关联（2026-10-31）。

`field_matrix.build_cases` 覆盖的是「单个字段自身的约束」（必填/长度/数值/枚举…），
这三类是**字段之间/操作序列之间**的缺口，PRD 里通常只用一两句话带过，模型最
容易漏：

    查询组合   全空查询（条件都不填直接查）/ 单条件 / 组合过滤
    状态流转   启用↔停用往返 / 非法跳转（从终态直接切另一个未定义状态）
    跨字段关联 起止时间先后（开始晚于结束）/ A 必填则 B 必填

三条纪律（与 field_matrix 一致）：
1. **只按 PRD 明文的信号触发**：没有「查询条件」这类字样、没有成对的起止字段、
   没有状态枚举，就不造这一类用例；宁可不报，也不凭空发明功能。
2. **不替产品拍板**：提示文案、是否允许非法跳转、必填联动规则，PRD 没写就
   `【待确认】` + 备注说清缺什么，由 sheets 统一编号进待澄清清单。
3. 全部走通用词表（查询/筛选/启用/停用/开始/结束/必填），**不出现任何项目名或
   业务专属名词**——字段名一律取自本段 PRD 抽出的事实。

步骤语句一律照 `core/ui/step_vocabulary` 的白名单句式写（动作 + 可定位对象、
一句一动作），否则平台自己补的用例反而把 G5 残留顶上去，UI 脚本落地也只能留 TODO。
"""

from __future__ import annotations

import re

from core.generator.act_kind import accepted, no_effect
from core.generator.matrix_status import status_flow_cases  # noqa: F401  状态流转拆出去

# 查询区域信号（通用交互词，不含业务名词）。
_QUERY_MARKS = ("查询条件", "筛选条件", "过滤条件", "查询项", "筛选区",
                "查询区域", "条件查询", "检索条件")
# 起止字段的词根；同一段里同时命中「起」与「止」侧才认为成对存在。
_START_WORDS = ("开始", "起始", "生效", "起算", "起始日")
_END_WORDS = ("结束", "截止", "终止", "失效", "到期")
# 明确写了「条件必填」的句式（有才出关联必填用例，没有就只问不造）。
_COND_REQ = re.compile(r"(若|如果|当|一旦)[^。；\n]{0,25}(必填|填写|选中|勾选)"
                       r"[^。；\n]{0,25}(则|就|需|必须|也要)")

# 起止「成对存在」的关系信号：没有这类措辞就不认为成对，避免把别的章节
# 里的「生效日期」当成本章的起止对。
_PAIR_MARKS = ("早于", "晚于", "不早于", "不晚于", "成对", "先后", "区间",
               "起止", "时间段", "时间范围")
# 起止字段名的取词规则：只取「起止词 + 时间后缀」本体，不猜前缀
# （「计划开始时间」→「开始时间」）：宁可名字略短，也别把「必须早于」这类状语
# 当成字段名。取到的是**名字**，不是取值——具体文案照样进【待确认】。
_START_NAME = re.compile(r"(?:开始|起始|生效|起算)(?P<suf>时间|日期|时刻|日|期)?")
_END_NAME = re.compile(r"(?:结束|截止|终止|失效|到期)(?P<suf>时间|日期|时刻|日|期)?")


def _pair_names(text: str) -> tuple[str, str]:
    """正文里成对出现时，把起/止字段名取出来（取不到就返回空串）。"""
    if not any(m in text for m in _PAIR_MARKS):
        return "", ""
    start = _START_NAME.search(text)
    end = _END_NAME.search(text)
    return (start.group(0) if start else ""), (end.group(0) if end else "")


def _case(title: str, module: str, menu: str, steps: list[str],
          expects: list[str], prio: str, note: str = "",
          act: str = "查询", res: str = "结果") -> dict:
    """与 field_matrix 同构的用例骨架（列与格式完全一致，便于统一写盘）。

    act/res 由 `action_plan` 从本段原文推导——写死「保存」会产出点不到的
    按钮（2026-11-03 真机评估：8 个章节里「保存」出现 0 次，15/50 条用例
    因此点了不存在的【保存】）。
    """
    return {
        "用例标题": title,
        "前置条件": f"1. 已登录并进入「{module}」页。" if module else "1. 已登录。",
        "测试步骤": "\n".join(f"{i}、{s}" for i, s in enumerate(steps, 1)),
        "预期结果": "\n".join(f"{i}、{e}" for i, e in enumerate(expects, 1)),
        "优先级": prio,
        "备注": note,
        "页面菜单": menu or module,
        "模块": module,
        "测试结果": "",
        "截图": "",
    }


def _pending(name: str, question: str, module: str, menu: str,
             title_hint: str) -> dict:
    return _case(f"T-xx 待澄清：{title_hint}"[:60], module, menu,
                 [f"查看「{name}」的规则与提示文案。"],
                 [f"需产品确认：{question}"], "P2",
                 note=f"待产品确认：{question}")


def _status_is_editable(text: str, field: str) -> bool:
    """状态字段是不是**录入项**而不是筛选条件。

    判据：正文列了「查询条件：…」，而状态字段名不在那串里——说明它只能在
    表单里编辑，状态流转用例成立。没有这句清单就没证据，不产出（宁可少报）。
    """
    body = str(text or "")
    # 规格表抽不到「状态」字段时（PRD 常写成「下拉选择，可选启用/停用」），
    # 用通用词「状态」判，但要求正文真的出现这两个字，不凭 pair 反推字段名。
    name = field or ("状态" if "状态" in body else "")
    if not name:
        return False
    m = re.search(r"(?:查询条件|筛选条件|过滤条件|检索条件)[：:]\s*([^\n。；]{2,60})", body)
    return bool(m) and name not in m.group(1)


def _pick_fields(specs: list[dict], limit: int = 2) -> list[str]:
    return [str(sp.get("name") or "").strip() for sp in (specs or [])
            if str(sp.get("name") or "").strip()][:limit]


# 查询类动作词：查询组合用例只有落在「查询」这个动作上才成立。导出/查看明细
# 也是读操作，但它们不是「填条件 → 出结果集」的语义（2026-11-04：可视化章节
# 的 act 落到【查看明细】、导出章节落到【导出】，却产出了「全空查询」三条）。
_QUERY_ACT_WORDS = ("查询", "搜索", "筛选", "检索")

# ---------------------------------------------------------------- 一类：查询组合
def query_combo_cases(text: str, specs: list[dict], module: str,
                      menu: str, plan: dict | None = None) -> list[dict]:
    """有「查询条件」类信号时补三条：全空查、单条件、组合过滤。"""
    # 有「查询条件」字面，或「有查询字段规格 + 正文确实在讲查询」：真实 PRD 常直接
    # 列字段表而不写「查询条件」四个字。只认字段不认语境会把写操作页也套上查询模板。
    if not any(m in text for m in _QUERY_MARKS) and not (
            specs and any(w in text for w in _QUERY_ACT_WORDS)):
        return []
    plan = plan or {}
    act = str(plan.get("action") or "查询")
    res = str(plan.get("result") or "结果")
    # 动作必须是查询类：本段主操作是【导出】【查看明细】时没有「填条件→出结果集」
    # 的过程，照旧套模板会产出点不到【查询】的用例。
    if not any(w in act for w in _QUERY_ACT_WORDS):
        return []

    def _emit(*a, **kw):
        kw.setdefault("act", act)
        kw.setdefault("res", res)
        return _case(*a, **kw)

    fields = _pick_fields(specs, 2)
    if len(fields) >= 2:
        a, b = fields[0], fields[1]
        single_steps = [f"在「{a}」输入框输入一个已存在的值。", f"点击【{act}】。"]
        combo_steps = [f"在「{a}」输入框输入一个已存在的值。",
                       f"设置「{b}」为与该值匹配的取值。", f"点击【{act}】。"]
        combo_expects = [f"「{a}」的取值回显为所输入的值，结果区按该条件刷新。",
                         f"「{b}」的选中项回显为所设的取值。",
                         f"{res}中只出现同时满足「{a}」与「{b}」的记录。"]
        combo_note = ("口径待澄清：多条件之间是「与」还是「或」（本条按「与」校验）；"
                      "另需验证清空其中一个条件后再查询，结果集合不小于上一次")
        empty_expect = (f"点击【{act}】后{res}区刷新，页面无报错提示、无空白页。")
        note_empty = ("口径待澄清：全空查询是返回全部数据还是要求至少填一个条件"
                      "（本条只校验页面不报错，不判定业务结果）")
    else:
        a = fields[0] if fields else "任一查询条件"
        single_steps = [f"在「{a}」输入框输入一个已存在的值。", f"点击【{act}】。"]
        # 只认到一个查询字段时，组合条件的第二个条件 PRD 没点名 → 不能自造字段名，
        # 步骤沿用单条件，用一个待确认说明差异（宁可不精确也不编字段）。
        combo_steps = list(single_steps)
        combo_expects = [f"{res}中只出现同时满足两个条件的记录。",
                         "清空其中一个条件后再查询，返回的记录集合不小于上一次的结果集合。"]
        combo_note = "口径待澄清：组合查询的第二个条件未在 PRD 明确命名，多条件按「与」校验"
        empty_expect = (f"点击【{act}】后{res}区刷新，页面无报错提示、无空白页。")
        note_empty = ("口径待澄清：全空查询是返回全部数据还是要求至少填一个条件"
                      "（本条只校验页面不报错）")
    return [
        # 预期必须与步骤**逐条对应**：两步就两条，「清空」那条不能写成查询的
        # 结果（早期版本两条预期都在说第二步，第一步没有任何可判定反馈）。
        _emit("【异常】查询条件-全部为空时直接查询", module, menu,
              ["清空所有查询条件。", f"点击【{act}】。"],
              ["所有查询条件被清空，各输入框显示为空。", empty_expect], "P1",
              note=note_empty),
        _emit("【正向】查询条件-单条件精确查询", module, menu,
              single_steps,
              [f"「{a}」的取值回显为所输入的值，结果区按该条件刷新。",
               f"{res}中只出现满足「{a}」的记录，与条件不符的记录不出现。"], "P1",
              note="其余条件保持为空、未被自动填充；结果条数由数据量决定，本条不写固定条数"),
        _emit("【正向】查询条件-组合过滤", module, menu,
              combo_steps, combo_expects, "P1", note=combo_note),
    ]


# ---------------------------------------------------------------- 三类：跨字段关联
def cross_field_cases(text: str, specs: list[dict], module: str,
                      menu: str, plan: dict | None = None) -> list[dict]:
    """起止字段成对时补先后校验；写了「条件必填」句式才补联动必填。"""
    plan = plan or {}
    act = str(plan.get("action") or "查询")
    res = str(plan.get("result") or "结果")

    def _emit(*a, **kw):
        kw.setdefault("act", act)
        kw.setdefault("res", res)
        return _case(*a, **kw)

    names = [str(sp.get("name") or "") for sp in (specs or [])
             if str(sp.get("name") or "").strip()]
    start = next((n for n in names if any(w in n for w in _START_WORDS)), "")
    end = next((n for n in names if any(w in n for w in _END_WORDS)), "")
    # 字段名与正文都要有证据：只有字段名（来自别的章节）不算成对存在。
    if not (any(w in text for w in _START_WORDS)
            and any(w in text for w in _END_WORDS)):
        start = end = ""
    if not (start and end):
        # 规格表里没抽到（field_spec 只收「写了约束的字段」，起止字段往往只出现在
        # 「开始时间必须早于结束时间」这类正文句里）→ 从正文取名字。
        start, end = _pair_names(text)
    out: list[dict] = []
    if start and end:
        out += [
            _emit(f"【异常】{start}晚于{end}时被拦截", module, menu,
                  [f"在「{start}」输入晚于「{end}」的时间。", f"点击【{act}】。"],
                  [f"「{start}」晚于「{end}」的取值被拒绝。", no_effect(act, res)],
                  "P1", note=f"{start}/{end}先后校验的拦截提示文案以实测为准"),
            _emit(f"【边界】{start}与{end}为同一时刻时可保存", module, menu,
                  [f"在「{start}」输入 2026-01-01 10:00:00。",
                   f"在「{end}」输入 2026-01-01 10:00:00。", f"点击【{act}】。"],
                  ["两个输入框都接受同一时刻的时间值，无格式报错。",
                   accepted(act, res),
                   f"{res}区正常渲染，时间区间显示为同一时刻。"],
                  "P2", note=f"{start}与{end}相等是否算合法区间以实测为准"),
        ]
    m = _COND_REQ.search(text)
    if m and len(names) >= 2:
        out.append(_emit("【异常】关联必填-A 填写后 B 未填被拦截", module, menu,
                         [f"填写「{names[0]}」为任意合法值。", f"清空「{names[1]}」。",
                          f"点击【{act}】。"],
                         [f"「{names[0]}」接受输入并回显该值。",
                          f"「{names[1]}」出现必填校验提示。",
                          no_effect(act, res)],
                         "P1",
                         note=f"PRD 原文写了「{m.group(0)[:30]}」；拦截提示文案以实测为准"))
    elif m:
        # 句式有了但字段名抽不全：不猜是哪两个字段，转成待澄清问句。
        out.append(_pending("关联必填规则",
                            f"PRD 写了「{m.group(0)[:30]}」，但未给全参与联动的字段名"
                            "与拦截提示文案，请补充。", module, menu,
                            "关联必填规则字段名不全"))
    elif start and end:
        out.append(_pending(f"{start}/{end}",
                            f"「{start}」与「{end}」是否存在联动必填关系"
                            "（填一个另一个必须填）？PRD 未写明。", module, menu,
                            f"{start}/{end}联动必填规则未定义"))
    return out


# ---------------------------------------------------------------- 汇总入口
def build(text: str, specs: list[dict], module: str = "",
          menu: str = "", plan: dict | None = None) -> list[dict]:
    """一段需求 → 三类扩展用例（没信号就返回空列表）。"""
    body = str(text or "")
    plan = plan or {}
    return (query_combo_cases(body, specs, module, menu, plan)
            + status_flow_cases(body, specs, module, menu, plan)
            + cross_field_cases(body, specs, module, menu, plan))
