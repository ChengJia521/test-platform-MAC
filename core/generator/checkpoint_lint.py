r"""V3.2 检查点三问硬闸判据（C1 标题场景 / C2 预期可判定 / C3 步骤预期对应）。

挡的是「看着像用例、其实任何实现都能过」的空壳——这是"用例不能直接拿来测"的
头号来源。判据出处（不在本模块发明判据，同步自 scripts/v32_lint.py:24-105）：

  - C1 `data/standards/v32_export/references/checkpoint_format.md` 标题要求：
       标题须带触发条件/结果，不是名词短语拼接；且不超 40 字
  - C2 `checkpoint_format.md` 具体化表 + `test_point_validation.md` §1/§4 三问：
       预期须有可判定物（数值 / 字面文案 / 状态变化），只有模糊词不算断言
  - C3 `delivery_standard.md` §6 test_steps 结构：步骤与预期条数一一对应

`step6_validator.py` 只查 9 条固定句式，对任何实现都为真的句子无感；这里按句子
结构判，补那一层。`step6_validator.py` 在交付链跑，本模块在**生成落盘前**跑。

只读、纯函数、不依赖任何项目数据；core 不反向依赖 scripts（scripts 不是包），
故判据在此留一份。V3.2 规范稳定，两处正则需同步的风险低。
"""
from __future__ import annotations

import re

# ---- C2 可判定物：出现任一即认为「预期有具体物」 -------------------------
_NUM = re.compile(r"\d")
_QUOTED = re.compile(r"「[^」]{1,60}」")
_STATE = re.compile(
    r"选中|置灰|禁用|不可点|可见|不显示|不出现|隐藏|跳转|关闭|退出|为空|空白"
    r"|不发起|不写入|不刷新|不重复|保持不变|只生成|仅展示|计数|条数|数量|项数|列数"
    r"|等于|大于|小于|≥|≤|一致|递增|递减|不增加"
    # 可观察的界面事件：弹出/提示/返回这类是能判 PASS/FAIL 的结果，别误判成空壳。
    # 注意不收「展示」——「页面正常展示」正是要拦的典型。
    r"|弹出|弹窗|提示|显示|返回|加载|刷新|消失|清空|出现|登录|退出登录")

# ---- C2 无断言短语：V3.2 quick-judge 表点名的「对任何实现都为真」句式 --------
# 只列确切短语，不收「正常」这种单字词——「页面正常打开」有可观察事件，
# 而「正常展示/操作成功」才是判不出对错的空壳（放宽的取舍：兜底交给
# case_validity V3/V10 与 G11 E7/E9，本闸只挡最典型的那一类）。
_VAGUE = re.compile(
    r"系统支持|支持|输入合法数据|操作成功|正常展示|正常使用|符合预期|符合要求"
    r"|如预期|无误|合理|适当|友好|良好")

# ---- C1 标题：触发条件或结果导向 -----------------------------------------
_SCENE = re.compile(
    r"时|后|前|为空|空值|超|超过|低于|上限|下限|非法|不|被|拒绝|拦截|置灰|禁"
    r"|切换|点击|输入|提交|进入|返回|导出|上传|下载|查询|加载|刷新|连续|重复"
    r"|默认|仅|只|分别|依次|一致|为空时|过期|越权|未登录")
_PURE_NOUN_DASH = re.compile(r"^[^，。；]{1,20}[-—－][^，。；]{1,20}$")

_SPLIT_STEP = re.compile(r"^\s*(?:\d+[、.．)]|[（(]\d+[)）])\s*", re.M)
_TODO = re.compile(r"待确认|待澄清|以实测为准|口径待澄清|需产品确认")


def _lines(text: str) -> list[str]:
    return [x.strip() for x in str(text or "").splitlines() if x.strip()]


