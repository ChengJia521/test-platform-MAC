# -*- coding: utf-8 -*-
"""缺陷单 → 回归用例（R-）：把修过的 bug 变成永久留在用例库里的回归资产。

解决的口子：bug 修复后该场景没有用例守着，下次发版烂回去没人知道。这里只做
**生成**这一段：≤3 条 R- 用例进现有审核/并入流程。

## 三条纪律（2026-11-05 按实测重写，原版产出的用例一条都不能用）

· **口径没定的一条都不生成，主案也一样**。原实现只挡「症状案」，主案照旧产出，
  于是把缺陷单里**已被推翻**的回归口径当预期抄进用例——真实事故：「入口补上后，
  #87/#88 应能走通…」写进预期，带内部编号、未来时态、不可判定，实测 2 条
  V1-V9 全不成立。连「修复后怎么算对」都悬着的单子，写什么都是臆测。
· **产出一条不落过 V1-V9 才放行**，过不了转追问（`case_validity.judge` 同一个
  判据，不另造尺子）。宁少报不误报——凑数的回归用例比没有更糟，评委会当成已覆盖。
· **只写缺陷单点名的内容**，不跑八维矩阵、不补通用场景、不猜新文案。

通用性：解析只认缺陷单的**结构**（字段表 / ## 复现步骤 / ## 实际结果 /
`回归口径：` / `修订后的定性：` / 对照组行），不认任何业务词。
"""

from __future__ import annotations

import re

from core.generator import case_validity
from core.generator import pre_cond

MAX_CASES = 3

_FIELD = re.compile(r"^\|\s*(缺陷编号|标题|所属模块|严重程度|优先级|状态|环境"
                    r"|影响用例|指纹)\s*\|\s*(.+?)\s*\|?\s*$", re.M)
_STEP = re.compile(r"^\s*(\d+)[\.、]\s*(.+?)\s*$", re.M)
_VERDICT = re.compile(r"回归口径[:：]\s*(.+?)(?:\n|$)")
_REVISED = re.compile(r"修订后的定性[:：]\s*[`#]*\s*(.+?)(?:[`」\n]|$)")
_CONTRAST = re.compile(r"对照组?[:：]\s*(.+?)(?:\n(?![\s\-｜*])|$)", re.S)
_SECTION = re.compile(r"^## (.+)$", re.M)
_PENDING = ("待确认", "待产品", "口径不一致")

# 抄录痕迹：探针 json 引用、内部用例编号、markdown 加粗、粘贴来的英文尾巴。
# 这些进用例就是噪音——评审看到 `probe_stage7b.json#single.body` 只会问「这什么」。
_TECH = re.compile(r"`[^`]*`")
_NUMREF = re.compile(r"[#＃]\s*\d+(?:\s*[/、]\s*[#＃]?\d+)*")
_EMPTY_PAREN = re.compile(r"[（(]\s*[）)]")
# 缺陷单里的内网地址不进用例（交付物不该带环境标识）；账号名保留——那是前置
# 四要素之一，执行人得知道用哪个账号。
_HOST = re.compile(r"https?://(?:[\w.-]+|\d{1,3}(?:\.\d{1,3}){3})(?::\d+)?/?")
# DOM 结构词是取证产物，不是操作步骤的一部分（「甲页签」table）。
_DOM = re.compile(r"\b(?:table|list|div|span|button|input|tr|td|ul|li)\b", re.I)
# 前提从句：「入口补上后」「修复后」描述的是开发动作，不是断言——留着预期就成了
# 「修好了就好了」的空话。
_PREMISE = re.compile(r"^[^，。；]{0,20}?(?:补上|修复|改好|加上|新增|上线)[后之][，,]?")
# 引号里的按钮/文案按原文引用是合法形态，只剥引号判可判定性，不删内容。
_QUOTE = re.compile(r"[「」『』\"“”]")


