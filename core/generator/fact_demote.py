# -*- coding: utf-8 -*-
"""查无出处的引用 → 降级占位（从 `fact_fill` 拆出，2026-11-06）。

两个函数共用同一批判据（引号形态、位置名形态、提示语境），拆开是为了让
`fact_fill` 回到 300 行红线内，各自也能独立演进：

- `demote_unref`：预期/步骤/前置条件里**所有**查无出处的引号引用；
- `drop_ungrounded`：只动**提示语境**里的文案（比上一个保守，先上线的那个）。

判据只看语言形态与「需求原文 / 页面证据」，不认业务词。
"""

from __future__ import annotations

import re

__all__ = ["demote_unref", "drop_ungrounded"]

_PROMPT_CTX = re.compile(r"(?:提示|报错|弹出|弹出提示|显示提示|弹窗)[^「。；]{0,8}$")
# 提示语境里的引号文案：前面紧邻「提示/报错/弹出」，说明这句是页面回显的话。
_QUOTED = re.compile(r"「([^」]{2,60})」")

# 位置名形态：以构件名收尾的引用是「在哪看」，不是「看到什么」。
_LOC_NAME = re.compile(r"(?:页面|弹窗|列表|区域|栏|面板|页签|详情|页|区)$")

# 步骤里「这个引号是被填进去的值」的信号。降级只该动**页面应该显示的字**，
# 不该动**我们自己填进去的数据**（2026-11-06 修正：见 `_is_io_value`）。
_IO_VERB = re.compile(r"(?:输入|填入|填写|键入|录入|粘贴|设置为|设为|改为|选为"
                      r"|上传|导入|选择|选中|附件)\s*(?:[「『][^」』]{1,20}[」』])?\s*$")
_IO_PREP = re.compile(r"(?:输入框|下拉框|文本框|选择器|字段|条件|取值)\s*(?:中|内|里)?\s*$")

# 引号后面紧跟控件类型词 → 它是**控件名**，不是页面文案（2026-11-06）。
# 实测：登录页「用户名」「密码」输入框被两个都降级，句子变成
# 「页面展示（文案以实测为准）（文案以实测为准）输入框与【登录】按钮」——一条
# 可执行的用例被改成了看不懂的话。允许中间还有若干个同伙引号（并列控件名）。
_CTRL_TAIL = re.compile(
    r"(?:\s*「[^」]{1,24}」)*\s*(?:输入框|下拉框|文本框|按钮|页签|标签页|标签|"
    r"复选框|单选框|搜索框|选择器|列表|表格|下拉)")

# 降级后相邻的同种占位合并：「（文案以实测为准）（文案以实测为准）」是残句。
_PH = ("（文案以实测为准）", "（页面名待确认）")


def _is_io_value(q: str, case: dict) -> bool:
    """这个引号是「测试输入的数据」而不是「页面应当显示的字」吗。

    降级只问「需求/快照里有没有」，而测试输入的值**天然不在**这两处——快照采的
    是页面默认态。于是「输入框显示「自造的一串字符」」被降成「输入框显示（文案以
    实测为准）」：本来能判的一句话变成废话（实测 12 句）。

    判据只看语言形态：值出现在步骤里且前面紧跟输入动词/输入框，或整串无汉字。
    """
    s = str(q or "").strip()
    if not s:
        return False
    steps = str(case.get("测试步骤") or "")
    for m in re.finditer("「" + re.escape(s) + "」", steps):
        head = steps[:m.start()]
        if _IO_VERB.search(head[-20:]) or _IO_PREP.search(head[-20:]):
            return True
    if not re.search(r"[\u4e00-\u9fff]", s):
        return True                      # 纯 ASCII/数字/符号：不可能是页面中文文案
    return False


