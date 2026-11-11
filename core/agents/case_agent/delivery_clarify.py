"""交付期：把「静默的不可判定表述」改成可追溯的待确认。

只治四类语言形态，不认任何业务词、不写死用例编号：
  ① 标题前缀不是【正向/异常/边界】→ 按标题里的失败/变异信号归一；
  ② 引号里塞「【待确认】+ 推测文案」→ 改成明确的待确认表述，不再伪装成原文；
  ③ 页面跳转目标名在需求原文里查不到 → 转待确认（数据值不算页名）；
  ④ 动态过程描述整句没有任何取值/数值判据 → 转待确认（有数值的合法断言保留）；
  ⑤ 真机采集来的文案被用到不匹配的场景 → 由项目 `prompt_scope` 声明适用条件。

一律不猜真值：改完登记待澄清，交产品给可判定的原文。返回 (留痕, 待澄清条目)。
"""

from __future__ import annotations

import re

from core.generator import env_profile

__all__ = ["clean"]

_OK_PREFIX = ("【正向】", "【异常】", "【边界】")
_FAIL = ("失败", "不通过", "未通过", "拦截", "报错", "禁止", "拒绝")
_VAR = ("小写", "大写", "恰好", "临界", "上限", "下限", "特殊", "超长", "为空")

_QUOTE_PENDING = re.compile(r"「(【待确认】[^」]*)」")
_PAGE = re.compile(r"(?:页面跳转至|跳转至|打开|进入)「([^」]{2,30})」")
_DATA_VALUE = re.compile(r"[A-Za-z0-9]")
_DYNAMIC = re.compile(r"(沿.{0,10}移动|指针.{0,8}推进|同步推进|由起点向右推进)")
_JUDGE = re.compile(r"[0-9０-９%％]|取值|等于|大于|小于|递增|置灰|禁用|高亮|选中态")

# 预期里只写「待补」：写「需产品确认」会被 question() 当成问题起始标记，
# 从括号里截出半句残文。待确认标记统一放备注，聚类与落点都走平台既有机制。
_NOTE = "待补（见待澄清清单）"
_NEG = re.compile(r"不出现|未出现|不提示|未提示|不展示|不显示|不含|无")

# 同类问题合成一条问：一用例一问会把待确认率虚高，产品也没法一次答复。
# 每类一条统一标记：写进用例备注后，由 collect_pending 统一编号/聚类/回写落点，
# 不在交付链里另塞清单问（另塞会造成「有清单没落点」+ 待确认率虚高）。
_QUESTIONS = {
    "prompt": "页面提示文案无出处，请给出可判定的文案原文",
    "page": "页面名称文案在需求原文中无出处，请确认页面名称",
    "dynamic": "动画推进判据缺失，请给出可判定的取值文案（进度或状态变化）",
    "scope": "本场景提示文案未采集，请确认该场景的文案原文",
}


def _prefix(title: str) -> str | None:
    """非规范前缀才归一；合规前缀一律不动。"""
    m = re.match(r"^【([^】]{1,6})】", title)
    if m and m.group(0) in _OK_PREFIX:
        return None
    body = title[m.end():] if m else title
    if any(k in body for k in _FAIL):
        lead = "【异常】"
    elif any(k in body for k in _VAR):
        lead = "【边界】"
    else:
        lead = "【正向】"
    return lead + body


def _fix_title(cases: list[dict], ev: list[str]) -> None:
    for c in cases:
        title = str(c.get("用例标题") or "").strip()
        fixed = _prefix(title)
        if fixed and fixed != title:
            c["用例标题"] = fixed
            ev.append(f"{c.get('用例编号')} 标题前缀归一：{title[:18]} → {fixed[:18]}")


def _fix_pending_in_quotes(cases: list[dict], ev: list[str],
                           items: list[dict]) -> None:
    for c in cases:
        exp = str(c.get("预期结果") or "")
        if not _QUOTE_PENDING.search(exp):
            continue
        guesses: list[str] = []

        def repl(m: re.Match) -> str:
            # 推测文案只进待澄清问题，不留在预期里冒充原文。
            guess = m.group(1).replace("【待确认】", "").strip()
            if guess:
                guesses.append(guess)
            return f"文案{_NOTE}"

        c["预期结果"] = _QUOTE_PENDING.sub(repl, exp)
        no = str(c.get("用例编号") or "")
        ev.append(f"{no} 引号内的待确认占位改为可追溯表述")
        items.append({"kind": "prompt", "ref": no,
                      "detail": "、".join(dict.fromkeys(guesses))})


