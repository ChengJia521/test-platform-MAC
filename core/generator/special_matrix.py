# -*- coding: utf-8 -*-
"""专项测试补全（special-testing）：PRD 一提到就必然要测、模型又最容易漏的四类。

与 `matrix_ext` 的三类扩展是同一层：都在 `field_matrix` 的「单字段约束」之上，
补「功能正确之外」的缺口。区别是这里补的是**专项手法**，不是字段组合：

    安全专项   文本输入接受什么样的内容（脚本片段/引号是否被原样存回）
    幂等专项   写操作被点两次会发生什么（重复提交）
    边界专项   查询无结果时列表区的空态（0 条 ≠ 报错）
    性能专项   只搬运 PRD 写明的指标，PRD 没写就一条也不造

四条纪律（与 matrix_ext 完全一致）：
1. **只按 PRD 明文信号触发**：没有输入字段/没有写操作/没有列表/没有指标，
   对应那一类返回空——绝不凭空发明功能或指标。
2. **不替产品拍板**：提示文案、是否允许重复提交、空态样式，PRD 没写就
   `【待确认】` + 备注说清缺什么，由 sheets 统一编号进待澄清清单。
3. 只用通用词（输入框/保存/查询/列表/响应时间），**不出现业务名词与项目名**。
4. 步骤必须是「一句一动作」的白名单句式（沿用 matrix_ext 已在用的写法），
   否则平台自己补的用例反而顶高 G5 残留，UI 脚本落地只能留 TODO。
"""

from __future__ import annotations

import re

from core.generator.act_kind import accepted, is_write
from core.generator.action_plan import action_plan, buttons

# 写操作信号：出现这些动作词才认为这段 PRD 有「落库」路径。
_WRITE_MARKS = ("保存", "提交", "新增", "添加", "编辑", "修改", "录入", "导入",
                "上传", "确认")
# 列表/结果区信号：没有它就不谈「空态」与「分页」。
_LIST_MARKS = ("列表", "结果集", "查询结果", "表格", "记录", "分页", "每页")
# 性能指标信号：数字 + 单位/口径，或明确写了响应时间/并发。
_PERF_HINT = ("响应时间", "响应时长", "耗时", "并发", "吞吐", "加载时间")
_PERF_VALUE = re.compile(
    r"(?:不超过|不大于|小于|少于|大于|不低于|至少|最多)\s*\d+(?:\.\d+)?\s*"
    r"(?:秒|s|ms|毫秒|分钟|条|个|次|人|并发)")
# 时间类字段名（不做「特殊字符」用例：它们走的是日期控件不是文本框）。
_TIME_SUFFIX = ("时间", "日期", "时刻", "年月日")
# 章节标题/模块名里不算内容的分隔符（编号、斜杠、括号、空格）。
_TITLE_NOISE = re.compile(r"[\s\d.．、/／\-—_:：()（）【】「」]+")

_PERM_HINT = "权限|越权|未授权|无权|角色".split("|")
_DEP_HINT = "依赖|前序|必须先|需先|前置流程|前置条件".split("|")
_IDEM_HINT = "幂等|重复提交|重复点击|防重|只写入一次|不重复".split("|")

__all__ = ["build", "security_cases", "idempotent_cases",
           "empty_state_cases", "perf_cases", "permission_cases",
           "dependency_cases", "requirement_scenarios", "scenario_counts",
           "scenario_row", "supplement", "supplement_dual"]


def _case(title: str, module: str, menu: str, steps: list[str],
          expects: list[str], prio: str, note: str = "", pre: str = "",
          act: str = "查询", res: str = "结果") -> dict:
    """与 field_matrix/matrix_ext 同构的用例骨架（列与格式必须一致）。

    act/res 由 `action_plan` 从本段原文推导——写死「保存」会产出点不到的
    按钮（2026-11-03 真机评估：8 个章节里「保存」出现 0 次）。

    pre 用于「填表」这类不进步骤的动作：前置条件不参与步骤白名单校验，
    把准备工作放这里比硬塞一句「填写所有必填项」更合规（那句会被判一句两动作）。
    """
    return {
        "用例标题": title,
        "前置条件": pre or (f"1. 已登录并进入「{module}」页。"
                            if module else "1. 已登录。"),
        "测试步骤": "\n".join(f"{i}、{s}" for i, s in enumerate(steps, 1)),
        "预期结果": "\n".join(f"{i}、{e}" for i, e in enumerate(expects, 1)),
        "优先级": prio,
        "备注": note,
        "页面菜单": menu or module,
        "模块": module,
        "测试结果": "",
        "截图": "",
    }