def check_one(case: dict) -> list[dict]:
    """单条用例 → 问题列表。问题带 id/rule/why/text，可直接回报给模型返修。"""
    out: list[dict] = []
    title = str(case.get("用例标题") or "").strip()
    # 必须先剥掉「1、」行号再判：否则行号里的数字会被 _NUM 当成可判定物，
    # 让「页面正常展示」这类空壳断言永远漏网（v32_lint.py 原实现即此陷阱）。
    steps = [s for x in _lines(case.get("测试步骤")) if (s := _SPLIT_STEP.sub("", x))]
    expects = [s for x in _lines(case.get("预期结果")) if (s := _SPLIT_STEP.sub("", x))]
    # 生成落盘前还没有用例编号，用标题兜底，保证拦截清单能定位到具体条目。
    cid = str(case.get("用例编号") or title or "?")[:60]

    body = re.sub(r"^【[^】]*】", "", title).strip()
    if _PURE_NOUN_DASH.match(body) and not _SCENE.search(body):
        out.append({"id": cid, "rule": "C1", "why": "标题是名词短语拼接，无触发条件/结果",
                    "text": title})
    if len(body) > 40:
        out.append({"id": cid, "rule": "C1", "why": f"标题 {len(body)} 字超 40 字上限",
                    "text": title})

    if case.get("来源") != "md" and steps and expects and len(steps) != len(expects):
        out.append({"id": cid, "rule": "C3",
                    "why": f"步骤 {len(steps)} 条 / 预期 {len(expects)} 条不一一对应",
                    "text": title})

    for e in expects:
        if _TODO.search(e):
            continue  # §5 待澄清占位，合规
        concrete = bool(_NUM.search(e) or _QUOTED.search(e) or _STATE.search(e))
        # 只挡「对任何实现都为真」的模糊句式；一个既无模糊词、又无状态词的
        # 普通句（如「列表返回数据」）是可判的，别一棍子打死。
        if not concrete and _VAGUE.search(e):
            out.append({"id": cid, "rule": "C2", "why": "预期只有模糊表述，无具体值/状态",
                        "text": e[:70]})
    return out


def gate(cases: list[dict]) -> dict | None:
    """生成期硬闸：C1/C2/C3 任一不过 → 返回不落盘的 write_cases 返回体；全过 → None。

    返回体沿用 write_cases 的协议（ok / 自查.阻断），模型能按既有返修循环改，
    用户也能在报告里看到「拦了哪几条」——不静默删（docs/collab/win-side.md:793）。
    """
    r = check_batch(cases)
    if not r["issues"]:
        return None
    lines = [f"V3.2 检查点三问未过：{len(r['bad_cases'])}/{r['total']} 条被拦，未落盘。"]
    for i in r["issues"][:8]:
        lines.append(f"  [{i['rule']}] {i['id']}：{i['why']}")
    if len(r["issues"]) > 8:
        lines.append(f"  …另有 {len(r['issues']) - 8} 条，共 {len(r['issues'])} 个问题")
    lines.append("请只改上面点到的条目，用 write_cases(mode=\"update\") 重新提交；"
                 "标题要有触发条件/结果，预期给具体值或状态，步骤与预期条数对齐。")
    return {"ok": False, "error": "\n".join(lines),
            "自查": {"pass": False, "阻断": lines,
                     "拦截数": len(r["bad_cases"]), "明细": r["issues"]}}


def check_batch(cases: list[dict]) -> dict:
    """整批 → 汇总；`issues` 非空即不许落盘，《拦截清单》直接取自 issues。"""
    issues: list[dict] = []
    bad: set[str] = set()
    for c in cases:
        got = check_one(c)
        issues.extend(got)
        if got:
            bad.add(str(c.get("用例编号") or c.get("用例标题") or "?")[:60])
    by_rule: dict[str, int] = {}
    for i in issues:
        by_rule[i["rule"]] = by_rule.get(i["rule"], 0) + 1
    return {"total": len(cases), "clean": len(cases) - len(bad),
            "bad_cases": sorted(bad), "issues": issues, "by_rule": by_rule}
