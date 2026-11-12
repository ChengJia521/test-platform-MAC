"""A~I 查漏测审计：读交付稿 → 逐模块核对九维必测项 → 出缺口清单。

这是「不漏测」唯一的客观证据来源。可判定率回答的是「写下的预期能不能判」，
本脚本回答的是「该写的有没有写」——两件事，缺一件都过不了评审。

用法：
  python scripts/audit_coverage.py --project <项目> [--cases <xlsx>] [--out <md>]

缺省读取 `data/projects/<项目>/cases/ui/` 下最新一份交付稿；报告默认写到
`data/projects/<项目>/reports/cover-matrix-<日期>.md`。

退出码：0 = 无缺口；1 = 有缺口（供 CI 卡口用，不影响人工查看）。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import glob
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.generator import cover_matrix as cm          # noqa: E402

_CASE_COLS = ("用例标题", "测试步骤", "预期结果", "备注")
_SEP = re.compile(r"\s*(?:>|→|/|＞)\s*")


def _group_of(sheet: str, page: str) -> str:
    """分组粒度：优先「页面菜单」末段，退回 sheet 名。

    交付稿常把整稿合并成一个 sheet（V3.2 格式就是），按 sheet 分组会得到
    「1 个模块全维度命中 → 0 缺口」的假绿（2026-11-12 实测 388 条 0 缺口）。
    评审真正要看的是「哪个页面漏了」，所以按页面菜单末段分组。
    """
    parts = [p for p in _SEP.split(str(page or "").strip()) if p.strip()]
    if parts:
        return parts[-1].strip()
    return sheet


def read_cases(path: str) -> list[dict]:
    """读用例页。只认带「用例标题 + 预期结果」的页——说明/追溯/评审页混进来
    会把分母灌水。"""
    import openpyxl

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

            def col(name, _r=r, _i=idx):
                return str(_r[_i[name]] or "") if name in _i and _i[name] < len(_r) else ""

            if not col("用例标题") and not col("预期结果"):
                continue
            rec = {"模块": _group_of(ws.title, col("页面菜单"))}
            for name in _CASE_COLS:
                rec[name] = col(name)
            rec["页面菜单"] = col("页面菜单")
            rows.append(rec)
    return rows


def latest_cases(project: str) -> str:
    base = os.path.join("data", "projects", project, "cases", "ui")
    files = [f for f in glob.glob(os.path.join(base, "*.xlsx"))
             if not f.endswith("-result.xlsx")]
    if not files:
        raise SystemExit("找不到交付稿：%s" % base)
    return max(files, key=os.path.getmtime)


def render(project: str, src: str, rows: list[dict], stat: dict, gaps: list) -> str:
    today = _dt.date.today().isoformat()
    lines = [
        "# 通用覆盖矩阵自检（A~I）— %s %s" % (project, today),
        "",
        "- 来源：`%s`" % src.replace("\\", "/"),
        "- 模块 %d 个，用例 %d 条" % (stat["modules"], sum(r["count"] for r in rows)),
        "- 触发维度缺口共 **%d 项**" % stat["miss_total"],
        "",
        "## 一、按维度汇总",
        "",
        "| 维度 | 触发模块数 | 必测项命中/应测 | 缺口项 |",
        "|---|---|---|---|",
    ]
    for code in cm.DIM_ORDER:
        d = stat["per_dim"][code]
        name = cm.DIMS[code]["name"]
        if code in ("H", "I"):
            lines.append("| %s %s | — | 需外部输入（OpenAPI / 性能 SLA），本次不判定 | — |"
                         % (code, name))
            continue
        total = d["items"]
        lines.append("| %s %s | %d | %d/%d | %d |"
                     % (code, name, d["on"], total - d["miss"], total, d["miss"]))
    table = cm.block(rows).split("\n")
    if table and table[0].startswith("## "):      # block() 自带标题，报告里会重复
        table = table[2:]
    lines += ["", "## 二、模块 × 维度打勾表", ""] + table + [""]
    if gaps:
        lines += ["## 三、缺口清单（按缺项数降序）", ""]
        for mod, code, miss in gaps:
            lines.append("- **%s** · %s %s：缺 %s"
                         % (mod, code, cm.DIMS[code]["name"], "、".join(miss)))
        lines.append("")
    else:
        lines += ["## 三、缺口清单", "", "无缺口。", ""]
    lines += [
        "## 四、判据与边界（评审可复核）",
        "",
        "- **触发**：模块内任一条用例文本命中该维触发词，即认为该维在此模块激活。",
        "- **已覆盖**：模块内任一条用例命中该必测项的信号词。",
        "- **缺口**：触发器激活但 0 命中。只说明「这批用例里找不到」，不等于产品有缺陷，"
        "也不自动生成用例——先登记，由人定。",
        "- H 接口契约需 OpenAPI 输入、I 非功能需性能 SLA，二者一律不判定，不造假缺口。",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="A~I 查漏测审计")
    ap.add_argument("--project", required=True)
    ap.add_argument("--cases", default=None, help="交付稿 xlsx；缺省取最新一份")
    ap.add_argument("--out", default=None, help="Markdown 报告输出路径")
    a = ap.parse_args()

    src = a.cases or latest_cases(a.project)
    cases = read_cases(src)
    rows = cm.audit(cases)
    stat = cm.summary(rows)
    gaps = cm.gaps(rows)

    md = render(a.project, src, rows, stat, gaps)
    out = a.out or os.path.join("data", "projects", a.project, "reports",
                                "cover-matrix-%s.md" % _dt.date.today().isoformat())
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(md)

    print("模块 %d，用例 %d，触发维度缺口 %d 项"
          % (stat["modules"], len(cases), stat["miss_total"]))
    for code in cm.DIM_ORDER:
        d = stat["per_dim"][code]
        if d["on"]:
            print("  %s %-8s 触发 %2d 模块 | 命中 %2d/%2d | 缺 %d"
                  % (code, cm.DIMS[code]["name"], d["on"],
                     d["items"] - d["miss"], d["items"], d["miss"]))
    print("报告：%s" % out)
    for mod, code, miss in gaps[:8]:
        print("  缺口 %s · %s：%s" % (mod, code, "、".join(miss)))
    return 0 if not stat["miss_total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