# 只有「自由文本」字段才谈得上「输入脚本片段会不会被执行」。数字/日期/枚举/
# 纯字母数字类字段有自己的格式校验，给它们写安全用例会跟边界用例直接打架：
# 实测同一份交付里「超时时长输入非数字被拦截」（边界）与「超时时长
# 输入脚本片段被原样接受」（安全）并列，执行人无法判断哪条是对的（2026-11-06）。
_NUMERIC_CATS = ("nonneg", "date", "enum", "alnum")


def _text_fields(specs: list[dict], limit: int = 1) -> list[str]:
    """可接受自由文本的字段名（时间/日期类字段走控件，排除）。"""
    out = []
    for sp in specs or []:
        name = str(sp.get("name") or "").strip()
        cats = tuple(sp.get("cats") or ())
        if not name or name.endswith(_TIME_SUFFIX):
            continue
        if any(c in cats for c in _NUMERIC_CATS):
            continue
        out.append(name)
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------- 一类：安全
def security_cases(text: str, specs: list[dict], module: str,
                   menu: str, plan: dict | None = None) -> list[dict]:
    """有文本输入 + 有写操作 → 补「脚本片段被原样当文本处理」一条。

    只测「存回去还是不是原文」这个可判定的事实，不去断言越权/加密——
    那些是 PRD 明确写了才有的口径，没写就由 A/S 维度追问。
    """
    body = str(text or "")
    if not any(m in body for m in _WRITE_MARKS):
        return []
    fields = _text_fields(specs)
    if not fields:
        return []
    f = fields[0]
    plan = plan or {}
    act = str(plan.get("action") or "查询")
    res = str(plan.get("result") or "结果")
    return [_case("【异常】安全-输入脚本片段按原文处理", module, menu,
                  [f"在「{f}」输入框输入含尖括号与双引号的脚本片段。",
                   f"点击【{act}】。"],
                  [f"「{f}」输入框接受该输入，框内内容与所输入的字符完全一致（未被提前过滤）。",
                   f"{res}中该字段显示为原样文本，页面不弹出脚本执行结果，"
                   "重新进入详情后内容与输入完全一致（未被截断或转义丢失）。"],
                  "P1",
                  note="特殊字符的存储与展示口径以实测为准；页面不得执行输入中的脚本")]


# ---------------------------------------------------------------- 二类：幂等
def idempotent_cases(text: str, specs: list[dict], module: str,
                     menu: str, plan: dict | None = None) -> list[dict]:
    """有写操作 → 补「连续两次提交只落一条」一条。"""
    body = str(text or "")
    if not any(m in body for m in _WRITE_MARKS):
        return []
    plan = plan or {}
    act = str(plan.get("action") or "查询")
    res = str(plan.get("result") or "结果")
    # 幂等只在写路径上成立。act 落到查询就去掉这条：查询是读操作，点两次不会
    # 「新增一条记录」（2026-11-04 真机产物 UI-036 实证：查询成功，结果新增
    # 一条记录 —— 页面根本不存在这件事）。
    if not is_write(act):
        return []
    pre = ("1. 已登录并进入「%s」页。\n2. 表单必填项已按合法值填写完毕。" % module
           if module else "1. 已登录。\n2. 表单必填项已按合法值填写完毕。")
    return [_case("【异常】幂等-连续两次提交不重复写入", module, menu,
                  [f"点击【{act}】。", f"连续两次点击【{act}】。"],
                  [accepted(act, res),
                   f"列表仍只有一条记录，未产生重复数据（重复点击的拦截方式："
                   f"按钮置灰/后端去重，以实测为准）。"],
                  "P1",
                  note="防重机制（按钮置灰/后端去重/允许重复）与提示文案以实测为准",
                  pre=pre)]


# ---------------------------------------------------------------- 三类：空态
def empty_state_cases(text: str, specs: list[dict], module: str,
                      menu: str, plan: dict | None = None) -> list[dict]:
    """有列表/结果区 + 有查询条件 → 补「查不到时的空态」一条。

    与 matrix_ext 的「全部条件为空」不同：那条测默认结果集，这条测 0 命中。
    """
    body = str(text or "")
    if not any(m in body for m in _LIST_MARKS):
        return []
    plan = plan or {}
    act = str(plan.get("action") or "查询")
    res = str(plan.get("result") or "结果")
    fields = _text_fields(specs)
    f = fields[0] if fields else ""
    step1 = f"在「{f}」输入框输入一个不存在的值。" if f else "输入一个不存在的查询条件值。"
    return [_case("【边界】查询结果为空时展示空态", module, menu,
                  [step1, "点击【查询】。"],
                  [f"{res}区不显示任何数据行，分页控件显示总数为 0。",
                   "页面不报错，不出现错误提示或异常堆栈。"],
                  "P1",
                  note="空态提示文案与是否保留表头以实测为准")]


