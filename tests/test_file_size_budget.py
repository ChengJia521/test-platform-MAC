"""文件体量闸：`core/`、`web/` 与 `scripts/`（不含 archive/）每个 .py 都 ≤550 行
（单文件上限的机械保证）；400 行是软警报（提醒按职责拆分），不做硬断言。

2026-12-03 扫描根加入 `scripts/`：盲区里藏着 `repair_six_dims.py`（425 行），
拉进来才看得见。`scripts/archive/` 是一次性交付的归档区，不再当活代码约束。

为什么要有它：约定「单文件上限」此前只写在文档里，靠自觉。结果 `selectors.py`
悄悄长到 449 行、`recon_collect.py` 480 行、`script_steps.py` 365 行——都是改了几次
之后没人再复核。有了这条例行检查，新增文件一开始就长不胖，老文件每拆一个就从
`DEBT` 里删一行，删完就是零。

口径：`DEBT` 是**显式欠债清单**（文件 → 大致规模），只许减不许增：
- 清单外的文件 >550 → 红（正是要拦的）；
- 清单内的文件已经 ≤550 → 也红（拆完了不删行，等于给自己留额度）。
- 400~550 之间的文件不算违规，但建议按职责拆分（软警报，见 `SOFT_LIMIT`）。

2026-11-12 由 300 放宽到 400：300 逼出过「为压行而压行」的反模式（拆分要有目的，
凑数压缩不要），上限的作用是拦失控巨石，不是逼人抠注释。
2026-12-19 用户批准由 400 放宽到 550（400 保留为软警报）：原欠债清单里仅剩的
`repair_six_dims.py`（430 行）回到软警报区间，清单清空；后续再出现 >550 的文件
必须先按职责拆分，不得靠压缩行数硬塞。
"""

from __future__ import annotations

import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIMIT = 550          # 硬上限：超过即红
SOFT_LIMIT = 400    # 软警报：建议按职责拆分，不做硬断言

# 待拆清单：当前为空（原 scripts/repair_six_dims.py 430 行已回到软警报区间）。
# 值只写「当前规模量级」，不写精确行数——精确值会让每次改动都要改测试。
DEBT: dict[str, int] = {}


def _lines(p: str) -> int:
    with open(p, encoding="utf-8") as fh:
        return sum(1 for _ in fh)


def _py_files() -> list[str]:
    out: list[str] = []
    for pkg in ("core", "web", "scripts"):
        for dirpath, dirs, files in os.walk(os.path.join(ROOT, pkg)):
            if "__pycache__" in dirpath:
                continue
            if pkg == "scripts" and "archive" in dirs:
                dirs.remove("archive")
            for fn in files:
                if fn.endswith(".py"):
                    out.append(os.path.join(dirpath, fn))
    return out


def test_no_file_outside_debt_exceeds_limit():
    over = {}
    for p in _py_files():
        rel = os.path.relpath(p, ROOT).replace("\\", "/")
        n = _lines(p)
        if n > LIMIT and rel not in DEBT:
            over[rel] = n
    assert not over, ("这些文件超过 %d 行且不在欠债清单里：拆开，或（确认合理时）"
                      "显式记账。%s" % (LIMIT, dict(sorted(over.items())[:5])))


def test_debt_entries_are_still_over_limit():
    """拆完的文件必须从清单里删掉，否则清单会变成「允许长胖的额度」。"""
    stale = [rel for rel in DEBT
             if not os.path.isfile(os.path.join(ROOT, rel.replace("/", os.sep)))
             or _lines(os.path.join(ROOT, rel.replace("/", os.sep))) <= LIMIT]
    assert not stale, "这些文件已经 ≤%d 行（或已不存在），请从 DEBT 里删掉：%s" % (
        LIMIT, stale[:6])


def test_debt_values_are_plausible():
    """清单值只用于人工估算，写错了会导致「看起来还剩很多」的错觉。"""
    for rel, approx in DEBT.items():
        p = os.path.join(ROOT, rel.replace("/", os.sep))
        assert isinstance(approx, int) and approx > LIMIT, "%s 的记账值不合理" % rel
        assert abs(_lines(p) - approx) <= max(200, approx // 4), (
            "%s 实际 %d 行，与记账 %d 差得太多，请更新" % (rel, _lines(p), approx))


def test_soft_limit_files_are_reported_not_failed():
    """400 行以上只是软警报：报告出来提醒按职责拆分，但不算硬违规。"""
    over_soft = {}
    for p in _py_files():
        rel = os.path.relpath(p, ROOT).replace("\\", "/")
        n = _lines(p)
        if SOFT_LIMIT < n <= LIMIT:
            over_soft[rel] = n
    assert isinstance(over_soft, dict)   # 只登记不断言；硬闸由上面的 LIMIT 测试负责
