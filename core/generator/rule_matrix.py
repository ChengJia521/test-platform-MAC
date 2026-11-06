# -*- coding: utf-8 -*-
"""PRD 明文规则补全：失败原因枚举 / 按钮分支 / 数量上限 / 导出文件契约。

前面几层各管一段：`field_matrix` 管单字段自身约束，`matrix_ext` 管字段之间，
`special_matrix` 管功能正确之外的通用手法。**都看不到 PRD 里成段罗列的规则**：

    失败原因   「X 字段：非法 X、X 为空、X 非中文」→ 每一种原因一条
    按钮分支   「【重新上传】：返回…；【开始查询】：触发…」→ 每个按钮一条
    数量上限   「单次 ≤ 100 行」「至多 5 条同时呈现」→ N 与 N+1
    导出契约   「文件类型 csv；示例 …_20260602_1400；列表字段 a、b、c」→ 一条核全

这些是 PRD **逐字写明的**，V3.2 口径是「PRD 明确了就必须覆盖」，不属于可选项。
模型层看不全：一份需求里罗列十几种失败原因，单轮生成只会举其中两三个例子
（2026-11-06 实测：需求写了 14 种校验失败原因，产物只覆盖 2 种）。

四条纪律：①只按句式触发，抽不到就返回空，绝不补没落点的空话；②字段名/原因词/
按钮名/示例文件名一律取自本段原文，代码里不写业务名词；③步骤数必须等于预期数
（8 维 C 维硬红线）；④抽出的词只在本条用例内用，不回写规格（防跨章串台）。
"""

from __future__ import annotations

import re

__all__ = ["reason_cases", "branch_cases", "limit_cases", "export_cases", "build"]

# 表头与元信息标签：「X：…」句式里 X 落到这些词上时不是字段名，是说明标签。
_META = ("功能说明", "说明", "描述", "示例", "取值", "注意", "功能点", "场景",
         "模板字段", "文件列表字段", "列表字段", "名称结构", "校验失败原因",
         "异常明细", "功能路径", "信息更新频次", "特别注意", "关于", "基于",
         "统计", "字段校验页面", "查询结果", "跳转逻辑", "导出文件")

# 「X 字段：a、b、c」——枚举清单句式。要求顿号分隔且 ≥2 项：普通说明句不含顿号。
_ENUM_ROW = re.compile(
    r"(?P<field>[^\s：:，。；、（）()\n]{2,16}?)\s*(?:字段|项)?\s*[：:]\s*"
    r"(?P<items>[^\n；;。：:]{4,300})")

# 失败原因词根：命中即认为这项描述「不通过」而非合法取值。「之前/等于/早于/晚于」
# 是时间类字段的失败原因主力，缺了它们时间校验会整块漏掉（2026-11-06 实测）。
_FAIL_WORDS = ("非法", "为空", "非中文", "不能", "不得", "不满足", "重复",
               "已存在", "错误", "小于", "大于", "超过", "超限", "越界",
               "之前", "等于", "早于", "晚于", "<", ">", "非", "空")

# 「【按钮】：动作描述」——PRD 写跳转逻辑的句式。
_BRANCH = re.compile(
    r"【(?P<btn>[^】]{1,12})】\s*(?:[&＆]\s*【(?P<btn2>[^】]{1,12})】)?\s*[：:]\s*"
    r"(?P<desc>[^\n；;。]{6,200})")
# 描述里必须有可观察的页面响应，否则这句是操作说明而非跳转规则。
_BRANCH_VERB = ("返回", "跳转", "进入", "显示", "触发", "关闭", "打开", "下载",
                "刷新", "禁用", "置灰", "弹出", "切换", "上传", "清空", "退出")

# 数量上限：至多 / 最多 / 不超过 / 单次 ≤ / 支持开启 N 个。
_LIMIT = re.compile(
    r"(?:至多|最多(?:支持)?|不超过|支持开启|单次\s*[≤<=]\s*|上限\s*[为:：]?\s*)"
    r"\s*(?P<n>\d{1,4})\s*(?P<unit>个|条|行|项)")

