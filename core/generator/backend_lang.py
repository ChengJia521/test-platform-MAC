# -*- coding: utf-8 -*-
"""用例里的后台实现语言：预期写了「服务端校验后建立绑定」这类执行人看不到的话。

为什么（2026-12-09）：页面级用例的预期必须是**执行人在页面上看得见的变化**。实测
某项目 4.1 一章 18 条里，有 2 条预期写「提交后服务端校验所有人、现有绑定与车主长期
许可」「批量提交后逐条执行服务端校验」——执行人无法判定 PASS/FAIL，这条用例就跑
不出结论。链路用例这边早有同类闸门（chain_cases._BACKEND / _OBSERVABLE），但当时
只接在了链路生成上，主用例一直漏着。

判据是**句式**不是业务词：一句话里出现了后台动作词，抹掉这些词以后**同句没有**
页面可观测量（「」取值/数字/显示/变为/置灰/提示/跳转…），这一句判为后台语言。
按分号/换行切句：后台语言常与页面结果混在同一个分句里（「提交成功，服务端校验
后建立绑定」），按句号切会把「提交成功」的观测量借给后台句，永远判不出来。

与 chain_cases 的分工：那边给链路生成用，这里给主用例的自查/交付用，词表是同一套
语义但各自实现（chain_cases 是生成侧、不能反向依赖本模块的调用点）。
"""

from __future__ import annotations

import re

# 后台动作词（结构判据：描述「系统内部怎么做」，不是某个业务场景的词）。
_BACKEND = re.compile(
    r"服务端|后端|数据库|数据写入|写入数据库|接口|缓存|队列|回调|落库|报文|请求|响应"
    r"|同步至|推送至|持久化|校验通过后|处理后|系统自动")

# 页面观测量：引号取值、数字、显示/展示、状态变化、置灰、提示、跳转…
_OBSERVABLE = re.compile(
    r"「[^」]+」|\d|显示|展示|变为|转为|置灰|不可|提示|跳转|不显示|出现|弹窗")

_SPLIT = re.compile(r"[；;\n]")
_NUM = re.compile(r"^\s*\d+[.、)]\s*")

# 步骤写成实现动作（「触发读取请求」「查看返回数据」）：页面级用例的步骤必须是
# 点/输/看类操作。只认动宾形态（这里没有业务词），不看预期——预期写得再像页面
# 结果，步骤执行人也点不下去。
_STEP_IMPL = re.compile(
    r"触发.{0,6}(?:请求|读取|调用)|调用接口|发起请求|查看返回|返回数据|接口返回")


def impl_steps(steps: str) -> list[str]:
    """步骤里写成实现动作（触发请求/查看返回数据/调用接口）的那些句。"""
    out = []
    for line in str(steps or "").splitlines():
        s = _NUM.sub("", line).strip()
        if s and _STEP_IMPL.search(s):
            out.append(s)
    return out


def backend_lines(text: str) -> list[str]:
    """一段预期里既像后台实现、又给不出页面观测量的句子（原文，不含编号）。"""
    bad = []
    for line in _SPLIT.split(str(text or "")):
        s = _NUM.sub("", line).strip()
        if s.startswith("需产品确认"):       # 待澄清占位本身不是后台实现语言
            continue
        if s and _BACKEND.search(s) and not _OBSERVABLE.search(_BACKEND.sub("", s)):
            bad.append(s)
    return bad


def audit(cases: list[dict]) -> list[dict]:
    """逐条核对预期结果；返回 [{标题, 句, 位置}]，没有问题的用例不出现。

    位置 0 = 第几条用例（从 1 起），供回给模型时点名「改哪条」，不必带标题。
    """
    out: list[dict] = []
    for i, c in enumerate(cases or [], 1):
        lines = backend_lines(str(c.get("预期结果") or ""))
        steps = impl_steps(str(c.get("测试步骤") or ""))
        if lines or steps:
            out.append({"标题": str(c.get("用例标题") or "").strip(),
                        "句": lines or steps, "步骤": steps, "位置": i})
    return out


def summary(res: list[dict]) -> str:
    if not res:
        return "未发现有后台实现语言的预期"
    n_step = sum(1 for r in res if r.get("步骤"))
    return (f"{len(res)} 条用例含后台实现语言（执行人看不到、判不了 PASS/FAIL）"
            + (f"，其中 {n_step} 条是步骤写成触发请求/查看返回数据" if n_step else "")
            + "，需改写为页面操作与页面结果")


def warning_lines(res: list[dict], limit: int = 5) -> list[str]:
    out = [f"第{r['位置']}条：{r['句'][0][:60]}" for r in res[:limit]]
    if len(res) > limit:
        out.append(f"…另有 {len(res) - limit} 条未列出")
    return out


def feedback(res: list[dict], limit: int = 5) -> list[str]:
    """回给模型的自查清单：后台语言改写成它导致的页面结果。"""
    return [f"第{r['位置']}条预期「{r['句'][0][:50]}」请改成页面上看得见的结果"
            for r in res[:limit]]


