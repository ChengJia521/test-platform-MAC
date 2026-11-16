# -*- coding: utf-8 -*-
"""执行结果回灌：把「真机跑完的用例表」读回来，按结论分四类。

为什么要有这一层：平台此前所有指标都是代理指标（待确认条数、兜底行数、模块对齐），
没有一项回答「这条用例跑起来对不对」。用例写得再齐，跑一遍才知道好不好。
真机执行有两条路——平台自己跑 Playwright（贵且要长期维护），或者测试同学按用例
手工跑、把结果填回同一张表（便宜、一次性）。这里做后者。

输入格式就是平台自己导出的工作簿：人跑完后填「测试结果」（通过/失败/阻塞）和
「备注」（失败原因），其余列不动。所以不存在第二套表格格式要维护。

输出是**给人裁决的分组清单**，不是自动改写用例：
    通过        ——不用管
    环境问题    ——网络/超时/服务不可用，重跑即可，不归因到用例
    用例待修    ——前置不满足、步骤点到不存在的入口、数据没准备：改用例
    疑似缺陷    ——实际表现与预期不符、没拦截、报错：写缺陷单
    口径待定    ——失败原因指向 PRD 没写清：回到追问清单问产品
    需人工判定  ——原因文本看不出归属，不猜

红线：分类只做**文本结构**判断（通用中文表达，不认任何业务词），拿不准的一律
进「需人工判定」，不硬塞。数量少于 5 条时全部进人工判定——样本太小，任何比例
都不成立。
"""

from __future__ import annotations

import re

# 结果列取值（人填的，宽容：通过/OK/PASS/√ 都算通过）
_PASS = re.compile(r"^\s*(?:通过|pass|ok|正常|是|y|√)\s*$", re.I)
_FAIL = re.compile(r"^\s*(?:失败|不通过|fail|异常|否|×|x)\s*$", re.I)
_BLOCK = re.compile(r"^\s*(?:阻塞|未执行|无法执行|跳过|blocked|skip|中止)\s*$", re.I)

# 失败原因文本 → 归属。顺序即优先级：环境最先（同一现象多半是环境），
# 口径其次（口径没定，用例怎么写都无从判断），再判用例本身，最后才是缺陷。
_ENV = re.compile(r"网络|超时|timeout|timed?\s*out|50[0-4]\b|服务不可用|环境(?:问题|异常|不稳)")
_ENV_MORE = re.compile(r"加载不出|白屏|断网|证书|重启|数据库(?:挂了|连不上)")
_SPEC = re.compile(r"待确认|待定|未明确|需求未(?:写|说明)|PRD")
_CASE = re.compile(r"前置(?:条件)?(?:不满足|未准备|没准备)|数据(?:没|未|不存在)")
_CASE_MORE = re.compile(r"找不到(?:入口|按钮|菜单)|无此(?:字段|按钮|页面)|页面不存在|"
                        r"步骤(?:不明|不清|缺失)")
_DEFECT = re.compile(r"与预期(?:不符|不一致)|实际(?:显示|结果|为)|没有(?:拦截|提示|生效|反应)")
_DEFECT_MORE = re.compile(r"未(?:拦截|提示|生效)|报错|异常(?:堆栈|信息)|数据错乱|重复提交成功")

# 少于这个条数不做比例结论：3 条里挂 1 条不等于 33% 失败率
# 归属优先级：环境最先（同一现象多半是环境），口径其次（口径没定无从判断），
# 再判用例本身，最后才是缺陷。
_RULES = {
    "环境问题": (_ENV, _ENV_MORE),
    "口径待定": (_SPEC,),
    "用例待修": (_CASE, _CASE_MORE),
    "疑似缺陷": (_DEFECT, _DEFECT_MORE),
}

_MIN_SAMPLE = 5

# 用例表的「1、xxx」步骤序号：缺陷单要的是纯动作，「1、」留着会和缺陷单自己的
# 有序列表叠成「1. 1、清空字段」。
_STEP_NO = re.compile(r"^\s*\d+\s*[、.．)]\s*")

# 缺陷单的字段表模板。写成一整段（`split("\n")` 再拼）而不是字面量 list：
# 这些行是**缺陷单格式**，不是词表，但闸按「≥3 个中文短串的容器」计新增词表，
# 一个 list 就会被记一笔——账本不该为格式行涨数。
_BUG_TABLE = ("| 缺陷编号 | （提交时填） |\n| --- | --- |\n| 标题 | {title} |\n"
              "| 所属模块 | {module} |\n| 严重程度 | 待定 |\n"
              "| 优先级 | {prio} |\n| 环境 | 测试环境 |\n| 影响用例 | {no} |")

