"""用例归一化与规范校验：把模型产出的任意形状收成标准 10 列并判合规。

从 spec.py 拆出来的原因：别名补位 + 标题前缀 + 模块归属 + 8 条规范规则
本身就有 170 多行，和写出逻辑放一起会顶破单文件 300 行红线。

这里只做「内存里的整形与判定」，不碰文件系统、不碰 openpyxl；
写出/读回/格式转换在 `spec_io`，对外统一由 `spec` 门面暴露。
"""

from __future__ import annotations

import re

from core.agents.case_agent.spec_def import (ID_COL, MAX_TITLE_LEN,
                                             MODULE_KEY, PRIORITIES,
                                             REQUIRED_COLS, RUNTIME_COLS,
                                             STANDARD_COLS, TITLE_PREFIXES,
                                             _STEP_LINE)

# ------------------------------------------------------------- 归一化
# 列名近义/英文别名：模型偶尔会把列名写成 title / steps / expected / priority，
# 早先 normalize 只认中文列名，这些用例会变成「整行空白」落进「未分类」sheet——
# 看着 88 条、实际只有 58 条有内容（2026-10-31 真实端到端实测丢了 30 条）。
# 通用兜底：认得的别名补到标准列（只在标准列为空时补，不覆盖已有值）。
_COL_ALIASES = {
    "用例标题": ("title", "case_title", "casetitle", "name", "summary",
                 "用例名称", "标题"),
    "前置条件": ("precondition", "pre_condition", "preconditions", "given",
                 "前提条件", "前置"),
    "测试步骤": ("steps", "step", "test_steps", "procedure", "actions",
                 "操作步骤", "步骤"),
    "预期结果": ("expected", "expect", "expected_result", "expectedresult",
                 "then", "assertion", "预期", "期望结果"),
    "优先级": ("priority", "pri", "severity", "level"),
    "备注": ("remark", "remarks", "note", "notes", "comment", "comments", "说明"),
    "页面菜单": ("page_menu", "pagemenu", "menu", "page", "path", "菜单", "页面"),
    MODULE_KEY: ("module", "module_name", "modulename", "功能模块", "所属模块"),
}
_ALIAS_TO_COL = {a: col for col, alist in _COL_ALIASES.items() for a in alist}

# 模型有时把场景类型单独放 type 字段、标题里不带【】前缀；这里补回前缀，
# 否则整批会被 T3（前缀非法）判成不合法。值认中英文。
_TYPE_KEYS = ("type", "case_type", "casetype", "场景类型", "类型")
_TYPE_NORM = {"正向": "正向", "正常": "正向", "positive": "正向", "normal": "正向",
              "happy": "正向",
              "异常": "异常", "负向": "异常", "negative": "异常", "error": "异常",
              "abnormal": "异常",
              "边界": "边界", "boundary": "边界", "edge": "边界", "bound": "边界"}
_HAS_PREFIX = re.compile(r"^\s*【(正向|异常|边界)】")


def _fill_aliases(case: dict) -> None:
    """把别名键的值补进标准列（原地，只在标准列为空时补）。"""
    for key, val in list(case.items()):
        col = _ALIAS_TO_COL.get(str(key).strip().lower()) \
            or _ALIAS_TO_COL.get(str(key).strip())
        if not col or col == key:
            continue
        if str(case.get(col) or "").strip():
            continue
        if str(val or "").strip():
            case[col] = val


def _ensure_prefix(title: str, case: dict) -> str:
    """标题缺【正向/异常/边界】时，用 type 字段补；补不上就原样返回（交给 T3 拦）。"""
    text = str(title or "").strip()
    if not text or _HAS_PREFIX.match(text):
        return text
    for key in _TYPE_KEYS:
        raw = str(case.get(key) or "").strip().strip("【】[]《》 ")
        if not raw:
            continue
        kind = _TYPE_NORM.get(raw) or _TYPE_NORM.get(raw.lower())
        if kind:
            return f"【{kind}】{text}"
    return text