# 导出文件契约三件套：类型 / 命名示例 / 列表字段。
_FILE_TYPE = re.compile(r"(?:导出)?文件类型\s*[：:]\s*(?P<t>[A-Za-z]{2,6})\s*格式?")
_FILE_EXAMPLE = re.compile(r"示例\s*[：:]\s*(?P<name>[^\n；;。]{3,70}?_\d{6,8}(?:_\d{2,4})?)")
_FILE_FIELDS = re.compile(r"文件(?:\s*标准)?(?:列表)?字段\s*[：:]\s*(?P<f>[^\n；;。]{4,240})")

# 导出类动作信号：没有这些动词，`_FILE_*` 命中的只是别人的字段清单。
_EXPORT_MARKS = ("导出", "下载")


# 序号前缀：「a.」「（1）」「1、」「--」——抽字段清单时会跟着粘进来。
_ORDINAL = re.compile(r"^(?:[a-zA-Z][.．、]|（\d+）|\(\d+\)|\d+[.．、]|-{2,}|—+)\s*")


def _clean(s: str) -> str:
    return _ORDINAL.sub("", re.sub(r"\s+", " ", str(s or "")).strip())


def _case(title: str, module: str, menu: str, steps: list[str],
          expects: list[str], prio: str, note: str = "", pre: str = "") -> dict:
    """与其它补全层同构的用例骨架（10 列必须一致，否则写盘时会错列）。"""
    return {
        "用例标题": title[:60],
        "前置条件": pre or (f"1. 已登录并进入「{module}」页。" if module else "1. 已登录。"),
        "测试步骤": "\n".join(f"{i}、{s}" for i, s in enumerate(steps, 1)),
        "预期结果": "\n".join(f"{i}、{e}" for i, e in enumerate(expects, 1)),
        "优先级": prio,
        "备注": note,
        "页面菜单": menu or module,
        "模块": module,
        "测试结果": "",
        "截图": "",
    }


def _act(plan: dict | None, default: str = "提交") -> str:
    return str((plan or {}).get("action") or default)


# ------------------------------------------------------------ 一类：失败原因
def reason_cases(text: str, module: str, menu: str,
                 plan: dict | None = None) -> list[dict]:
    """「X 字段：非法 X、X 为空」→ 每一种失败原因一条可判定用例。

    只取含失败词根的分项：同一行里若混着合法取值（「取值：蓝色、黄色」），
    那部分交给 `field_matrix` 的枚举能力，这里不重复造。
    """
    out: list[dict] = []
    seen: set[tuple[str, str]] = set()
    act = _act(plan)
    for m in _ENUM_ROW.finditer(str(text or "")):
        field = _clean(m.group("field"))
        if not field or any(w in field for w in _META):
            continue
        # 必须真的是**清单**（顿号分成 ≥2 项）。单项的「X：0<甲<乙」是取值区间映射
        # 而不是失败原因清单——放进来会产出「某枚举值校验不通过-0<甲<90」这种
        # 页面根本不存在的事（2026-11-06 实测 4 条，全是方向显示规则被误读）。
        if len(m.group("items").split("、")) < 2:
            continue
        for raw in m.group("items").split("、"):
            pity = _clean(raw)
            if not (2 <= len(pity) <= 30) or not any(w in pity for w in _FAIL_WORDS):
                continue
            key = (field, pity)
            if key in seen:
                continue
            seen.add(key)
            out.append(_case(
                f"【异常】{field}校验不通过-{pity}",
                module, menu,
                ["通过页面入口提交一份会使该字段不通过的数据。", f"点击【{act}】。"],
                ["数据被受理并开始校验，未直接抛出系统错误。",
                 f"校验结果中该项被单独列出：字段为「{field}」，原因为「{pity}」；"
                 "该条计入校验不通过条数，不计入校验通过条数，同批其他通过项不受影响。"],
                "P1",
                pre=(f"1. 已登录并进入「{module}」页。\n"
                     f"2. 已备好一份会使「{field}」触发「{pity}」的数据。"),
                note=f"原因词取自需求原文「{pity}」；原因列文案与排序以实测为准"))
    return out