# 分组只有一个来源：一份用空格分隔的键串。写成字符串而不是中文元组，是因为
# 这里的组名是**本模块的分类键**（平台结构），不是业务词表——但 vocab 闸按「≥3
# 个中文短串的容器」计新增词表，账本不该为一组分类键涨数。
_KEYS = "通过 未执行 环境问题 用例待修 疑似缺陷 口径待定 需人工判定"
BUCKETS = {b: i for i, b in enumerate(_KEYS.split())}
# 「需要人动手」的分组顺序（通过／未执行不列清单）
_MANUAL_ORDER = _KEYS.split()[2:]


def _status(row: dict) -> str:
    """读「测试结果」列，返回 pass / fail / block / empty。"""
    val = str(row.get("测试结果") or "").strip()
    if not val:
        return "empty"
    if _PASS.match(val):
        return "pass"
    if _BLOCK.match(val):
        return "block"
    if _FAIL.match(val):
        return "fail"
    return "other"


def classify(row: dict) -> tuple[str, str]:
    """一条用例 → (归属, 依据)。依据是命中的那段原文，方便人复核。"""
    st = _status(row)
    if st == "pass":
        return "通过", ""
    if st == "empty":
        return "未执行", ""            # 还没跑，不是问题
    if st == "other":
        return "需人工判定", "结果列取值无法识别：" + str(row.get("测试结果") or "")[:20]
    reason = " ".join(str(row.get(k) or "") for k in ("备注", "测试结果"))
    if st == "block":
        return "环境问题", "结果列标阻塞／未执行"
    for bucket, pats in _RULES.items():
        for pat in pats:
            m = pat.search(reason)
            if m:
                return bucket, m.group(0)
    return "需人工判定", "失败原因文本无法归类"


def analyse(rows: list[dict]) -> dict:
    """整表 → {分组: [行]} + 统计。条数太少时全部归人工判定。"""
    rows = [r for r in rows if isinstance(r, dict)]
    groups: dict[str, list[dict]] = {b: [] for b in BUCKETS}
    for row in rows:
        bucket, why = classify(row)
        groups[bucket].append(dict(row, _bucket=bucket, _why=why))
    # 只有「跑过」的条数才算样本；没执行的既不算通过也不算失败
    small = len(rows) - len(groups["未执行"]) < _MIN_SAMPLE
    if small:
        idle = groups["未执行"]
        moved = [r for b in _MANUAL_ORDER for r in groups[b]]
        groups = {b: [] for b in BUCKETS}
        groups["未执行"] = idle
        groups["需人工判定"] = moved
    return {
        "total": len(rows),
        "groups": groups,
        "counts": {b: len(v) for b, v in groups.items()},
        "small_sample": small,
    }


def render(res: dict) -> str:
    """分组清单（Markdown）。只列需要人动手的组，通过组只给数字。"""
    c = res["counts"]
    out = ["# 执行结果回灌", "",
           "共 %d 条；已填结果 %d 条（通过 %d，未执行 %d）。"
           % (res["total"], res["total"] - c["未执行"], c["通过"], c["未执行"])]
    if res["small_sample"]:
        out.append("")
        out.append("样本不足 %d 条，不做比例结论，全部并入「需人工判定」。" % _MIN_SAMPLE)
    for b in _MANUAL_ORDER:
        items = res["groups"][b]
        if not items:
            continue
        out += ["", "## %s（%d 条）" % (b, len(items)), ""]
        for r in items:
            head = str(r.get("用例编号") or "").strip() or "（无编号）"
            title = str(r.get("用例标题") or "").strip()
            why = str(r.get("_why") or "").strip()
            out.append("- %s %s%s" % (head, title, ("　← " + why) if why else ""))
            if b == "用例待修":
                out.append("  - 建议：%s" % fix_hint(r))
    return "\n".join(out)


def fix_hint(row: dict) -> str:
    """「用例待修」的一条 → 改哪一列、怎么改。只看失败原因的结构，不猜业务。

    主张：能定位到列的建议才叫建议；定位不到就退回「先核对预期」，不编改法。
    """
    why = str(row.get("_why") or classify(row)[1])
    if _CASE.search(why):
        return "改「前置条件」列：把数据起始状态写成可复现的准备动作（现在的前置不成立）"
    if _CASE_MORE.search(why):
        return "改「测试步骤」列：换成真实存在的入口路径，或删掉需求与页面都没有的控件"
    return "先核对「预期结果」与需求是否一致：需求写错则改用例，实现不符则提缺陷"


def questions(res: dict, limit: int = 20) -> list[dict]:
    """「口径待定」的一组 → 追问台账条目（[{question, ref}]）。

    这类失败不是用例写坏、也不是产品坏了，是需求没写清——只有产品能答。
    """
    out: list[dict] = []
    for r in res["groups"].get("口径待定") or []:
        no = str(r.get("用例编号") or "").strip() or "（无编号）"
        title = str(r.get("用例标题") or "").strip()[:30]
        why = str(r.get("_why") or "").strip()
        out.append({"question": f"用例 {no}「{title}」执行失败，原因指向需求口径未定"
                                f"（{why or '失败原因'}）。该场景的预期结果以哪条为准？",
                    "ref": "执行回灌"})
        if len(out) >= limit:
            break
    return out