def demote_unref(cases: list[dict], requirement: str,
                 project: str = "", extra_cols: tuple = ()) -> tuple[list[dict], dict]:
    """预期里**查无出处**的引号引用一律降级（2026-11-06）。

    与 `drop_ungrounded` 的分工：那个只管「提示/报错」语境里的文案，这里管
    **所有会被当断言对象的引号内容**。判据只有一条——既不在需求原文、也不在
    页面证据（快照 / 探针文案）里。

    为什么这么狠：这些字一旦进预期，`to_contain_text` 断它必假失败（现行交付稿
    实测 42 处 / 19 条用例），而执行人分不清「页面缺字」和「用例写错」，只会把
    整批判成不可信。断言错一次的代价，比断言弱十倍。

    **字段名不在此列**：字段在需求里出现就够了——页面没把它渲染出来是**缺陷**，
    不是用例编造。所以判据是「需求里也没有」才动。

    **测试输入值也不在此列**（2026-11-06 修正）：`输入框显示「云A@1234」` 里的
    值是我们自己填进去的，需求与快照里当然都没有——按「查无出处」降级会把一句
    「填什么回显什么」的可判句子，改成「显示（文案以实测为准）」。实测 12 句被
    这样改坏。判据见 `_is_io_value`。

    降级成两种占位，按形态分：
    - 位置名（页面/弹窗/列表/区域…）→ 「（页面名待确认）」，执行人知道去找哪一页；
    - 其他（提示语、状态文案）→ 「（文案以实测为准）」，至少不假装知道。

    `extra_cols`（2026-11-06）：把同样的核对扩到「测试步骤」「前置条件」。实测
    模型会把假页面名写进这两列（需求里叫「…反馈列表」，用例写成「…结果列表页」），
    15 条用例的执行入口就在这一步断掉。这两列**只降级位置名**：引号里还可能是
    模板文件名、输入值、控件名，一律降级会把步骤改得没法执行。
    """
    from core.ui import page_evidence as pe

    stats = {"demoted": 0, "loc": 0, "text": 0, "kept_io": 0, "kept_ctrl": 0,
             "details": []}
    cols = ("预期结果",) + tuple(c for c in extra_cols if c != "预期结果")
    for case in cases or []:
        expect = str(case.get("预期结果") or "")
        if "「" not in expect and not any("「" in str(case.get(c) or "") for c in cols):
            continue
        changed = False

        def _sub(m: re.Match, col: str = "预期结果") -> str:
            nonlocal changed
            q = m.group(1).strip()
            if not q or q in requirement:
                return m.group(0)
            try:
                if pe.has(q, project):
                    return m.group(0)
            except Exception:              # noqa: BLE001  取不到证据就别改，宁漏不误
                return m.group(0)
            if _is_io_value(q, case):
                stats["kept_io"] += 1
                return m.group(0)
            if col != "预期结果" and not _LOC_NAME.search(q):
                return m.group(0)          # 步骤/前置条件里只动位置名
            if _CTRL_TAIL.match(raw[m.end():m.end() + 40] or ""):
                stats["kept_ctrl"] += 1
                return m.group(0)          # 「X」输入框：X 是控件名
            changed = True
            if _LOC_NAME.search(q):
                stats["loc"] += 1
                return "（页面名待确认）"
            stats["text"] += 1
            return "（文案以实测为准）"

        touched = []
        for col in cols:
            raw = str(case.get(col) or "")
            if "「" not in raw:
                continue
            new = _QUOTED.sub(lambda m, c=col: _sub(m, c), raw)
            for ph in _PH:
                while ph + ph in new:
                    new = new.replace(ph + ph, ph)
            if new != raw:
                case[col] = new
                touched.append(col)
        if not changed:
            continue
        stats["demoted"] += 1
        stats["details"].append(
            str(case.get("用例标题") or "")[:30]
            + ("" if touched == ["预期结果"] else f"（{'、'.join(touched)}）"))
    return cases, stats


def drop_ungrounded(cases: list[dict], requirement: str,
                    project: str = "") -> tuple[list[dict], dict]:
    """把**查无出处**的提示文案从预期降级（2026-11-04）。

    与 `demote` 的区别：demote 管「我们自己标了【待确认】的」，这里管「模型
    写得很像真的、但需求原文与实测文案库里都没有的」。后者更危险——它长得像
    断言，评审不会怀疑，真机跑起来才发现页面根本没这句话（交付审计的可溯源
    维度就是这么被扣到 1 分的）。

    只动**提示语境**（引号前紧邻「提示/报错/弹出」）里的引号内容，别的一概不碰：
    引号里也可能是字段名或状态值，改错了会把语义弄坏。
    """
    from core.generator import page_texts

    known = ""
    try:
        known = "".join(page_texts.known_texts(project) or [])
    except Exception:  # noqa: BLE001  没探针数据就只按原文核
        known = ""
    stats = {"dropped": 0, "details": []}
    for case in cases or []:
        expect = str(case.get("预期结果") or "")
        if "「" not in expect:
            continue
        changed = False

        def _sub(m: re.Match) -> str:
            nonlocal changed
            q = m.group(1)
            if q in requirement or q in known:
                return m.group(0)
            head = expect[:m.start()]
            if not _PROMPT_CTX.search(head):
                return m.group(0)
            if re.search(r"\d", q) and not re.search(r"[\u4e00-\u9fa5]", q):
                return m.group(0)          # 纯数字是取值，不是文案
            changed = True
            return "（文案以实测为准）"

        new = _QUOTED.sub(_sub, expect)
        if not changed:
            continue
        case["预期结果"] = new
        note = str(case.get("备注") or "").strip()
        case["备注"] = (note + "；" if note else "") + "提示文案需求未写，以实测为准"
        stats["dropped"] += 1
        stats["details"].append(str(case.get("用例标题") or "")[:30])
    return cases, stats