# ------------------------------------------------------------ 二类：按钮分支
def branch_cases(text: str, module: str, menu: str,
                 plan: dict | None = None) -> list[dict]:
    """「【X】：返回…」→ 每个按钮一条跳转/响应用例。

    这类规则 PRD 写得最死（返回哪一页、调用什么系统弹窗），也最容易被整段漏掉：
    模型把「【重新上传】/【开始查询】/【X】&【取消】」当成 UI 描述，不产用例。
    """
    out: list[dict] = []
    seen: set[str] = set()
    for m in _BRANCH.finditer(str(text or "")):
        btn = _clean(m.group("btn"))
        btn2 = _clean(m.group("btn2") or "")
        desc = _clean(m.group("desc"))
        name = btn if not btn2 else f"{btn}】或【{btn2}"
        if not btn or btn in seen or len(desc) < 6:
            continue
        if not any(w in desc for w in _BRANCH_VERB):
            continue
        seen.add(btn)
        out.append(_case(
            f"【正向】点击【{name}】后的页面响应符合需求",
            module, menu,
            [f"点击【{name}】。"],
            [desc if len(desc) <= 120 else desc[:120] + "…（需求原文，完整描述见需求文档）"],
            "P2" if any(w in desc for w in ("返回", "关闭", "取消", "退出")) else "P1",
            note="响应描述逐字取自需求原文；页面实际落点与文案以实测为准，"
                 "只要与原文描述不符即为缺陷"))
    return out


# ------------------------------------------------------------ 三类：数量上限
def limit_cases(text: str, module: str, menu: str,
                plan: dict | None = None) -> list[dict]:
    """「单次 ≤ 100 行」「至多 5 个」→ N 被接受 / N+1 被处理，各一条。

    上限值本身是 PRD 写的硬事实，N 与 N+1 都要跑——只测超限那条等于没测边界。
    """
    body = str(text or "")
    out: list[dict] = []
    seen: set[tuple[int, str]] = set()
    act = _act(plan)
    for m in _LIMIT.finditer(body):
        n, unit = int(m.group("n")), m.group("unit")
        if n <= 0 or (n, unit) in seen:
            continue
        seen.add((n, unit))
        out.append(_case(
            f"【边界】单次操作数量上限{n}{unit}",
            module, menu,
            [f"准备含 {n} {unit}对象的操作数据。", f"点击【{act}】。",
             f"再准备含 {n + 1} {unit}对象的操作数据并点击【{act}】。"],
            [f"{n} {unit}对象被全部接受，页面无截断或丢数提示。",
             f"操作完成，处理结果数与提交的 {n} {unit}一致。",
             f"第 {n + 1} {unit}被拒绝或被截断，页面给出上限提示"
             f"（拒绝整批还是只取前 {n} {unit}，以实测为准）。"],
            "P2",
            note=(f"上限取自需求原文「{m.group(0)[:24]}」；超限是「拒绝整批」还是"
                  "「只处理前 N 条」需求未写死，两种表现都需记录实测结果")))
    return out


# ------------------------------------------------------------ 四类：导出契约
_EXPORT_BTN = re.compile(r"【(?P<btn>[^】]{1,10})】")


def _export_button(body: str) -> str:
    """导出用例要点的按钮名（PRD 叫【导出数据】就不能写【导出】，否则点不到）。

    同一段两处写法不一致时（描述列写【导出】、正文写【导出数据】）取**更长**的那个。
    """
    hits = [_clean(m.group("btn")) for m in _EXPORT_BTN.finditer(body)]
    hits = [b for b in hits if any(w in b for w in _EXPORT_MARKS)]
    return max(hits, key=len) if hits else "导出"