def _clean(text: str) -> str:
    """去掉抄录痕迹；保留引号内原文（那是需求口径，删了就没出处）。"""
    s = _TECH.sub("", str(text or "")).replace("**", "").replace("__", "")
    s = _NUMREF.sub("", s)
    s = _EMPTY_PAREN.sub("", s)
    s = _DOM.sub("", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip(" 　").strip("，、；;。")


def _unquote(s: str) -> str:
    """只剥「包裹整段」或「开头/结尾孤立」的引号。

    句中的「已保存」是文案原文，剥掉右引号就把可判定性毁了——原版用一次性
    strip 剥引号，实测把「…提示「已保存」」削成「…提示「已保存」的左半句。
    """
    s = str(s or "").strip(" ，、；。")
    for op, cl in (("「", "」"), ("『", "』"), ("“", "”")):
        # 「孤立」指这一侧有引号而另一侧整段都没有——那是箭头切分切出来的半句。
        # 句尾的「已保存」是成对文案，绝不能动（动了可判定性就没了）。
        if s.startswith(op) and s.count(cl) == 0:
            s = s[1:].strip(" ，、；。")
        elif s.endswith(cl) and s.count(op) == 0:
            s = s[:-1].strip(" ，、；。")
        elif s.startswith(op) and s.endswith(cl) and s.count(op) == 1:
            s = s[1:-1].strip(" ，、；。")
    return s


def _mask_host(text: str) -> str:
    """内网/测试地址 → 「测试环境」：环境标识不进交付物（账号名保留）。"""
    return _HOST.sub("测试环境", str(text or ""))


def parse_bug(text: str) -> dict:
    """缺陷单 markdown → 结构化字段（缺项留空串，不报错）。"""
    s = str(text or "")
    fields = {m.group(1): m.group(2).strip().strip("`") for m in _FIELD.finditer(s)}
    sections: dict[str, str] = {}
    heads = list(_SECTION.finditer(s))
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(s)
        sections[h.group(1).strip()] = s[h.end():end]
    steps: list[str] = []
    symptom = ""
    for name, body in sections.items():
        if "复现" in name and not steps:
            steps = [m.group(2) for m in _STEP.finditer(body)]
        if name.startswith("实际结果") and not symptom:
            m = re.search(r"^\s*[-*]\s+(.+?)$", body, re.M)
            symptom = m.group(1).strip() if m else ""
    verdict = _VERDICT.search(s)
    revised = _REVISED.search(s)
    contrast = _CONTRAST.search(s)
    return {"id": fields.get("缺陷编号", ""), "title": fields.get("标题", ""),
            "module": fields.get("所属模块", ""), "prio": fields.get("优先级", ""),
            "status": fields.get("状态", ""), "env": fields.get("环境", ""),
            "steps": steps,
            "verdict": verdict.group(1).strip() if verdict else "",
            "revised": revised.group(1).strip() if revised else "",
            "symptom": symptom,
            "contrast": (contrast.group(1).strip().replace("\n", " ")
                         if contrast else "")}


def _flow(verdict: str) -> tuple[str, str]:
    """回归口径 → (动作句, 断言句)。

    口径常写成箭头流「详情页点击导出 → 结果页出现任务 → 处理完成」：
    首段是动作、末段是断言的落点，比整句塞进预期可判定得多。不是流就把整句
    当断言（前提从句先剥掉）。
    """
    s = _clean(verdict)
    s = _PREMISE.sub("", s).strip(" ，、；。")
    s = re.sub(r"^应能(?:走通|通过|实现)?", "", s).strip(" ，、；。")
    parts = [_unquote(_clean(p)) for p in s.split("→")]
    parts = [p for p in parts if p]
    if not parts:
        return "", ""
    if len(parts) < 2:
        return "", parts[0]
    # 中间段是过程现象、末段是终态：合成一句断言时，末段按原文加「」引用——
    # 状态/文案本来就该引用原文（需求口径的原样呈现），比裸写「数据处理完成」
    # 更可判定，也不给产品口径添字。
    mid = "，".join(parts[1:-1])
    last = parts[-1]
    if len(last) <= 10 and not re.search(r"点击|打开|进入|查询|输入|选择", last):
        last = f"状态为「{last}」"
    return parts[0], "，".join(x for x in (mid, last) if x)


def _judgeable(expect: str) -> bool:
    """预期能不能被判定（借 case_validity 的落点/模糊词/内部态三条）。

    只查这几条是因为前置与步骤结构自己保证——判据不复制，尺子只有一把。
    """
    probe = {"用例标题": "【正向】探针｜判定", "测试步骤": "1、点击【查询】",
             "预期结果": f"1、{expect}", "前置条件": "1. 账号 2. 数据 3. 环境 4. 入口"}
    return not set(case_validity.judge(probe)) & {"V3", "V4", "V5"}


def _path(steps: list[str]) -> str:
    """复现步骤的前段并成一句可执行路径（原实现只留最后一步，换人执行不了）。"""
    segs = [_clean(t).rstrip("；。") for t in steps]
    segs = [s for s in segs if s]
    return "，".join(segs)


def _pre(module: str, menu: str, project: str) -> str:
    """前置四要素走项目统一出口（账号/数据/环境/入口），缺的由待澄清去问。"""
    old = pre_cond.current_project()
    try:
        if project:
            pre_cond.set_project(project)
        return _mask_host(pre_cond.build(module, menu))
    finally:
        pre_cond.set_project(old or "")


def build_cases(bug_md: str, project: str = "") -> tuple[list[dict], list[dict]]:
    """缺陷单 → (R- 回归用例, 追问项)。口径没定/构造不出可判定预期时只出追问。"""
    b = parse_bug(bug_md)
    if not b["steps"] or not b["id"]:
        return [], [{"question": f"缺陷单缺「复现步骤」或缺缺陷编号，生成不了回归"
                     f"用例（{b['id'] or '未具名单据'}），补齐后重试。",
                     "ref": "缺陷回归"}]
    mod = b["module"].strip() or "回归"
    menu = mod.split("-")[0].strip() or "回归"
    core = mod.split("-")[-1].strip() or b["id"]
    prio = b["prio"] if b["prio"] in ("P0", "P1", "P2") else "P1"
    asks: list[dict] = []

    # ① 口径悬着：一条都不生成。原版只挡症状案，主案照抄被推翻的结论。
    if any(w in b["status"] + b["revised"] for w in _PENDING):
        return [], [{"question": f"缺陷 {b['id']}「{core[:20]}」口径待确认"
                     f"（{(b['revised'] or b['status'])[:60]}）：修复后以哪个层级/"
                     "文案判定为已修好？确认后走补充生成。", "ref": "缺陷回归"}]

    # ② 回归口径必需：没它就没有验收句，不造。
    if not b["verdict"]:
        return [], [{"question": f"缺陷 {b['id']}「{core[:20]}」没写「回归口径：」，"
                     "修复后以什么现象判定不再复现？", "ref": "缺陷回归"}]

    action, assert_ = _flow(b["verdict"])
    if not assert_ or not _judgeable(assert_):
        # 口径不能直接当断言（模糊/内部态/无落点）→ 追问，不硬编。
        return [], [{"question": f"缺陷 {b['id']} 的回归口径「{_clean(b['verdict'])[:60]}」"
                     "无法直接判定，修复后应该看到什么具体现象？",
                     "ref": "缺陷回归"}]

    pre = _pre(mod, menu, project)
    # 口径是箭头流时，首段就是回归动作，用它替掉复现时的最后一步观察动作；
    # 口径是单句时没有独立动作可替，全部复现步骤都留在路径里（否则用例走到
    # 「打开页面」就断了，换人执行不下去）。
    if action:
        path_ = _path(b["steps"][:-1]) if len(b["steps"]) > 1 else ""
        step = f"{path_}；{action}" if path_ else action
    else:
        step = _path(b["steps"])

    def case(kind: str, title: str, steps: str, expect: str, note: str) -> dict:
        return {"用例标题": f"【{kind}】{core}｜{title}"[:40],
                "前置条件": pre, "测试步骤": f"1、{steps}",
                "预期结果": f"1、{expect}", "优先级": prio,
                "备注": f"缺陷回归｜{b['id']}｜{note}",
                "页面菜单": menu, "模块": mod, "测试结果": "", "截图": ""}

    cases: list[dict] = []
    # 主案：走一遍修复路径，断言落在回归口径的末段。产出一条就过一遍 V1-V9——
    # 过不了宁可转追问，也不让「看着像用例」的东西进库（评委会当成已覆盖）。
    main = case("正向", "修复后回归", step, assert_, "R-主案")
    bad = case_validity.judge(main)
    if bad:
        asks.append({"question": f"缺陷 {b['id']} 的回归口径「{assert_[:50]}」"
                     f"构造不出成立的用例（{'、'.join(bad)}），请人工补一条回归用例。",
                     "ref": "缺陷回归"})
    else:
        cases.append(main)

    # 对照案：单里点名了对照组才生成——它证明「能力存在、唯独此处缺」，
    # 是这条缺陷最有力的旁证。位置与控件名都必须从原文取到，取不到就不生成：
    # 原版把整段对照描述（含探针路径与证明性文字）当步骤，产出的是备注不是操作。
    place, ctrl = _contrast_parts(b["contrast"])
    if place and ctrl and len(cases) < MAX_CASES:
        cases.append({"用例标题": f"【正向】{core}｜对照路径一致"[:40],
                      "前置条件": _pre(f"{place}详情页", place, project),
                      "测试步骤": f"1、进入「{place}」详情页，查看是否存在「{ctrl}」入口",
                      "预期结果": f"1、页面存在「{ctrl}」入口",
                      "优先级": prio, "页面菜单": menu, "模块": mod,
                      "备注": f"缺陷回归｜{b['id']}｜R-对照",
                      "测试结果": "", "截图": ""})
    return cases[:MAX_CASES], asks


def _contrast_parts(contrast: str) -> tuple[str, str]:
    """对照描述 → (位置名, 控件名)；任一取不到返回空串对。

    `**位置甲**详情页存在「入口甲」（`probe…` 含「入口甲」节点）`
      → ("位置甲", "入口甲")
    """
    s = str(contrast or "")
    place = ""
    for pat in (r"\*\*(.{2,12}?)\*\*", r"「(.{2,12}?)」(?:页面|详情页|列表)"):
        m = re.search(pat, s)
        if m:
            place = _clean(m.group(1))
            break
    ctrl = ""
    for m in re.finditer(r"「(.{2,16}?)」", _TECH.sub("", s)):
        cand = _clean(m.group(1))
        if cand and cand != place:
            ctrl = cand
            break
    return place, ctrl
