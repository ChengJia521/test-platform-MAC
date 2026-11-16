"""执行结果回灌：把真机跑完的用例表读回来，出「该动谁」的分组清单。

用法：
    .venv/bin/python scripts/result_backfill.py <已填结果的用例.xlsx> [--out 清单.md]
    .venv/bin/python scripts/result_backfill.py -m     # 自检

输入就是平台自己导出的交付稿：人跑完后填「测试结果」（通过/失败/阻塞）和
「备注」（失败原因），其余列不动。所以没有第二套表格格式要维护。

输出只做分组，不改用例：改哪条、提什么单仍由人裁决。
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.agents.case_agent import spec_io        # noqa: E402
from core.generator import result_feedback as rf  # noqa: E402


def run(path: str, out: str = "") -> dict:
    rows = spec_io.read_workbook(path)
    res = rf.analyse(rows)
    res["source"] = os.path.abspath(path)
    text = rf.render(res)
    if out:
        with open(out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    return {"res": res, "text": text}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="执行结果回灌分组")
    ap.add_argument("path", nargs="?", help="已填测试结果的 .xlsx")
    ap.add_argument("--out", default="", help="把清单写成 md")
    ap.add_argument("-m", "--self-check", action="store_true")
    args = ap.parse_args(argv)
    if args.self_check or not args.path:
        rf.demo()
        print("自检通过")
        return 0
    if not os.path.isfile(args.path):
        print(f"[回灌] 文件不存在：{args.path}")
        return 2
    got = run(args.path, args.out)
    print(got["text"])
    if not got["res"]["total"]:
        print("（没读到用例：表头要有「用例标题」列）")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