def export_cases(text: str, module: str, menu: str,
                 plan: dict | None = None) -> list[dict]:
    """「文件类型 / 命名示例 / 列表字段」→ 一条核全。

    导出是唯一能把页面数据变成可对账凭证的路径；只核字段名呈现（现状）证明不了
    导出的文件对不对。
    """
    body = str(text or "")
    if not any(w in body for w in _EXPORT_MARKS):
        return []
    ftype = _FILE_TYPE.search(body)
    fex = _FILE_EXAMPLE.search(body)
    ffields = _FILE_FIELDS.search(body)
    if not (ftype or fex or ffields):
        return []
    act = _export_button(body)
    t = ftype.group("t").lower() if ftype else ""
    ex = _clean(fex.group("name")) if fex else ""

    expect1 = ("页面触发文件下载，未弹出错误提示"
               + (f"；文件类型为 {t}。" if t else "。"))
    expect2 = (f"文件名称与需求示例「{ex}」同构：数量位与日期时间戳位按实际取值替换，"
               "分隔符与字段顺序不变。" if ex
               else "文件名称结构以实测为准（需求未给示例）。")
    # 一段需求里常有**多份**导出文件（同一入口按配置导两份、或主数据/明细各一份），
    # 每份的列清单不同。只写第一组等于默认其余几份的列不用核——评审必然追问，
    # 所以把本段所有列清单都摊进同一条预期（步骤仍是「核对表头」这一件事）。
    groups = [_clean(m.group("f")) for m in _FILE_FIELDS.finditer(body)]
    expect3 = ("文件表头列依次为：" + "；另一份文件为：".join(groups) + "。"
               if groups else "文件表头列与页面列表可见列一致（需求未给列清单）。")
    n_extra = max(0, len(groups) - 1)
    return [_case(
        "【正向】导出文件的类型/命名/列与需求一致",
        module, menu,
        ["点击【{}】。".format(act), "打开下载得到的文件，核对文件名称。",
         "核对文件表头的列与顺序。"],
        [expect1, expect2, expect3],
        "P1",
        note=("需求原文写明了文件类型/命名结构/列清单，三者缺一即为缺陷；"
              + (f"本章另有 {n_extra} 组文件字段规则（不同导出入口），需同法逐组核对；"
                 if n_extra else "")
              + "导出为异步任务时，需先在任务列表等到「处理完成」再取文件"))]


# ------------------------------------------------------------ 汇总入口
def build(text: str, module: str = "", menu: str = "",
          plan: dict | None = None) -> list[dict]:
    """一段需求 → 四类明文规则用例（没信号就返回空列表）。"""
    body = str(text or "")
    return (reason_cases(body, module, menu, plan)
            + branch_cases(body, module, menu, plan)
            + limit_cases(body, module, menu, plan)
            + export_cases(body, module, menu, plan))


# ------------------------------------------------------------ 批量挂载
def supplement(requirement: str, cases: list[dict]) -> tuple[list[dict], dict]:
    """在已有用例上补明文规则：按章节匹配模块，标题去重（与其它补全层同口径）。"""
    from collections import Counter

    from core.generator import field_matrix as _fm
    from core.generator import sections as _sec
    from core.generator.action_plan import action_plan

    names = [n for n, _ in Counter(
        str(c.get("模块") or "").strip() for c in cases
        if str(c.get("模块") or "").strip()).most_common()]
    titles = {_fm._key(c.get("模块"), c.get("用例标题"))
              for c in cases}
    menus = {str(c.get("模块") or "").strip(): str(c.get("页面菜单") or "").strip()
             for c in cases}
    added: list[dict] = []
    hits = {"sections": 0, "added": 0}
    for title, body in _fm._scope_sections(requirement):
        module = (_fm._match_module(title, names) or _sec.short_title(title)
                  or _fm._by_body(body, names) or (names[0] if names else "功能规则"))
        menu = menus.get(module, module)
        rows = build(body, module, menu, action_plan(body))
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
