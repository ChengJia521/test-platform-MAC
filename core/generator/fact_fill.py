"""用「页面实测文案」把【待确认】补成可判定预期（2026-11-03）。

为什么单开一层：确定性补全层（`field_matrix` / `special_matrix`）按 PRD 规格批量
产出「空值/非法/越界被拦截」用例，PRD 不写提示语，于是每条预期都带【待确认】——
真机实测 37 条里 20 条如此，占了一半。但这些提示探针**已经在页面上采到了**
（`data/kb/states/<项目>/`），只是没人把它填进去。

判定靠**触发条件**而不是文案关键字：探针记录「做了什么动作 → 出现什么字」，
用例记录「什么场景 → 预期什么」。两者按场景对齐：

    用例标题含「为空/空值」      ↔ 探针动作含「清空」
    用例标题含「非法/格式」      ↔ 探针动作含「非法」
    用例标题含「负/非数字/数值」  ↔ 探针动作含「越界/数值」
    用例标题含「超/越界/上限」    ↔ 探针动作含「越界/超过/上限」

对齐上了还要**字段名出现在文案里**（「请输入××」里得有这个字段），否则宁可不填。
宁可留一条【待确认】，也不能把 A 字段的提示安到 B 字段上——那是评审必打回的假断言。
"""

from __future__ import annotations

import re

from core.generator import page_texts as pt

# 场景 → 探针动作里必须出现的词（触发条件对得上，才谈得上同一类反馈）
_SCENES = (
    ("empty", ("为空", "空值", "为空时", "必填"), ("清空", "空")),
    ("illegal", ("非法", "格式", "特殊字符", "非数字", "字符"),
     ("非法", "字符")),
    ("number", ("负数", "数值", "越界", "上限", "下限", "低于", "高于", "超过"),
     ("越界", "数值", "上限", "下限")),
)

_FIELD_PREFIX = re.compile(r"^【[^】]+】\s*")
_PENDING = "【待确认】"


def _field_of(title: str) -> str:
    """从标题里取字段名：「【异常】某某字段-为空时提交被拦截」→「某某字段」。"""
    body = _FIELD_PREFIX.sub("", str(title or "")).strip()
    for sep in ("-", "—", "－"):
        if sep in body:
            head = body.split(sep, 1)[0].strip()
            return head if 1 < len(head) <= 20 else ""
    return ""


def _scene_of(title: str) -> tuple[str, tuple[str, ...]] | None:
    body = str(title or "")
    for name, title_words, action_words in _SCENES:
        if any(w in body for w in title_words):
            return name, action_words
    return None


def _pick(project: str, field: str, action_words: tuple[str, ...]) -> str:
    """在探针事实里找「触发条件匹配 + 文案含该字段名」的那一条。"""
    for row in pt.rows(project):
        action = str(row.get("action") or "")
        if not any(w in action for w in action_words):
            continue
        for text in row.get("texts") or []:
            if field and field in text:
                return text
    return ""


# 预期里残留的占位：整段引号（含紧跟的括号说明）一起换掉，否则会留下
# 「（该文案未采集到）」这种断句残片。
_QUOTED_PENDING = re.compile(
    r"[「“\"][^」”\"\n]*?" + re.escape(_PENDING) + r"[^」”\"\n]*[」”\"]"
    r"(?:\s*[（(][^）)]*[）)])?")


def demote(cases: list[dict], text: str = "具体文案以实测为准") -> tuple[list[dict], dict]:
    """把补不上的【待确认】文案从**预期**降级到备注（2026-11-04）。

    为什么必须降级：预期里挂一个我们没写出来的文案，这句就不可判定——执行人
    照做也不知道该看什么。实测主模型稿 9 条如此（「提示「【待确认】登录已过期，
    请重新登录」」），待确认率被拉到 13.6%，其实是「文案没采到」被写成了「用例
    不确定」。文案是执行时才看得见的东西，属于备注，不属于预期。

    改法只动表述，不动事实：句子仍要求「出现提示/发生跳转」，只是把具体文案
    换成「以实测为准」。填得上的文案由 `apply` 先补，轮不到这里。
    """
    stats = {"demoted": 0, "details": []}
    for case in cases or []:
        expect = str(case.get("预期结果") or "")
        if _PENDING not in expect:
            continue
        new = _QUOTED_PENDING.sub(f"（{text}）", expect)
        new = new.replace(_PENDING, "")          # 裸占位（不在引号里）
        if new == expect:
            continue
        case["预期结果"] = new
        note = str(case.get("备注") or "").strip()
        if "以实测为准" not in note:
            case["备注"] = (note + "；" if note else "") + f"提示文案缺，{text}"
        stats["demoted"] += 1
        stats["details"].append(str(case.get("用例标题") or "")[:30])
    return cases, stats


