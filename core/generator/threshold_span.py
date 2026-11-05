r"""阈值「超限时到底发生什么」的判定（2026-11-06 从 threshold_matrix 拆出）。

为什么单独一层：阈值用例最容易犯的错不是格式，而是**把需求没写的行为写成事实**，
或者**写反**。实测两例（同一份需求、同一段）：

- 某接口「最长 72 小时；若超出则后端多次请求并拼接」→ 平台写成「73 小时被拦截」，
  与需求相反。执行必红，还掩盖了「分段拼接是否覆盖完整区间」这个真风险；
- 某「6 个月内」只写了范围没写超限表现 → 平台照样断言「被拒绝」，属于编造。

判定只认**紧邻的下一分句 + 本阈值的数值单位同现**，因为阈值说明常连着写，
放宽窗口就会把相邻阈值的规则套过来（7 天阈值被套上 72 小时阈值的拼接规则）。

四个结论，各自对应一种写法（见 `threshold_matrix._span_one`）：
  reject  → 断言「不发起」（需求明写拒绝/拦截）
  handle  → 断言「放行 + 按此处理」（需求明写拼接/截断/仅处理前 N）
  hard    → 断言「不发起」，备注标注需求未写表现（有 ≤ / 上限 / 明确区间）
  unknown → 转待澄清，不编
"""
from __future__ import annotations

import re

__all__ = ["is_span", "over_kind"]

_TIME_UNITS = ("天", "日", "小时", "分钟", "秒", "月", "年")
# 约束的是「两个时间点之差」而不是「一个可填的数」。日期时间选择器的取值形如
# 「2026-05-25 08:00～2026-05-27 08:00」，页面上没有「填 72 小时」这个动作。
_SPAN = ("时段", "期间", "跨度", "区间", "回溯", "之内", "以内")
# 回溯型：以当前时刻为终点往前推，与普通跨度型写法不同。
_BACKWARD = ("回溯", "当前自然月", "至今", "往前")
_REJECT = ("拒绝", "不允许", "不可", "不能", "拦截", "报错", "禁用", "置灰")
_HANDLE = ("拼接", "截断", "仅解析", "只解析", "仅处理", "只处理", "仅前", "只取前")
# 「≤ / 不超过 / 最多」这类硬约束：超限只能是不能发起，方向可判、表现待实测。
_HARD = ("≤", "不超过", "最多", "最长", "上限", "至多", "不多于")


def is_span(it: dict) -> bool:
    """这条阈值约束的是「起止时间之差」而不是「一个可填的数」。"""
    if str(it.get("unit") or "") not in _TIME_UNITS:
        return False
    hay = "".join(str(it.get(k) or "") for k in ("scope", "clause", "raw"))
    return any(w in hay for w in _SPAN)


def is_backward(it: dict) -> bool:
    """终点钉在当前时刻、往前回溯的阈值（「6 个月内（当前自然月起回溯）」）。"""
    hay = "".join(str(it.get(k) or "") for k in ("scope", "clause", "raw"))
    return any(w in hay for w in _BACKWARD)


def over_kind(it: dict, body: str = "") -> str:
    """需求写明的超限表现：reject / handle / hard / unknown。"""
    hay = "".join(str(it.get(k) or "") for k in ("clause", "source", "raw"))
    clause = str(it.get("clause") or "")
    tail = ""
    if body and clause:
        i = body.find(clause)
        if i >= 0:
            tail = body[i + len(clause): i + len(clause) + 60]
    # 「同一阈值」只能看**紧邻后缀**：本句本身必然含该阈值，拿它判等于恒真，
    # 相邻阈值的（行/条/次限制，72 小时的分段拼接）就会串到 7 天上。
    pool = tail or hay
    flat = re.sub(r"\s+", "", pool)
    forms = {re.sub(r"\s+", "", str(it.get("raw") or "")),
             re.sub(r"\s+", "", f"{it.get('value') or ''}{it.get('unit') or ''}")}
    same = any(f and f in flat for f in forms)
    # 判定词要连后缀一起看（「拼接」常写在下一分句），但「同一阈值」只看后缀。
    hay += tail
    if any(w in hay for w in _REJECT):
        return "reject"
    if same and any(w in hay for w in _HANDLE):
        return "handle"
    if it.get("kind") == "range":
        return "hard"
    if any(w in hay for w in _HARD):
        return "hard"
    return "unknown"