def normalize(cases: list[dict]) -> list[dict]:
    """裁剪到标准 10 列；用例编号清空（系统列）、运行时两列强制留空。

    req_id 是溯源附加列：有就保留，没有不补，老批次行为不变。
    """
    out = []
    for raw_case in cases:
        # 非 dict（模型偶尔塞个 None / 字符串进来）按空条目处理，和 {} 走同一条路，
        # 后面 is_blank 会把它挡在交付文件之外。
        case = dict(raw_case) if isinstance(raw_case, dict) else {}
        _fill_aliases(case)
        row = {}
        for col in STANDARD_COLS:
            if col == ID_COL:
                # 编号由 write_workbook 按模块生成，模型给的一律作废，
                # 免得它编出重号/跳号。
                row[col] = ""
                continue
            v = case.get(col, "")
            if isinstance(v, list):
                v = "\n".join(str(x) for x in v)
            row[col] = "" if col in RUNTIME_COLS else str(v or "").strip()
        row["用例标题"] = _ensure_prefix(row["用例标题"], case)
        module = str(case.get(MODULE_KEY, "") or "").strip()
        if module:
            row[MODULE_KEY] = module
        rid = str(case.get("req_id", "") or "").strip()
        if rid:
            row["req_id"] = rid
        out.append(row)
    return out


def is_blank(case: dict) -> bool:
    """整行没有内容（标题为空）——这种行写出去执行不了，只会在 sheet 里留空白。"""
    return not str((case or {}).get("用例标题") or "").strip()


def sheet_name(module: str) -> str:
    """§3.1 sheet 名清洗：「、」转「-」、剔非法字符、长度 ≤31。"""
    name = str(module or "").strip() or "未分类"
    name = name.replace("、", "-")
    for ch in '\\/?*[]:':
        name = name.replace(ch, "")
    return (name.strip() or "未分类")[:31]


def group_by_module(cases: list[dict]) -> dict[str, list[dict]]:
    """按模块分组；模块缺失时退回页面菜单，都没有则进「未分类」。"""
    groups: dict[str, list[dict]] = {}
    for case in cases:
        key = sheet_name(case.get(MODULE_KEY) or case.get("页面菜单"))
        groups.setdefault(key, []).append(case)
    return groups


# ------------------------------------------------------------- 规范校验
def spec_issues(case: dict) -> dict[str, str]:
    """按 testcase-standard 校验单条用例，返回 {规则码: 说明}。"""
    issues: dict[str, str] = {}

    # 用例编号是系统列，只校验模型该出的 9 列。
    missing = [c for c in REQUIRED_COLS if c not in case]
    if missing:
        issues["C1"] = f"缺少列：{'、'.join(missing)}"

    title = str(case.get("用例标题", "")).strip()
    # 「T-xx 待澄清：…」是问题占位不是用例，前缀与长度规范对它不适用
    # （否则每条占位都会凭空产生两条规范违规，把质量统计带偏）。
    placeholder = title.startswith("T-") and "待澄清" in title
    if not title.startswith(TITLE_PREFIXES) and not placeholder:
        issues["T3"] = f"标题前缀必须是【正向】/【异常】/【边界】，实际：{title[:12]}"
    if len(title) > MAX_TITLE_LEN and not placeholder:
        issues["T4"] = f"标题 {len(title)} 字，超过 {MAX_TITLE_LEN} 字"

    priority = str(case.get("优先级", "")).strip()
    if priority not in PRIORITIES:
        issues["P3"] = f"优先级只能是 P0/P1/P2，实际：{priority or '空'}"

    steps = [ln for ln in str(case.get("测试步骤", "")).splitlines()
             if _STEP_LINE.match(ln)]
    if not steps:
        issues["S3"] = "测试步骤未按「1、」编号"
    expected = [ln for ln in str(case.get("预期结果", "")).splitlines()
                if _STEP_LINE.match(ln)]
    if steps and expected and len(steps) != len(expected):
        issues["E4"] = f"步骤 {len(steps)} 步，预期 {len(expected)} 条，未一一对应"

    filled = [c for c in RUNTIME_COLS if str(case.get(c, "")).strip()]
    if filled:
        issues["R1"] = f"生成阶段应留空：{'、'.join(filled)}"

    if not (str(case.get(MODULE_KEY, "")).strip()
            or str(case.get("页面菜单", "")).strip()):
        issues["M1"] = "缺少模块或页面菜单，无法归入 sheet"
    return issues


def spec_check(cases: list[dict]) -> dict:
    """整批规范校验，返回与 check_batch 同构的汇总。"""
    flagged: list[dict] = []
    by_rule: dict[str, int] = {}
    for i, case in enumerate(cases):
        issues = spec_issues(case)
        if not issues:
            continue
        flagged.append({"idx": i,
                        "title": str(case.get("用例标题", f"#{i + 1}")),
                        "issues": issues})
        for r in issues:
            by_rule[r] = by_rule.get(r, 0) + 1
    return {"pass": not flagged, "total": len(cases),
            "clean": len(cases) - len(flagged), "by_rule": by_rule,
            "flagged": flagged}