_PROMPT_CTX = re.compile(r"(?:提示|报错|弹出|弹出提示|显示提示|弹窗)[^「。；]{0,8}$")
# 提示语境里的引号文案：前面紧邻「提示/报错/弹出」，说明这句是页面回显的话。
_QUOTED = re.compile(r"「([^」]{2,60})」")

# 位置名形态：以构件名收尾的引用是「在哪看」，不是「看到什么」。
_LOC_NAME = re.compile(r"(?:页面|弹窗|列表|区域|栏|面板|页签|详情|页|区)$")


def demote_unref(cases: list[dict], requirement: str,
                 project: str = "") -> tuple[list[dict], dict]:
    """预期里**查无出处**的引号引用一律降级（2026-11-06）。

    与 `drop_ungrounded` 的分工：那个只管「提示/报错」语境里的文案，这里管
    **所有会被当断言对象的引号内容**。判据只有一条——既不在需求原文、也不在
    页面证据（快照 / 探针文案）里。

    为什么这么狠：这些字一旦进预期，`to_contain_text` 断它必假失败（现行交付稿
    实测 42 处 / 19 条用例），而执行人分不清「页面缺字」和「用例写错」，只会把
    整批判成不可信。断言错一次的代价，比断言弱十倍。

    **字段名不在此列**：字段在需求里出现就够了——页面没把它渲染出来是**缺陷**，
    不是用例编造。所以判据是「需求里也没有」才动。

    降级成两种占位，按形态分：
    - 位置名（页面/弹窗/列表/区域…）→ 「（页面名待确认）」，执行人知道去找哪一页；
    - 其他（提示语、状态文案）→ 「（文案以实测为准）」，至少不假装知道。
    """
    from core.ui import page_evidence as pe

    stats = {"demoted": 0, "loc": 0, "text": 0, "details": []}
    for case in cases or []:
        expect = str(case.get("预期结果") or "")
        if "「" not in expect:
            continue
        changed = False

        def _sub(m: re.Match) -> str:
            nonlocal changed
            q = m.group(1).strip()
            if not q or q in requirement:
                return m.group(0)
            try:
                if pe.has(q, project):
                    return m.group(0)
            except Exception:              # noqa: BLE001  取不到证据就别改，宁漏不误
                return m.group(0)
            changed = True
            if _LOC_NAME.search(q):
                stats["loc"] += 1
                return "（页面名待确认）"
            stats["text"] += 1
            return "（文案以实测为准）"

        new = _QUOTED.sub(_sub, expect)
        if not changed:
            continue
        case["预期结果"] = new
        stats["demoted"] += 1
        stats["details"].append(str(case.get("用例标题") or "")[:30])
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


def apply(cases: list[dict], project: str, limit: int = 0) -> tuple[list[dict], dict]:
    """把能补的【待确认】换成实测原文；返回 (用例, 统计)。

    只改**预期结果**里的占位，不动备注与待澄清清单——澄清项由另一层统一收口。
    `limit` >0 时只处理前 N 条（调试用），默认全量。
    """
    stats = {"filled": 0, "kept": 0, "details": []}
    if not str(project or "").strip():
        return cases, stats
    for i, case in enumerate(cases):
        if limit and i >= limit:
            break
        expect = str(case.get("预期结果") or "")
        if _PENDING not in expect:
            continue
        scene = _scene_of(case.get("用例标题"))
        field = _field_of(case.get("用例标题"))
        if not scene or not field:
            stats["kept"] += 1
            continue
        text = _pick(project, field, scene[1])
        if not text:
            stats["kept"] += 1
            continue
        # 占位常写成「提示「X」不能为空【待确认】」：把整个分句换成实测原文，
        # 只删占位会把「不能为空」这种我们自己猜的措辞留在里面。
        line = f"提示「{text}」"
        new = re.sub(r"[^、\n]*" + re.escape(_PENDING), line, expect, count=1)
        case["预期结果"] = new
        stats["filled"] += 1
        stats["details"].append(f"{case.get('用例编号') or case.get('用例标题')}→「{text}」")
    return cases, stats
