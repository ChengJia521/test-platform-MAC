"""断言四类口径统计（从 script_generator.py 拆出，单文件 ≤300 行）。

它只数「生成出来的东西」，不做翻译——放这里是为了让生成器专注组装，
统计口径变了也只改这一个文件。
"""

from __future__ import annotations

from core.ui import step_guard as _guard


def assert_stats(script: str, items: list[dict]) -> dict:
    """断言口径（2026-10-27 统一，消除「152 条 expect」与「303 条预期」的歧义）。

    按**预期条目**分四类，四者之和 = `total`：
    - `det`：确定性规则转出的强断言（有字面量真值）；
    - `llm`：LLM 回填的断言（其中 `llm_weak` 条是结构弱断言）；
    - `weak`：由本步动作推导的结构断言（如「刚填过的字段非空」）；
    - `todo`：仍待人工，每条都在脚本里注明原因。

    `expect_lines` 是脚本里以 `expect(` 开头的**物理行**数，等于
    `det + llm + weak + weak_fallback + scenario`：
    - `weak_fallback`：整条用例一条断言都转不出时的可见性占位（审计不算验证，
      正常情况下应为 0——为 0 说明 zero-assert 硬拦没有需要兜底的用例）；
    - `scenario`：上传主流程 parametrize 的场景断言（数据文件维度，不是用例预期）。

    所以「expect 行数 ≠ 断言条数」是正常的：todo 条目不产生 expect 行（只留注释）。
    """
    lines = str(script or "").splitlines()
    # `_expect_value(...)` 也是断言（容错比较后仍抛 AssertionError），2026-10-28 起
    # 字段取值断言改走它，计数必须一起算，否则 det 与 expect 行数对不上。
    # `_expect_any_text(...)`（数据依赖的「结果区有反馈」弱断言）同理。
    expect_lines = sum(1 for ln in lines
                       if ln.strip().startswith(("expect(", "_expect_value(",
                                                 "_expect_value_len(",
                                                 "_expect_any_text(",
                                                 "_expect_time_range(")))
    fallback = sum(1 for ln in lines if _guard.WEAK_MARK in ln
                   and ln.strip().startswith("expect("))
    # 观察类步骤（「查看某某」）的数：它们不产 TODO 也不产断言，单列出来，
    # 否则「TODO 从 91 降到 11」看不出少掉的 80 条去哪了（会不会被静默吞了）。
    observe = sum(1 for ln in lines if ln.strip().startswith("_observe(page,"))
    g = lambda k: sum((it.get("assert_stats") or {}).get(k, 0) for it in items)  # noqa: E731
    det, llm, weak, todo = g("assert_det"), g("assert_llm"), g("assert_weak"), g("assert_todo")
    total, llm_weak = g("assert_total"), g("assert_llm_weak")
    judgeable = total - todo
    return {
        "total": total, "det": det, "llm": llm,
        "weak": weak, "llm_weak": llm_weak, "todo": todo,
        "judgeable": judgeable,
        "coverage": round(judgeable / total, 4) if total else 0.0,
        "expect_lines": expect_lines,
        "weak_fallback": fallback,
        "observe": observe,
        "scenario": max(expect_lines - det - llm - weak - fallback, 0),
        "cases_without_assert": [it["title"] for it in items
                                 if not it.get("has_assert")],
        "note": ("按预期条目：total=det+llm+weak+todo；"
                 "expect 行=det+llm+weak+weak_fallback+scenario；"
                 "weak 是结构断言（不断文案），不冒充强断言"),
    }
