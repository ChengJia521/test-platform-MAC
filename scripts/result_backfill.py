"""执行结果回灌：把真机跑完的用例表读回来，出「该动谁」的可执行产物。

用法：
    .venv/bin/python scripts/result_backfill.py <已填结果的用例.xlsx> [--out-dir 目录]
    .venv/bin/python scripts/result_backfill.py <xlsx> --register 项目名   # 追问进台账
    .venv/bin/python scripts/result_backfill.py -m     # 自检

输入就是平台自己导出的交付稿：人跑完后填「测试结果」（通过/失败/阻塞）和
「备注」（失败原因），其余列不动。所以没有第二套表格格式要维护。

输出三样，对应三种「该动谁」：
    回灌清单.md   ——全部分组 + 待修用例改哪一列（给人裁决）
    缺陷草稿.md   ——疑似缺陷，形状同缺陷单，修好后可直接喂 bug_regression 出回归用例
    （--register）——口径待定的项进项目追问台账，等产品答
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.agents.case_agent import spec_io        # noqa: E402
from core.generator import case_repo              # noqa: E402
from core.generator import result_feedback as rf  # noqa: E402


def _write(path: str, text: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text.rstrip() + "\n")
    return path


def run(path: str, out_dir: str = "", project: str = "", register: str = "") -> dict:
    rows = spec_io.read_workbook(path)
    res = rf.analyse(rows)
    res["source"] = os.path.abspath(path)
    base = out_dir or os.path.dirname(os.path.abspath(path))
    files = [_write(os.path.join(base, "回灌清单.md"), rf.render(res))]
    defects = res["groups"]["疑似缺陷"]
    if defects:
        files.append(_write(os.path.join(base, "缺陷草稿.md"),
                            rf.defect_markdown(defects, project)))
    gaps = rf.questions(res)
    added = 0
    if register and gaps:
        from web import question_store
        state = question_store.register(register, gaps, src="执行回灌")
        added = len({it["question"] for it in state["items"]}
                    & {g["question"] for g in gaps})
    # 结果挂到用例库的条目上：交付稿是一次性的，最后一次跑成什么样只有这里留得住。
    # 库里没有这批用例（还没并入过）就跳过，不硬造条目——空库灌结果等于伪造身份。
    kept = {}
    if project:
        kept = case_repo.record(project, rows, _ver_of(path))
    return {"res": res, "text": rf.render(res), "files": files,
            "questions": gaps, "registered": added, "repo": kept}


def _ver_of(path: str) -> str:
    """批次标识：文件名去掉扩展名（交付稿的版本号就在文件名里）。"""
    return os.path.splitext(os.path.basename(path))[0]



def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="执行结果回灌")
    ap.add_argument("path", nargs="?", help="已填测试结果的 .xlsx")
    ap.add_argument("--out-dir", default="", help="产物目录（默认与 xlsx 同目录）")
    ap.add_argument("--project", default="", help="项目名（写进缺陷草稿抬头）")
    ap.add_argument("--register", default="", metavar="项目",
                    help="把「口径待定」的项登记进该项目的追问台账")
    ap.add_argument("-m", "--self-check", action="store_true")
    args = ap.parse_args(argv)
    if args.self_check or not args.path:
        rf.demo()
        print("自检通过")
        return 0
    if not os.path.isfile(args.path):
        print(f"[回灌] 文件不存在：{args.path}")
        return 2
    got = run(args.path, args.out_dir, args.project, args.register)
    print(got["text"])
    print()
    for f in got["files"]:
        print(f"[产物] {f}")
    if got["questions"]:
        tail = (f"，已登记 {got['registered']} 条到「{args.register}」追问台账"
                if args.register else "，加 --register 项目名 可登记进追问台账")
        print(f"[追问] 口径待定 {len(got['questions'])} 条{tail}")
    repo = got.get("repo") or {}
    if repo.get("recorded"):
        print(f"[用例库] 记下 {repo['recorded']} 条执行结果"
              + (f"；{repo['missing']} 条库里没有对应记录（先把该稿 --project 并入库）"
                 if repo.get("missing") else ""))
    if not got["res"]["total"]:
        print("（没读到用例：表头要有「用例标题」列）")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
