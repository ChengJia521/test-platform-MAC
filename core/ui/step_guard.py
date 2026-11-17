"""生成产物的静态审计：把「能跑但跑不对」的写法在生成阶段就拦下来。

只做检查与统计，不改脚本（改由翻译器/生成器负责），审计结果进 report，
并有一条单测断言「合成项目整批 0 违规」——防止规则被后续改动悄悄放宽。

三条规则：
- `bare-action`：动作没经过 `_ready()` 等待（页面没渲染完就只能干等 30 秒）；
- `too-long`：单函数平铺 >30 行（读不动，断点也定不到位）；
- `zero-assert`（2026-10-27 新增）：整条用例的**所有步骤**都没有可判定断言。
  只认真正的 `expect(...)` / `assert`：`# TODO: 需人工补断言` 不算，
  「仅可见性兜底」那条 `expect(body).to_be_visible()` 也不算——它是占位，
  不是验证。跑绿≠跑对，零断言的用例必须挡在验收门外。
"""

from __future__ import annotations

import re

# 裸动作：不经过 _ready() 的等待就直接动作，页面没渲染完就只能干等 30 秒。
_BARE = (".click(", ".dblclick(", ".fill(", ".select_option(", ".set_input_files(",
         ".check(", ".uncheck(", ".press(", ".hover(")
# 允许裸调用的上下文：helper 自身实现、以及 helper 内部已经等过的地方。
_EXEMPT = ("def ", "_ready(", "_settle_click", "expect(", "download_info",
           "page.goto(", "page.reload()", "wait_for", "#", "with ")
STATEMENT_MAX_LINES = 30      # 单个函数内平铺代码行上限（超了必须拆 step_NN）

# 断言语句 = `assert` 或任意 `_expect_*` helper 调用。**不逐个列名字**：helper 集
# 每加一个就漏判一次（2026-11-17 实测 _expect_validation_tip/_expect_query_ok/
# _expect_error_region 三个名字没登记，11 条有真断言的用例被误报零断言）。
_ASSERT_LINE = re.compile(r"^(?:assert\s|_?expect\w*\()")
_EXPECT_LINE = re.compile(r"^_?expect\w*\(")


def is_expect_line(line: str) -> bool:
    """这行是不是 expect/`_expect_*` 调用（assert_stats 统计物理行时共用同一口径）。"""
    return bool(_EXPECT_LINE.match(str(line or "").strip()))


_TODO_MARK = "TODO: 需人工补断言"
# 零断言兜底的那一行带这个标记（生成器写入）：可见性占位不算验证。
WEAK_MARK = "zero-assert-fallback"


def audit_body(body: str) -> list[dict]:
    """逐行审计：返回 [{no, text, kind}]，kind 只记可机判的两类。"""
    out = []
    for no, line in enumerate(str(body or "").splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#") or any(k in s for k in _EXEMPT):
            continue
        for bare in _BARE:
            if bare in s:
                out.append({"no": no, "text": s[:120], "kind": "bare-action",
                            "detail": f"动作 {bare} 未经过 _ready() 等待"})
                break
    return out


def audit_function(body: str, name: str = "") -> list[dict]:
    """单函数平铺行数超限（>30 行）也算违规：读不动、断点也定不到位。"""
    n = len([ln for ln in str(body or "").splitlines()
             if ln.strip() and not ln.strip().startswith("#")])
    if n > STATEMENT_MAX_LINES:
        return [{"no": 0, "text": f"{name}: {n} 行", "kind": "too-long",
                 "detail": f"单函数平铺 {n} 行 > {STATEMENT_MAX_LINES}，需拆 step_NN"}]
    return []


def has_judgeable_assert(body: str) -> bool:
    """这段函数体里有没有「真断言」。

    `# TODO: 需人工补断言` 只是注释；带 WEAK_MARK 的可见性兜底是占位——
    两者都不算，否则「零断言硬拦」会被自己生成的兜底语句架空。
    """
    for line in str(body or "").splitlines():
        s = line.strip()
        if not _ASSERT_LINE.match(s):
            continue
        if _TODO_MARK in s or WEAK_MARK in s:
            continue
        return True
    return False


# 显式 skip 的用例不参与「零断言硬拦」：预期未定（【待确认】）或缺数据文件时
# 生成器会标 skip，这种用例本来就不该执行，不该再报一条违规。
_SKIP_DEC = re.compile(r"@pytest\.mark\.skip[^\n]*\n(?:@[^\n]*\n)*def (test_\w+)")


def _skipped_tests(script: str) -> set[str]:
    return set(_SKIP_DEC.findall(str(script or "")))


def _functions(script: str) -> dict[str, str]:
    """{函数名: 函数体}，覆盖模块级 def（step 函数与测试函数都在这一层）。"""
    out: dict[str, str] = {}
    for m in re.finditer(r"^def (\w+)\(.*?\n((?:.|\n)*?)(?=^def |\Z)",
                         str(script or ""), re.M):
        out[m.group(1)] = m.group(2)
    return out


def audit_asserts(script: str) -> list[dict]:
    """零断言硬拦：测试函数自身 + 它调用的每个 step 函数都没有真断言 → 违规。

    追加式断言（`expected_to_assertion` 回填）落在 step 函数里，所以必须顺着
    `_run_step("01", "…", _step_04_01, page)` 把 step 函数体一起看，只看测试函数
    本身会漏判（测试函数只有 goto + 逐步调用）。
    """
    fns = _functions(script)
    skipped = _skipped_tests(script)
    rows: list[dict] = []
    for name, body in fns.items():
        if not name.startswith("test_") or name in skipped:
            continue
        called = re.findall(r"_run_step\(\s*\"[^\"]*\",\s*\"[^\"]*\",\s*(\w+)", body)
        blocks = [body] + [fns.get(fn, "") for fn in called]
        if any(has_judgeable_assert(b) for b in blocks):
            continue
        rows.append({"no": 0, "text": name, "kind": "zero-assert", "fn": name,
                     "detail": (f"整条用例 {len(called)} 个步骤都没有可判定断言"
                                "（TODO 注释与可见性兜底都不算）")})
    return rows


def audit(script: str) -> dict:
    """整脚本审计汇总：{"violations": [...], "counts": {...}, "ok": bool}。"""
    rows = []
    # 只看测试函数体（helpers 里允许裸调用：它们自己就是等待实现）。
    for m in re.finditer(r"^def (test_\w+)\(.*?\n((?:.|\n)*?)(?=^def |\Z)",
                         str(script or ""), re.M):
        fn, body = m.group(1), m.group(2)
        rows += [{**r, "fn": fn} for r in audit_body(body)]
        rows += [{**r, "fn": fn} for r in audit_function(body, fn)]
    rows += audit_asserts(script)
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["kind"]] = counts.get(r["kind"], 0) + 1
    return {"violations": rows, "counts": counts, "ok": not rows}