# 「页面提示「X」，…」——X 若只是输入框的 placeholder，这句话在真机上不成立。
_PH_PROMPT = re.compile(
    r"(?:页面|弹窗|界面)?\s*(?:提示|报错)\s*[「『]([^」』]{2,40})[」』]\s*[，,；;]?")
# 同一条用例里已经用正确说法说过一遍：占位提示「X」/ placeholder「X」。
_PH_SAID = re.compile(r"(?:占位提示|占位符|placeholder)\s*(?:显示|为|是)?\s*[「『]([^」』]{2,40})[」』]", re.I)
_PH_LINE_NUM = re.compile(r"^(\s*)(\d+)\s*[、.．)）]\s*(.*)$")


def _ph_clean(line: str) -> bool:
    """这一行去掉编号与标点后是不是什么都没剩。"""
    m = _PH_LINE_NUM.match(line or "")
    body = (m.group(3) if m else line) or ""
    return not re.sub(r"[\s，,。；;、：:（）()]", "", body)


def fix_placeholder_prompt(cases: list[dict], project: str = "") -> tuple[list[dict], dict]:
    """把「页面提示「X」」纠正成占位提示（X 只是输入框的 placeholder，2026-11-06）。

    为什么必须改：placeholder 不进 `textContent`，`to_contain_text` 断它 **100%
    假失败**；可它长得像一句正经的校验提示，评审看不出来。实测一条用例写着

        2、「某字段」输入框为空，占位提示显示「请输入某值」
        3、页面提示「请输入某值」，结果区不展示目标数据

    第 2 句是真话，第 3 句把同一件事说成了"页面弹出提示"——两句话自相矛盾，
    而第 3 句那句断言注定红。判据只用项目事实（`page_texts.placeholders`），
    不认业务词。

    两种落法：
    - 同一条用例已有「占位提示显示「X」」→ 删掉这个重复的错误分句（整行只剩
      编号时连行一起删，并重排编号，否则读起来像漏了一项）；
    - 没有 → 就地改写成「输入框显示占位提示「X」」，至少断言是能跑绿的。
    """
    from core.generator import page_texts

    stats = {"rewritten": 0, "removed": 0, "details": []}
    try:
        ph = page_texts.placeholders(project) if project else {}
    except Exception:                      # noqa: BLE001  无映射表就别动
        ph = {}
    if not ph:
        return cases or [], stats
    for case in cases or []:
        expect = str(case.get("预期结果") or "")
        if not expect or "「" not in expect:
            continue
        said = set(_PH_SAID.findall(expect))
        hit = {"rewritten": 0, "removed": 0}

        def _sub(m: re.Match) -> str:
            q = m.group(1)
            if q not in ph:
                return m.group(0)
            if q in said:
                hit["removed"] += 1
                return ""
            hit["rewritten"] += 1
            tail = "，" if m.group(0)[-1] in "，," else ""
            return f"输入框显示占位提示「{q}」{tail}"

        lines = [_PH_PROMPT.sub(_sub, ln) for ln in expect.splitlines()]
        if not (hit["rewritten"] or hit["removed"]):
            continue
        kept, n = [], 0
        for ln in lines:
            if _ph_clean(ln):
                continue
            m = _PH_LINE_NUM.match(ln)
            if m:
                n += 1
                ln = f"{m.group(1)}{n}、{m.group(3).strip()}"
            kept.append(ln)
        case["预期结果"] = "\n".join(kept)
        note = str(case.get("备注") or "").strip()
        extra = "「页面提示」实为输入框占位提示，已按 placeholder 改写"
        case["备注"] = (note + "；" if note else "") + extra
        stats["rewritten"] += hit["rewritten"]
        stats["removed"] += hit["removed"]
        stats["details"].append(str(case.get("用例标题") or "")[:30])
    return cases, stats
