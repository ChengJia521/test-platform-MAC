"""预期可判定性审计：这批用例的预期，有多少句能翻成断言、翻不出的卡在哪。

为什么需要这个工具（2026-11-03）：断言翻译层的结论只在**生成脚本之后**才看得见，
那时改预期已经晚了（要么人工补断言，要么让 TODO 进统计）。要调口径、要判断
「这次改动到底救回几句」，必须先离线看到逐句判定结果。

用法：
    python scripts/audit_expect_judgeable.py <run目录或xlsx> [项目名]

输出：类别分布（text/value/weak/todo…）+ TODO 原因聚类 + 样例 + G11 守卫命中。
只读，不改任何数据。

注意口径：这里走的是 `assertion_rules._deterministic`（纯句式确定性链），
**不含 LLM 缓存层**。所以 todo 数会高于真机（真机还有缓存命中 + 覆盖行），
用来比「改动前后」的相对变化，不要拿去当交付数字。
"""

from __future__ import annotations

import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import openpyxl  # noqa: E402

from core.ui import assertion_cache as cache  # noqa: E402
from core.ui import assertion_rules as rules  # noqa: E402
from core.ui.assertion_tokens import split_expect  # noqa: E402
from core.ui.automatable import split_steps  # noqa: E402


def read_cases(path: str) -> list[dict]:
    """读用例：每行带所在 sheet（= 模块名），列名按表头定位。

    只认「用例标题 + 预期结果」两列都在的用例页：交付稿的说明/追溯/评审等
    附加页不是用例，混进来会把分母灌水（2026-11-10 实测 383 条被读成 863 条，
    可判定率直接失真）。
    """
    wb = openpyxl.load_workbook(path, data_only=True)
    rows: list[dict] = []
    for ws in wb.worksheets:
        head = [str(c.value or "").strip() for c in ws[1]]
        idx = {h: i for i, h in enumerate(head)}
        if "用例标题" not in idx or "预期结果" not in idx:
            continue
        for r in ws.iter_rows(min_row=2, values_only=True):
            if not any(r):
                continue

            def get(key, _r=r, _i=idx):
                return str(_r[_i[key]] or "") if key in _i else ""

            title, expect = get("用例标题"), get("预期结果")
            if not title and not expect:
                continue

            rows.append({"module": ws.title, "title": get("用例标题"),
                         "steps": get("测试步骤"), "expect": get("预期结果")})
    return rows


def audit(xlsx: str, project: str) -> dict:
    cases = read_cases(xlsx)
    stats: Counter = Counter()
    todo_why: Counter = Counter()
    samples: list[tuple[str, str, str]] = []

    with cache.use(project):
        for case in cases:
            steps = split_steps(case["steps"])
            lines = split_expect(case["expect"])
            if not lines:
                stats["无预期"] += 1
                continue
            for i, line in enumerate(lines):
                step = steps[i] if i < len(steps) else (steps[-1] if steps else "")
                code, kind, _note = rules._deterministic(
                    line, case["module"], step)
                stats[kind] += 1
                if kind == "todo":
                    why = ""
                    if "（" in code and "）" in code:
                        why = code[code.index("（") + 1:code.rindex("）")]
                        why = why.split("｜")[0]
                    todo_why[why] += 1
                    samples.append((case["title"][:22], line[:56], why[:30]))

    return {"cases": len(cases), "lines": sum(stats.values()),
            "stats": dict(stats), "why": todo_why.most_common(12),
            "samples": samples[:12]}


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        raise SystemExit(2)
    target = args[0]
    project = args[1] if len(args) > 1 else "商用大数据"
    xlsx = os.path.join(target, "input.xlsx") if os.path.isdir(target) else target
    if not os.path.exists(xlsx):
        raise SystemExit(f"找不到用例文件：{xlsx}")

    res = audit(xlsx, project)
    print(f"用例 {res['cases']} 条，预期句 {res['lines']} 句")
    print("类别分布：", res["stats"])
    todo = res["stats"].get("todo", 0)
    print(f"\nTODO 句 {todo} 条（占比 "
          f"{todo * 100 // max(1, res['lines'])}%），原因分布：")
    for why, n in res["why"]:
        print(f"  {n:3d}  {why}")
    print("\n前 12 条 TODO 样例：")
    for title, line, why in res["samples"]:
        print(f"  [{title}] {line}  ← {why}")

    from core.generator import expect_guard
    guard = expect_guard.scan(read_cases(xlsx))
    print(f"\nG11 守卫命中 {guard['hit']} 句：{guard['by_code']}")
    for it in guard["items"][:5]:
        print(f"  {it['code']} [{it['title']}] 第{it['line']}句「{it['text']}」")


if __name__ == "__main__":
    main()