# ---------------------------------------------------------------- 四类：性能
def perf_cases(text: str, specs: list[dict], module: str,
               menu: str, plan: dict | None = None) -> list[dict]:
    """PRD 写明指标 → 搬运原文成一条性能用例；没写指标返回空（交给维度追问）。"""
    body = str(text or "")
    hit = _PERF_VALUE.search(body)
    if not hit:
        return []
    plan = plan or {}
    act = str(plan.get("action") or "查询")
    res = str(plan.get("result") or "结果")
    quota = hit.group(0)
    return [_case("【正向】性能-操作耗时符合 PRD 指标", module, menu,
                  ["进入该功能页面。", "点击【查询】。"],
                  [f"从点击到结果渲染完成，耗时{quota}（PRD 原文口径）。",
                   f"{res}中数据完整渲染，与功能用例的结果一致。"],
                  "P2",
                  note=(f"指标取自 PRD 原文「{quota}」；测试环境与生产环境差异需在报告中注明，"
                        "实测值以执行记录为准"))]


# ---------------------------------------------------------------- 权限/依赖
# 这些按钮不是「受限操作项」：点它们不产生业务数据，列进权限矩阵只会多出噪声。
_NON_OP_BUTTONS = ("查询", "搜索", "重置", "返回", "取消", "关闭", "刷新",
                   "导出", "下载", "导出数据")


def _restricted_ops(body: str, act: str) -> list[str]:
    """本段列出的受限操作项（去重保序）；正文没列按钮时退回本段主操作。"""
    ops = [b for b in buttons(body) if b not in _NON_OP_BUTTONS]
    return list(dict.fromkeys(ops)) or [act]


def permission_cases(text: str, specs: list[dict], module: str,
                     menu: str, plan: dict | None = None) -> list[dict]:
    """PRD 明确写权限/角色要求 → 补无权限、越权被拒场景一条。"""
    body = str(text or "")
    if not any(s in body for s in _PERM_HINT):
        return []
    plan = plan or {}
    act = str(plan.get("action") or action_plan(body).get("action") or "")
    if not act:
        return []
    return [_case(f"【异常】权限-无「{op}」权限时禁止执行", module, menu,
                  ["使用无该操作权限的账号登录系统。", f"点击【{op}】。"],
                  [f"「{op}」被拒绝并提示无权限（具体文案以实测为准）。",
                   "本次操作未产生任何数据变更。"],
                  "P1", note="权限矩阵以 PRD 为准；受限角色与提示文案以实测为准",
                  pre="1. 已登录并进入对应功能页。\n2. 已准备无该操作权限的账号。")
            for op in _restricted_ops(body, act)]


def dependency_cases(text: str, specs: list[dict], module: str,
                     menu: str, plan: dict | None = None) -> list[dict]:
    """PRD 明确写前置依赖 → 补依赖未满足时的阻断场景一条。"""
    body = str(text or "")
    if not any(s in body for s in _DEP_HINT):
        return []
    plan = plan or {}
    act = str(plan.get("action") or action_plan(body).get("action") or "")
    if not act:
        return []
    return [_case("【异常】依赖-前置条件未满足时不可执行", module, menu,
                  ["在依赖的前置数据或前序流程尚未完成时进入功能页。",
                   f"点击【{act}】。"],
                  ["系统阻止该操作并提示需先完成前置条件（具体文案以实测为准）。",
                   "未生成或变更任何数据。"],
                  "P1", note="依赖关系取自 PRD；提示文案与阻断方式以实测为准",
                  pre="1. 已登录并进入对应功能页。\n2. 前置数据或前序流程尚未完成。")]


# ---------------------------------------------------------------- 汇总入口
def build(text: str, specs: list[dict], module: str = "",
          menu: str = "", plan: dict | None = None) -> list[dict]:
    """一段需求 → 六类专项用例（每类没信号就返回空列表）。"""
    body = str(text or "")
    plan = plan or {}
    return (security_cases(body, specs, module, menu, plan)
            + idempotent_cases(body, specs, module, menu, plan)
            + empty_state_cases(body, specs, module, menu, plan)
            + perf_cases(body, specs, module, menu, plan)
            + permission_cases(body, specs, module, menu, plan)
            + dependency_cases(body, specs, module, menu, plan))


