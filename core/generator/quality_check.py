"""Deterministic quality checks, run before a case batch is saved.

These are the rules from skills/testcase-quality-gate §5 that used to live only
in the benchmark script — a prompt can ask for steps in "1. 2. 3." form and for
judgable expectations, but only code can enforce it. Soft-fail: the page shows
what to fix, nothing is blocked (the reviewer already approved each row).

T-xx 待澄清 rows are exempt: their expected result is "需产品确认：…" by design.
"""

from __future__ import annotations

import re

# 与写盘前自愈模块共用同一把尺子：门禁报的形态必须恰好是修复层认的形态，
# 否则「修好了却还报」或「没修却报绿」会同时出现。
from core.generator.case_shape import fragment_positions, lines  # noqa: E402
# 悬空断言（E5）与 case_validity.V10 共用同一把 _DANGLE 尺子：生成/自检环节
# 就拦下，不让「记录状态变为」这类半成品进交付稿（而非只靠事后判定器报）。
from core.generator.case_validity import _DANGLE, _LAND, _lines, _strip_tail  # noqa: E402

# 预期结果里出现即判模糊——不可判定，执行人无法说 PASS 还是 FAIL。
# 与 core/ui/step_vocabulary._VAGUE 同一批词（那边管步骤、这边管预期），
# 两侧不一致时模型会把模糊词从步骤挪进预期来绕闸。
# 「成功 / 正确」**不在**这张表里：它们是可判定的操作结果词（2026-11-04 与
# case_validity 统一口径）。「上传成功」带不到值时就是诚实的最低判据；真正
# 的垃圾预期（整句没有任何可观测落点）由下面的落点检查兜住——同一把尺子，
# 不允许两处判据各说各话。
_QUOTED = re.compile(r"「[^」]*」|【[^】]*】")

VAGUE_WORDS = (
    # 状态/展示类「正常」家族（覆盖词序颠倒：正常显示 / 显示正常）
    "正常显示", "显示正常", "界面正常", "功能正常", "页面正常", "表现正常",
    "运行正常", "状态正常", "处理正常", "流程正常", "响应正常", "正常返回",
    "正常工作", "正常跳转", "一切正常", "正常",
    # 其他不可判定词
    "合理展示", "合理", "适当", "流畅", "友好提示", "符合预期",
    "无误", "无明显异常", "无明显错误",
)
STEP_NUM = re.compile(r"^\s*\d+[.、)）]")
T_TITLE = re.compile(r"^T-\d+")
MIN_EXPECT_LEN = 20
# testcase-standard §3.2/§3.5：优先级口径统一为 P0/P1/P2，
# 旧的「高/中/低」属于脏数据，导入后无法统计。
PRIORITIES = ("P0", "P1", "P2")

# 每条规则返回 (编号, 说明)。数量大时页面按编号聚合提示。
RULES = {
    "E1": "预期结果为空",
    "E2": "预期结果疑似模糊（含「正常显示/合理展示/适当/流畅」等），不可判定",
    "E3": "预期结果过短（<20 字），大概率缺少可观察的断言",
    "S1": "测试步骤为空",
    "S2": "测试步骤未用「1. 2. 3.」编号",
    "S3": "测试步骤与预期结果的编号条数不等（无法逐条判 PASS/FAIL）",
    "E4": "预期含残缺编号句（只剩「页面展示」这类引导词，没有可观测宾语）",
    "E5": "预期含悬空断言（变更动词后缺目标态/宾语，无法判 PASS/FAIL）",
    "T1": "用例标题为空",
    "T2": "T-xx 编号与同批其他用例重复",
    "P3": "优先级不在 P0/P1/P2 之内（testcase-standard §3.2）",
}


