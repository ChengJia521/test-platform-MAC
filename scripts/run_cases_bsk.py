#!/usr/bin/env python3
"""按交付稿跑只读用例（BSK 通道），把结果写回「测试结果」列。

    python scripts/run_cases_bsk.py --project <项目> --cases <xlsx> [--limit 20]
                                    [--url <被测地址>] [--out <另存路径>]

为什么单独一个入口：执行不改生成逻辑，只做「分诊 → 跑可执行 → 回写」，
跑完的 xlsx 另存一份（`-result.xlsx`），原始交付稿不动。
"""
from __future__ import annotations

import argparse
import os
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)

import openpyxl  # noqa: E402

from core import run_bsk  # noqa: E402
from core.ui import assertion_cache  # noqa: E402


def _read(path: str) -> list[dict]:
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
            rows.append({"sheet": ws.title, "row": len(rows) + 2,
                         "用例标题": str(r[idx["用例标题"]] or ""),
                         "测试步骤": str(r[idx.get("测试步骤", 0)] or ""),
                         "预期结果": str(r[idx["预期结果"]] or ""),
                         "页面菜单": str(r[idx.get("页面菜单", 0)] or ""),
                         "模块": ws.title})
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description="跑只读用例（BSK）")
    ap.add_argument("--project", required=True)
    ap.add_argument("--cases", required=True)
    ap.add_argument("--url", default="")
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--out", default="")
    ap.add_argument("--write", action="store_true",
                    help="连写类用例一起跑；跑完按标识删掉自建数据（teardown）")
    a = ap.parse_args()

    base = a.url.strip()
    if not base:
        from core.generator import env_profile
        base = str((env_profile.load(a.project) or {}).get("base_url") or "").rstrip("/")
    if not base:
        print("error: 没有被测地址（--url 或 env_profile.base_url）")
        return 2

    cases = _read(a.cases)
    # 必须设断言缓存上下文：不设会退化成「所有字段都查无此词」，证据闸全 miss，
    # 同一句话在审计里可判定、在这里翻不出（实测字典页 3 句全被判需人工）。
    with assertion_cache.use(a.project):
        items = run_bsk.triage(cases, a.project, allow_write=a.write)
    stat = {}
    for it in items:
        stat[it["state"]] = stat.get(it["state"], 0) + 1
    print("用例 %d 条 → %s" % (len(items),
                              "，".join("%s %d" % (k, v) for k, v in sorted(stat.items()))))
    with assertion_cache.use(a.project):
        done = run_bsk.run(items, a.project, base, limit=a.limit)
    res = {id(x["case"]): x for x in done}

    # 回写：测试结果列（PASS/FAIL/需人工/环境问题）+ 截图列留空待补
    wb = openpyxl.load_workbook(a.cases)
    for ws in wb.worksheets:
        head = [str(c.value or "").strip() for c in ws[1]]
        if "测试结果" not in head:
            continue
        col = head.index("测试结果") + 1
        for r in range(2, ws.max_row + 1):
            title = str(ws.cell(r, head.index("用例标题") + 1).value or "")
            if not title:
                continue
            hit = next((v for k, v in res.items()
                        if v["case"].get("用例标题") == title), None)
            mark = ("%s（%s）" % (hit["result"], hit["why"])) if hit else "需人工（本轮未执行）"
            ws.cell(r, col).value = mark
    out = a.out or os.path.splitext(a.cases)[0] + "-result.xlsx"
    wb.save(out)
    ok = sum(1 for v in done if v["result"] == "PASS")
    dirt = [v for v in done if v.get("cleanup") and "残留" in str(v["cleanup"])]
    print("已执行 %d 条：PASS %d / 其它 %d；结果写入 %s"
          % (len(done), ok, len(done) - ok, out))
    if done:
        print("环境恢复：%d 条写类已 teardown，%d 条脏数据残留"
              % (sum(1 for v in done if v.get("cleanup")), len(dirt)))
        for v in dirt:
            print("  残留 %s：%s" % (v["case"].get("用例标题", "")[:26], v["cleanup"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