# ---------------------------------------------------------------- 批量挂载
_FIELD_IN_STEP = re.compile(r"在「([^」]{1,20})」输入框")


def _fields_from_cases(cases: list[dict], module: str) -> list[dict]:
    """从已生成用例的步骤里回收字段名（「在「X」输入框输入…」）。

    为什么需要：field_spec.extract 只收**写了约束**的字段，PRD 里「填写名称与说明」
    这种白描不会进 specs。但字段名本来就存在于文档与已产用例里，从这里取既真实
    又不重复造；取不到就没有安全/空态用例（宁可不补，也不编字段名）。
    """
    out: list[str] = []
    for c in cases or []:
        if module and str(c.get("模块") or "").strip() not in ("", module):
            continue
        for name in _FIELD_IN_STEP.findall(str(c.get("测试步骤") or "")):
            if name not in out and not name.endswith(_TIME_SUFFIX):
                out.append(name)
    return [{"name": n} for n in out]


def supplement(requirement: str, cases: list[dict],
               strict_modules: bool = False) -> tuple[list[dict], dict]:
    """在已有用例上补专项用例：按章节匹配模块，标题去重（与 field_matrix 同口径）。

    为什么复用 field_matrix 的章节切分与模块匹配：同一个需求文档的「一模块一
    sheet」口径只能有一处实现，两处各切一次必然漂移（模块名对不上就落到两个 sheet）。

    strict_modules：全文输入时只处理标题逐字含已有模块名的章节（不靠相似度），
    避免给「没有对应用例」的基线章节凭空补一批造成覆盖虚高。
    """
    from collections import Counter
    from core.generator import field_matrix as _fm
    from core.generator import sections as _sec

    names = [n for n, _ in Counter(
        str(c.get("模块") or "").strip() for c in cases
        if str(c.get("模块") or "").strip()).most_common()]
    # 去重键必须带模块：「查询结果为空时展示空态」在每个模块都是独立用例，
    # 按标题全局去重会让除第一个模块以外的 7 个模块一条都补不出来（实测空态 1 条）。
    titles = {_fm._key(c.get("模块"), c.get("用例标题"))
              for c in cases}
    menus = {str(c.get("模块") or "").strip(): str(c.get("页面菜单") or "").strip()
             for c in cases}
    added: list[dict] = []
    hits = {"sections": 0, "added": 0}
    for title, body in _fm._scope_sections(requirement):
        # 动作从本段原文推导后传下去：补出来的权限/依赖/幂等用例必须点这一
        # 段真正存在的按钮，不能默认【查询】（2026-11-03 真机评估同类问题）。
        plan = action_plan(f"{title}\n{body}")
        if strict_modules:
            # 标题必须逐字含已有模块名：_match_module 在单模块项目会直接短路
            # （任何标题都算命中），全文版靠它就会给无关章节凭空补用例。
            t = _TITLE_NOISE.sub("", title)
            module = next((n for n in sorted(names, key=len, reverse=True)
                           if _TITLE_NOISE.sub("", n)
                           and _TITLE_NOISE.sub("", n) in t), "")
            if not module:
                continue
        else:
            module = (_fm._match_module(title, names) or _sec.short_title(title)
                      or _fm._by_body(body, names)
                      or (names[0] if names else "专项测试"))
        menu = menus.get(module, module)
        # 先放 PRD 抽出的规格（带 cats），再补从用例步骤里回收的字段名：同一个
        # 字段名只认前者——后者没有 cats，「超时时长」这类数字字段会以「自由
        # 文本」的身份二次混进来（2026-11-06）。
        specs = _fm.extract(body, [])
        seen = {str(s.get("name") or "") for s in specs}
        specs += [s for s in _fields_from_cases(cases, module)
                  if str(s.get("name") or "") not in seen]
        rows = build(f"{title}\n{body}", specs, module, menu, plan)
        if rows:
            hits["sections"] += 1
        for c in rows:
            key = _fm._key(module, c["用例标题"])
            if key in titles:
                continue
            titles.add(key)
            added.append(c)
    hits["added"] = len(added)
    return added, hits


def requirement_scenarios(requirement: str) -> dict[str, bool]:
    body = str(requirement or "")
    return {"权限": any(s in body for s in _PERM_HINT),
            "依赖": any(s in body for s in _DEP_HINT),
            "幂等": any(s in body for s in _IDEM_HINT)}