# ── 从「只报」到「改」：后台语言删句、页面做不到的步骤整条转待澄清（2026-12-09）──
# 判据与上面同源：预期删句用 backend_lines，步骤用 unpaged_steps。这一步不做判断
# 之外的发明——删不掉的句子（删空）整条退回待澄清占位，不硬凑一句页面结果。
_NOPAGE_STEP = re.compile(
    r"抓包|抓取.{0,10}请求|重放|修改请求|篡改.{0,8}(?:请求|标识|参数)"
    r"|调用接口|发起请求|查看返回|返回数据|接口返回"
    r"|查库|查询数据库|直连数据库|执行\s*SQL|看日志|查看日志|查日志")
_TAG = re.compile(r"^【[^】]{1,8}】")


def unpaged_steps(steps: str) -> list[str]:
    """步骤里页面上做不到的那些句（抓包/重放/改请求/调接口/查库/看日志）。"""
    out = []
    for line in str(steps or "").splitlines():
        s = _NUM.sub("", line).strip()
        if s and _NOPAGE_STEP.search(s):
            out.append(s)
    return out


def _ask(title: str) -> str:
    """标题 → 要问产品的那句话（去【正向】这类前缀与末尾标点）。"""
    s = _TAG.sub("", str(title or "")).strip(" 。，,；;：:")
    return f"{s}？" if s and not s.endswith("？") else s


def clean(cases: list[dict]) -> tuple[list[dict], dict]:
    """就地改：预期里的后台语言删句；页面做不到的步骤整条转待澄清占位。

    为什么必须落到交付稿（2026-12-09）：这层此前只进自检页统计（`summary`），
    40 条后台语言、6 条抓包重放的用例照样当正式用例交付，执行人照着做不下去。
    - 预期命中且同句没有页面观测量 → 删该句，编号由 `expect_clean.strip` 重排；
      删空的整条转待澄清（判不了总比写着假断言强）。
    - 步骤命中 → 标题加 `T-xx 待澄清：`、备注写待产品确认、预期写 `1、需产品确认：…`
      （与 `ask_park.park` 同一形态），不再留在正文当正式用例。
    幂等：已带 `T-` 前缀或备注已是待产品确认的，直接跳过。
    """
    stat = {"dropped": 0, "parked": 0, "details": []}
    for c in cases or []:
        if not isinstance(c, dict):
            continue
        title = str(c.get("用例标题") or "")
        if title.strip().startswith("T-") or str(c.get("备注") or "").startswith("待产品确认："):
            continue
        bad = unpaged_steps(str(c.get("测试步骤") or ""))
        steps = [x for x in str(c.get("测试步骤") or "").splitlines() if x.strip()]
        ex_all = str(c.get("预期结果") or "").splitlines()
        keep = [ln for ln in ex_all if not backend_lines(ln)]
        # 删句只在「本来就没和步骤对齐」时做：对齐的用例删一句就变成 1:1 不齐
        # （2026-12-09 实测：删句让对齐用例从 2 条不对齐涨到 17 条）。对齐的整条
        # 换成页面级说法，交给待澄清，不在这里删行。
        if len(keep) < len([x for x in ex_all if x.strip()]) and \
                steps and len([x for x in ex_all if x.strip()]) == len(steps):
            bad = list({ln for ln in ex_all if backend_lines(ln)})
            keep = ex_all if not bad else [ln for ln in ex_all if ln not in bad]
            if not bad:
                keep = ex_all
            else:
                q = _ask(title)
                c["原用例标题"] = title
                c["用例标题"] = f"T-xx 待澄清：{q}"[:60]
                c["备注"] = f"待产品确认：{q}（预期写成后台实现，需改为页面上的可见结果）"
                c["预期结果"] = f"1、需产品确认：{q}"
                stat["parked"] += 1
                stat["details"].append(c["用例标题"][:26])
                continue
        if not bad and len(keep) == len(str(c.get("预期结果") or "").splitlines()):
            continue
        if bad or not keep:
            q = _ask(title)
            why = (f"步骤写成「{bad[0][:20]}」，页面用例做不出来" if bad
                   else "预期只剩后台实现语言，页面上看不到结果")
            c["原用例标题"] = title
            c["用例标题"] = f"T-xx 待澄清：{q}"[:60]
            c["备注"] = f"待产品确认：{q}（{why}）"
            c["预期结果"] = f"1、需产品确认：{q}"
            stat["parked"] += 1
            stat["details"].append(c["用例标题"][:26])
            continue
        c["预期结果"] = "\n".join(keep)
        stat["dropped"] += 1
        stat["details"].append(title[:26])
    return cases, stat


def clean_line(stat: dict) -> str:
    """一行日志：`[后台语言] 删句 40 条｜转待澄清 6 条`。"""
    return ("[后台语言] 删句 %d 条｜转待澄清 %d 条"
            % (int(stat.get("dropped") or 0), int(stat.get("parked") or 0)))


__all__ = ["audit", "backend_lines", "clean", "clean_line", "feedback",
           "impl_steps", "summary", "unpaged_steps", "warning_lines"]