def check_case(case: dict) -> dict[str, str]:
    """Return {rule_id: detail} for one case. Empty dict = clean."""
    issues: dict[str, str] = {}
    title = str(case.get("用例标题", "")).strip()
    steps = case.get("测试步骤", "")
    if isinstance(steps, list):
        steps = "\n".join(str(x) for x in steps)
    steps = str(steps).strip()
    expected = str(case.get("预期结果", "")).strip()

    if T_TITLE.match(title):
        return issues  # 待澄清占位：预期本来就是「需产品确认」，不做常规校验

    if not title:
        issues["T1"] = "标题为空"
    if not expected:
        issues["E1"] = "预期为空"
    else:
        ls = _lines(expected)
        if any(w in _QUOTED.sub("", expected) for w in VAGUE_WORDS):
            issues["E2"] = "含模糊词"
        else:
            # 落点检查与 case_validity（V1-V10）同一把尺子：整条预期里
            # 一句能被眼睛核到的东西都没有，才判「缺可观察断言」。
            if ls and not any(_LAND.search(ln) for ln in ls):
                issues["E2"] = "无可观察断言"
        if len(expected) < MIN_EXPECT_LEN and not any(_LAND.search(ln) for ln in ls):
            issues["E3"] = f"仅 {len(expected)} 字且无可观测量"
        frag = fragment_positions(expected)
        if frag:
            issues["E4"] = f"第{frag[0]}句只剩引导词"
        # E5 悬空断言：预期句以「变更动词+为/至」收尾却无目标态/宾语
        # （如「记录状态变为」）。与 case_validity.V10 共用 _DANGLE 这一把尺子，
        # 生成/自检环节就拦下，不让半成品进交付稿。
        if any(_DANGLE.search(_strip_tail(ln)) for ln in ls):
            issues["E5"] = "预期含悬空断言（变更动词后缺目标态/宾语，无法判 PASS/FAIL）"
    if not steps:
        issues["S1"] = "步骤为空"
    elif not any(STEP_NUM.match(ln) for ln in steps.split("\n")):
        issues["S2"] = "未编号"
    if steps and expected:
        s_num = sum(1 for ln in lines(steps) if STEP_NUM.match(ln))
        e_num = sum(1 for ln in lines(expected) if STEP_NUM.match(ln))
        if s_num and e_num and s_num != e_num:
            issues["S3"] = f"步骤{s_num}条/预期{e_num}条"

    # 只有填了才校验：模板里没有优先级列时不误报。
    priority = str(case.get("优先级", "")).strip()
    if priority and priority not in PRIORITIES:
        issues["P3"] = f"当前值「{priority}」"

    return issues


def check_batch(cases: list[dict]) -> dict:
    """Check a whole batch. Returns a summary for the save page."""
    flagged: list[dict] = []
    by_rule: dict[str, int] = {}
    seen_t: dict[tuple, int] = {}   # (模块, T-xx) -> 首次出现的行号
    for i, case in enumerate(cases):
        issues = check_case(case)
        # prompt 要求 T-xx 全批不重复，模型不守约时这里兜底提示。
        m = T_TITLE.match(str(case.get("用例标题", "")))
        if m:
            no = str(case["用例标题"]).split()[0].split("：")[0].split(":")[0]
            # T-xx 是模块内的待澄清编号（F 维也是按模块判重）：跨模块同号
            # （各部门各自的 T-01）不该算重复，2026-12-02 全量稿因此误报 80 条。
            key = (str(case.get("模块") or ""), no)
            if key in seen_t:
                issues.setdefault("T2", f"编号重复（与第{seen_t[key]+1}条）")
            else:
                seen_t[key] = i
        if issues:
            flagged.append({"idx": i, "title": str(case.get("用例标题", f"#{i+1}")),
                            "issues": issues})
            for r in issues:
                by_rule[r] = by_rule.get(r, 0) + 1
    return {
        "total": len(cases),
        "clean": len(cases) - len(flagged),
        "flagged": flagged,
        "by_rule": by_rule,
        "pass": not flagged,
    }