# 权限覆盖的证据：预期结果里有明确的拒绝断言，才算「测过拒绝」。
# 前置条件只写「受限账号」说明准备了账号，没断言任何拒绝行为，不算覆盖
# （2026-12-15 复现：正向用例仅前置写受限账号就被计为权限覆盖）。
_PERM_DENY_EXPECT = re.compile(
    r"无权|越权|拒绝|拦截|禁止|权限不足|无此权限|不允许|403|"
    r"不显示|隐藏|置灰|不可用|不可操作")
_PERM_STEP_CTX = re.compile(
    r"无「[^」]{1,20}」权限|无该操作权限|无权限账号|受限账号|越权|无权限")
_PERM_TITLE = re.compile(r"权限|越权|无权")
_OP_CLICK = re.compile(r"点击【([^】]{1,20})】")
_OP_DENY = re.compile(r"无「([^」]{1,20})」权限")


def permission_basis(case: dict) -> str:
    """这条用例凭什么算权限覆盖；不算返回空串（统计可解释，不只给数字）。"""
    title = str(case.get("用例标题") or "")
    steps = str(case.get("测试步骤") or "")
    hit = _PERM_DENY_EXPECT.search(str(case.get("预期结果") or ""))
    if not hit:
        return ""
    if not (_PERM_TITLE.search(title) or _PERM_STEP_CTX.search(steps)):
        return ""
    return f"预期拒绝断言「{hit.group(0)}」+ 标题/步骤权限语境"


def permission_ops(cases: list[dict]) -> dict[str, set[str]]:
    """操作项 → 已覆盖的维度（反=拒绝断言 / 正=正常可用）。

    正反两面都有，该操作的权限维度才算完整；只补了拒绝场景时，正向可用仍缺。
    """
    out: dict[str, set[str]] = {}
    for c in cases or []:
        text = " ".join(str(c.get(k) or "") for k in
                        "用例标题 测试步骤 预期结果".split())
        ops = set(_OP_DENY.findall(text)) or set(_OP_CLICK.findall(text))
        side = "反" if permission_basis(c) else "正"
        for op in ops:
            out.setdefault(op, set()).add(side)
    return out


def scenario_counts(cases: list[dict]) -> dict[str, int]:
    out = {"权限": 0, "依赖": 0, "幂等": 0}
    for c in cases or []:
        title = str(c.get("用例标题") or "")
        text = " ".join(str(c.get(k) or "") for k in
                        "用例标题 前置条件 测试步骤 预期结果".split())
        if permission_basis(c):
            out["权限"] += 1
        if "依赖" in title or re.search(r"依赖|前置条件未|前置流程未|前序未|未满足", text):
            out["依赖"] += 1
        if (any(k in title for k in "幂等|重复提交|重复点击".split("|"))
                or re.search(r"幂等|重复提交|重复点击|连续两次", text)):
            out["幂等"] += 1
    return out


def scenario_row(cases: list[dict], requirement: str) -> tuple[str, str]:
    need = [k for k, v in requirement_scenarios(requirement).items() if v]
    if not need:
        return ("权限/依赖/幂等场景覆盖", "未触发（PRD 未声明权限/依赖/幂等要求）")
    got = scenario_counts(cases)
    miss = [k for k in need if not got.get(k)]
    text = ("PRD 要求 " + "、".join(need) + "；已生成 "
            + "、".join(f"{k}{got.get(k, 0)}条" for k in need))
    if miss:
        text += "；缺口：" + "、".join(f"{k}场景 0 条" for k in miss)
    else:
        # 权限维度按操作项看正反两面：只有拒绝场景时正向可用仍是缺口。
        half = ([op for op, sides in permission_ops(cases).items() if len(sides) < 2]
                if "权限" in need else [])
        text += ("；权限维度未完整：" + "、".join(half[:3]) + "（缺正向或反向）"
                 if half else "；无缺口")
    return ("权限/依赖/幂等场景覆盖", text)


def supplement_dual(full_text: str, change_text: str,
                     cases: list[dict]) -> tuple[list[dict], dict]:
    """双文档：变更段 + 全文合并（全文只认已有模块）；单文档沿用原行为。"""
    if full_text == change_text:
        return supplement(full_text, cases)
    first, s1 = supplement(change_text, cases)
    second, s2 = supplement(full_text, cases + first, strict_modules=True)
    return first + second, {"sections": s1["sections"] + s2["sections"],
                            "added": len(first) + len(second)}