def _fix_page_name(cases: list[dict], prd_text: str, ev: list[str],
                   items: list[dict]) -> None:
    known = str(prd_text or "")
    if not known:
        return
    for c in cases:
        exp = str(c.get("预期结果") or "")
        bad = [m.group(1) for m in _PAGE.finditer(exp)
               if m.group(1) not in known and not _DATA_VALUE.search(m.group(1))]
        if not bad:
            continue
        for name in dict.fromkeys(bad):
            exp = exp.replace(f"「{name}」", f"页面名称{_NOTE}")
        c["预期结果"] = exp
        no = str(c.get("用例编号") or "")
        ev.append(f"{no} 无出处页面名 → 待确认：{'、'.join(dict.fromkeys(bad))}")
        items.append({"kind": "page", "ref": no,
                      "detail": "、".join(dict.fromkeys(bad))})


def _fix_weak_dynamic(cases: list[dict], ev: list[str],
                      items: list[dict]) -> None:
    for c in cases:
        exp = str(c.get("预期结果") or "")
        lines = exp.split("\n")
        hit = 0
        for i, line in enumerate(lines):
            num = re.match(r"^\s*\d+[、.]\s*", line)
            body = line[num.end():] if num else line
            # 判据只看正文：句首编号里的数字不是数值断言。
            if not (_DYNAMIC.search(body) and not _JUDGE.search(body)):
                continue
            lines[i] = (num.group(0) if num else "") \
                + f"动画推进的可判定判据{_NOTE}"
            hit += 1
        if hit:
            c["预期结果"] = "\n".join(lines)
            no = str(c.get("用例编号") or "")
            ev.append(f"{no} 无判据动态描述 {hit} 句 → 待确认")
            items.append({"kind": "dynamic", "ref": no})


def _fix_prompt_scope(cases: list[dict], project: str, ev: list[str],
                      items: list[dict]) -> None:
    """真机文案被用到不匹配场景：适用条件由项目配置声明，代码不认业务词。"""
    env = env_profile.load(project)
    for rule in [r for r in (env.get("prompt_scope") or []) if isinstance(r, dict)]:
        text = str(rule.get("text") or "").strip()
        requires = [str(k).strip() for k in (rule.get("requires_in_steps") or [])
                    if str(k).strip()]
        if not text or not requires:
            continue
        for c in cases:
            exp = str(c.get("预期结果") or "")
            if text not in exp:
                continue
            steps = str(c.get("测试步骤") or "")
            if any(k in steps for k in requires):
                continue
            lines, changed = exp.split("\n"), False
            for i, line in enumerate(lines):
                # 否定断言（「不出现…」）是合法断言，不能改写。否定词只看引号
                # 之前：句尾另有「不展示…」时，前面的肯定提示仍要拦。
                marker = f"「{text}」"
                pos = line.find(marker)
                if pos < 0 or _NEG.search(line[:pos]):
                    continue
                lines[i] = line.replace(marker, f"「本场景文案{_NOTE}」")
                changed = True
            if not changed:
                continue
            c["预期结果"] = "\n".join(lines)
            no = str(c.get("用例编号") or "")
            ev.append(f"{no} 采集文案与场景不符 → 待确认")
            items.append({"kind": "scope", "ref": no,
                          "detail": str(rule.get("source") or "")[:60]})


def clean(cases: list[dict], project: str,
          prd_text: str = "") -> tuple[list[str], list[dict]]:
    """返回 (留痕, 待澄清条目)；只改分句内容，不增删编号条数。

    待澄清按类型聚合：同类只提一次问、关联用例串在 ref 里，避免把待确认率
    从「几十条缺陷」虚报成「几十个待答复问题」。
    """
    ev: list[str] = []
    raw: list[dict] = []
    _fix_title(cases, ev)
    _fix_pending_in_quotes(cases, ev, raw)
    _fix_page_name(cases, prd_text, ev, raw)
    _fix_weak_dynamic(cases, ev, raw)
    _fix_prompt_scope(cases, project, ev, raw)

    groups: dict[str, dict] = {}
    for it in raw:
        g = groups.setdefault(it["kind"], {"refs": [], "details": []})
        if it["ref"] not in g["refs"]:
            g["refs"].append(it["ref"])
        if it.get("detail") and it["detail"] not in g["details"]:
            g["details"].append(it["detail"])
    items: list[dict] = []
    for kind, g in groups.items():
        q = _QUESTIONS[kind]
        if g["details"]:
            q += "；待核口径/来源：" + "、".join(g["details"][:6])
        items.append({"question": q, "ref": "、".join(g["refs"])})
        # 逐用例写统一标记：同一类的问题文本完全一致，聚类才会合成一条 T-xx，
        # 且 collect_pending 会把最终编号回写进每条用例的备注（落点不丢）。
        tag = f"【待确认】{_QUESTIONS[kind]}"
        for no in g["refs"]:
            for c in cases:
                if str(c.get("用例编号") or "") == no:
                    note = str(c.get("备注") or "")
                    if tag not in note:
                        c["备注"] = (note + "；" if note else "") + tag
                    break
    return ev, items
