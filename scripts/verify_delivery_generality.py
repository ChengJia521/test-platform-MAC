# -*- coding: utf-8 -*-
"""交付链路换域验收：两个不同项目跑**同一条**通用管线，全部判据可复算。

为什么单独写：原来的 `verify_generality.py` 验的是 recon → UI 自动化脚本 →
真跑 pytest，跟 V3.2 交付链完全不相交，拿它的绿灯证明不了交付能力可复用。

域 A：仓库里第二个真实项目的存量稿（无 PRD、无流程配置）→ 验「缺输入如实登记」；
域 B：现场合成的全新项目稿（带 PRD 原文页名）→ 验「有出处时页面路径取原文」。
两域都只改参数/数据，不改一行代码；任一判据 FAIL 退出 1。

用法：
    env -u PYTHONPATH .venv/Scripts/python.exe scripts/verify_delivery_generality.py
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
from core.agents.case_agent import spec_io  # noqa: E402

PY = sys.executable
SHEETS = {"文档信息", "用例明细", "核心流程", "需求追溯表",
          "用例评审表", "待澄清清单", "通用覆盖矩阵自检"}
V32 = re.compile(r"[FLDCUXVPNRT ]-\d{2,}")
REAL = BASE / "data/projects/多式联运可视化项目/cases/ui" / \
    "【多式联运可视化项目】-UI测试用例-20261031-2.xlsx"


def _call(args: list[str]) -> tuple[int, str]:
    p = subprocess.run([PY] + [str(a) for a in args], cwd=str(BASE),
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def _synth(root: Path) -> tuple[Path, Path]:
    """合成一个全新项目：3 模块 × 5 条，PRD 里有引号页名。中性词，零业务词进代码。"""
    mods = ["模块甲", "模块乙", "模块丙"]
    cases = []
    for m in mods:
        for i, tag in enumerate(("正向", "正向", "异常", "边界", "异常"), 1):
            cases.append({
                "模块": m, "用例标题": f"【{tag}】{m}第{i}项检查点",
                "前置条件": "1. 环境与版本：未登记\n2. 账号与角色：未登记，需具备该功能的访问权限。",
                "测试步骤": f"1、进入{m}页并执行第{i}项操作。",
                "预期结果": f"1、页面给出第{i}项操作结果提示，列表条数与操作前一致。",
                "优先级": "P1" if i != 3 else "P0",
                "备注": "提示文案需求未写，以实测为准" if i % 2 else "",
                "页面菜单": m, "测试结果": "", "截图": "",
            })
    src = root / "synth-cases.xlsx"
    spec_io.write_workbook(cases, str(src), "ui")
    prd = root / "synth-prd.md"
    prd.write_text("## 功能说明\n" + "\n".join(
        f"用户在「{m}页面」完成对应操作；结果在「{m}页面」展示。" for m in mods),
        encoding="utf-8")
    return src, prd


def _checks(out: Path, mapf: Path, md: Path, other_names: list[str]) -> list[tuple]:
    import openpyxl
    wb = openpyxl.load_workbook(out, data_only=True)
    rows = [(str(wb[s].cell(r, c).value or ""))
            for s in wb.sheetnames for r in range(1, wb[s].max_row + 1)
            for c in range(1, wb[s].max_column + 1)]
    blob = "\n".join(rows)
    detail = wb["用例明细"]
    head = [str(detail.cell(1, c).value or "") for c in range(1, detail.max_column + 1)]
    j = head.index("V3.2码") + 1
    vids = [str(detail.cell(r, j).value or "") for r in range(2, detail.max_row + 1)]
    rc_t, trace = _call([BASE / "scripts/check_sheet_traceability.py", out, mapf])
    rc_v, valid = _call([BASE / "data/standards/v32_export/scripts"
                         "/step6_validator.py", md])
    p0 = re.search(r"P0 阻塞:\s*(\d+)", valid)
    p0 = int(p0.group(1)) if p0 else -1
    four = re.search(r"①F-码非functional=(\d+).*?②未登记=(\d+)"
                     r".*?③含提示未挂=(\d+).*?④重复问=(\d+)", trace)
    results = [
        ("7 页形态", set(wb.sheetnames) == SHEETS and len(wb.sheetnames) == 7,
         str(wb.sheetnames)),
        ("双列编号合法且唯一", bool(vids) and all(V32.fullmatch(x) for x in vids)
         and len(set(vids)) == len(vids),
         f"{len(vids)} 条 / 匹配 {sum(bool(V32.fullmatch(x)) for x in vids)} / 唯一 {len(set(vids))}"),
        ("页间追溯 15/15 + 硬校验 5/5",
         rc_t == 0 and "15/15 PASS" in trace and "硬校验 1~5 = 5/5" in trace,
         next((x for x in trace.splitlines() if "SUMMARY" in x), "无")),
        ("§5 四个数全 0", bool(four) and all(x == "0" for x in four.groups()),
         four.group(0) if four else "未解析到"),
        ("step6 P0 = 0", p0 == 0, f"P0={p0} / exit={rc_v}"),
        ("无跨域项目词污染", all(n not in blob for n in other_names),
         "检查 " + "、".join(other_names)),
    ]
    return results


def _domain(label: str, src: Path, prd: Path | None, root: Path,
            other_names: list[str]) -> list[tuple]:
    project = label
    out = root / f"{label}-v32.xlsx"
    md = root / f"{label}.md"
    mapf = root / f"{label}-map.json"
    args = [BASE / "scripts/deliver_v32.py", "--project", project,
            "--input", src, "--out", out, "--md", md, "--map", mapf]
    if prd:
        args += ["--prd", prd]
    rc, log = _call(args)
    print(f"\n=== 域 {label} ===")
    print(f"[cli] exit={rc} / {next((x for x in log.splitlines() if '[deliver] 交付' in x), '')}")
    res = [("通用入口跑通", rc == 0, f"exit={rc}")]
    if out.exists():
        res += _checks(out, mapf, md, other_names)
        cfg = json.loads(mapf.read_text(encoding="utf-8"))
        if prd:
            own = [(m, v["page"]) for m, v in cfg["modules"].items()]
            res.append(("每个模块取自己的 PRD 页名",
                        bool(own) and all("页面" in p and m in p for m, p in own),
                        "、".join(f"{m}→{p}" for m, p in own[:3])))
        else:
            import openpyxl
            wb = openpyxl.load_workbook(out, data_only=True)
            pend = "\n".join(str(wb["待澄清清单"].cell(r, 2).value or "")
                             for r in range(2, wb["待澄清清单"].max_row + 1))
            res.append(("缺输入如实登记（页面/PRD）",
                        "页面/Tab 名" in pend and "PRD 原文" in pend,
                        f"清单 {wb['待澄清清单'].max_row - 1} 问"))
    else:
        print(log[-800:])
    for name, ok, msg in res:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}  {msg}")
    return res


def main() -> int:
    root = Path(tempfile.mkdtemp(prefix="v32-generality-"))
    print(f"[generality] 产物目录 {root}")
    all_res: list[tuple] = []
    if REAL.exists():
        all_res += _domain("多式联运可视化项目", REAL, None, root,
                           ["演示项目乙", "商用大数据"])
    else:
        print(f"[generality] 跳过真实域：找不到 {REAL}")
    src, prd = _synth(root)
    all_res += _domain("演示项目乙", src, prd, root,
                       ["多式联运可视化项目", "商用大数据"])
    bad = [x for x in all_res if not x[1]]
    print(f"\n[generality] SUMMARY {len(all_res) - len(bad)}/{len(all_res)} PASS；"
          f"域数 2；失败 {[x[0] for x in bad]}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