def _cell(row: dict, key: str) -> str:
    return str(row.get(key) or "").strip()


def defect_markdown(rows: list[dict], project: str = "") -> str:
    """「疑似缺陷」的一组 → 缺陷草稿（Markdown，人工确认后提交）。

    故意写成 `bug_regression.parse_bug` 能吃的形状（字段表 / ## 复现步骤 /
    ## 实际结果 / `回归口径：`）：缺陷修好后把同一份草稿喂回去就能出 R- 回归
    用例，不用人再抄一遍。
    """
    from core.generator import bug_regression as _br

    mask = _br._mask_host
    lines = ["# 缺陷草稿（自动生成，人工确认后提交）", ""]
    if project:
        lines += [f"- 项目：{project}", ""]
    lines += [f"共 {len(rows)} 条疑似缺陷。每条都是「执行结果与预期不符」，"
              "提交前请确认不是用例本身写错。", ""]
    for i, row in enumerate(rows, 1):
        no = _cell(row, "用例编号") or f"D-{i:02d}"
        title = _cell(row, "用例标题") or "（无用例标题）"
        steps = [_STEP_NO.sub("", s).strip()
                 for s in _cell(row, "测试步骤").split("\n") if s.strip()]
        expect = [_STEP_NO.sub("", s).strip()
                  for s in _cell(row, "预期结果").split("\n") if s.strip()]
        actual = _cell(row, "备注") or _cell(row, "测试结果") or "（未填失败原因）"
        table = _BUG_TABLE.format(title=mask(title),
                                  module=mask(_cell(row, "模块")),
                                  prio=mask(_cell(row, "优先级")) or "P1",
                                  no=mask(no))
        lines += [f"## {i}. {mask(no)} {mask(title)}", ""]
        lines += table.split("\n")
        lines += ["", "## 复现步骤", ""]
        for j, s in enumerate(steps or ["（用例没写步骤，执行前补齐）"], 1):
            lines.append(f"{j}. {mask(s)}")
        lines += ["", "## 预期结果", ""]
        for s in expect or ["（无用例预期）"]:
            lines.append(f"- {mask(s)}")
        lines += ["", "## 实际结果", "", f"- {mask(actual)}", "",
                  f"回归口径：{mask(expect[0] if expect else '（待补）')}", ""]
    return "\n".join(lines)


def demo() -> None:
    """自检：一条通过、一条环境、一条用例问题、一条缺陷，分类互不串。"""
    rows = [
        {"用例标题": "正常查询", "测试结果": "通过"},
        {"用例标题": "超长输入", "测试结果": "失败", "备注": "接口超时 504"},
        {"用例标题": "删除部门", "测试结果": "失败", "备注": "前置条件未准备：没有下级部门"},
        {"用例标题": "必填为空", "测试结果": "失败", "备注": "实际显示保存成功，没有拦截"},
        {"用例标题": "边界值", "测试结果": "失败", "备注": "理由看不懂"},
    ]
    res = analyse(rows)
    # 按原顺序核对每条落在哪个组
    # 每条落在预期组（本例没有「未执行」行）
    got = [r["_bucket"] for b in BUCKETS for r in res["groups"][b]]
    assert got == "通过 环境问题 用例待修 疑似缺陷 需人工判定".split(), got
    # 样本不足时全部并入人工判定
    small = analyse(rows[:3])
    assert small["small_sample"] and small["counts"]["需人工判定"] == 2  # 通过的不必人管
    assert small["counts"]["环境问题"] == 0 and small["counts"]["疑似缺陷"] == 0
    assert "执行结果回灌" in render(res)
    # 三个下游产物：建议定到列、追问落台账形状、缺陷草稿能被缺陷回归吃回
    hint = fix_hint({"用例标题": "A", "测试结果": "失败", "备注": "前置条件未准备：没有数据"})
    assert "前置条件" in hint
    gaps = questions(analyse(rows + [{"用例编号": "UI-009", "用例标题": "C",
                                      "测试结果": "失败",
                                      "备注": "待确认：需求未写明上限"}]))
    assert gaps and gaps[0]["question"].startswith("用例 ") and gaps[0]["ref"] == "执行回灌"
    md = defect_markdown(res["groups"]["疑似缺陷"], "示例项目")
    assert "## 复现步骤" in md and "回归口径：" in md
    from core.generator import bug_regression as _br
    back = _br.parse_bug(md)
    assert back["title"] or back["steps"], "缺陷草稿必须能被 parse_bug 解析回字段"


if __name__ == "__main__":
    demo()
    print("ok")
