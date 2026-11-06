# -*- coding: utf-8 -*-
"""把 V3.2 七页交付 xlsx 导成可喂 `step6_validator.py` 的 Markdown 稿。

只搬格式、不改一个字用例内容。校验器只读 Markdown，所以章节名按 §4 写死；
项目名、输入/输出路径、标题全部参数化，任何项目共用同一份导出逻辑。

编号口径（mac 16:35 §2 选 (a)）：评审表编号列取 xlsx 末列的 V3.2 码，与检查点
H4 同号；人读编号只进每条检查点的内容表。全稿不做任何实体转义，P0=0 必须
是在校验器读得到的真编号上跑出来的。

用法：
    env -u PYTHONPATH .venv/Scripts/python.exe scripts/export_v32_markdown.py
    ... scripts/export_v32_markdown.py --src <xlsx> --out <md> [--title <项目名>]
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import openpyxl

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))

# 默认路径也用通配找，脚本里不出现任何项目名；换项目请直接传 --src/--out。
_SAMPLES = BASE / "docs/collab/samples"
SRC = next(iter(sorted(_SAMPLES.glob("cases-*-v32.xlsx"))),
           _SAMPLES / "cases-v32.xlsx")
OUT = next(iter(sorted(_SAMPLES.glob("v32-delivery-*.md"))),
           _SAMPLES / "v32-delivery.md")

BOUNDARY = re.compile(r"边界|上限|下限|临界|超长|最小值|最大值")


def _c(v) -> str:
    s = "" if v is None else str(v)
    return s.replace("|", "\\|").replace("\r\n", "\n").replace("\n", "<br>").strip()


def _rows(wb, name: str) -> list[list[str]]:
    ws = wb[name]
    return [[_c(ws.cell(r, c).value) for c in range(1, ws.max_column + 1)]
            for r in range(2, ws.max_row + 1)]


def _dicts(wb, name: str) -> list[dict]:
    ws = wb[name]
    head = [str(ws.cell(1, c).value or "").strip()
            for c in range(1, ws.max_column + 1)]
    return [{h: _c(ws.cell(r, c).value) for c, h in enumerate(head, 1) if h}
            for r in range(2, ws.max_row + 1)]


def _table(head: list[str], rows: list[list[str]]) -> list[str]:
    out = ["| " + " | ".join(head) + " |",
           "|" + "|".join(["---"] * len(head)) + "|"]
    for row in rows:
        out.append("| " + " | ".join((row + [""] * len(head))[:len(head)]) + " |")
    return out


def project_of(wb) -> str:
    """项目名只从文档信息「依据需求」行取，取不到退回文件名，不猜。"""
    ws = wb["文档信息"]
    for r in range(2, ws.max_row + 1):
        m = re.search(r"项目：([^）)]+)", str(ws.cell(r, 2).value or ""))
        if m:
            return m.group(1).strip()
    return ""


def export(src: str | Path, out: str | Path, title: str = "") -> int:
    src, out = Path(src), Path(out)
    wb = openpyxl.load_workbook(src, data_only=True)
    name = title or project_of(wb) or src.stem
    L = [f"# {name} 测试用例（skills V3.2 交付稿）", "",
         "> 双列编号在 xlsx 交付稿里：第一列人读编号「模块码-三位序号」，"
         "最后一列 V3.2 码。本 Markdown 是校验器载体，评审表编号列用 V3.2 码"
         "（与检查点标题同号），人读编号只出现在每条检查点的内容表里，供双向反查。", ""]

    # §1 文档信息（检索摘要行单独成节）
    doc = _rows(wb, "文档信息")
    L += ["## 文档信息", ""]
    L += [f"- {k}：{v}" for k, v, _s in doc if not k.startswith("检索摘要·")]
    L += ["", "## 知识库检索摘要", ""]
    L += _table(["类型", "摘要", "来源"],
                [[k.split("·", 1)[1], v, s] for k, v, s in doc
                 if k.startswith("检索摘要·")])
    L.append("")

    # §4.3 需求追溯表（覆盖说明里带机器码，供校验器 check3 判「每行有编号」）
    trace = _rows(wb, "需求追溯表")
    L += ["## 需求追溯表", ""]
    L += _table(["需求段落/标题", "用例编号范围", "覆盖说明"], trace)
    L.append("")

    # §4.4 核心流程
    L += ["## 核心流程测试", ""]
    flows = _rows(wb, "核心流程")
    for i, (fid, fname, _mod, tree) in enumerate(flows, 1):
        L += [f"### 流程{i}：{fname}（{fid}）", ""]
        steps = [s for s in tree.split("<br>") if s.strip()]
        L += _table(["序号", "操作 → 预期"],
                    [[str(j), s] for j, s in enumerate(steps, 1)])
        L.append("")

    # §4.5 详细功能点：H4 标题用 V3.2 码（CASE_ID_IN_TITLE 硬要求）
    L += ["## 详细功能点测试", ""]
    detail = _dicts(wb, "用例明细")
    for row in detail:
        vid = row.get("V3.2码", "")
        short = re.sub(r"^【[^】]+】", "", row.get("用例标题", "")).strip()
        L += [f"#### {vid} {short[:40]}", ""]
        pairs = [
            ["人读编号 / 模块", f"{row.get('用例编号','')} / {row.get('模块','')}"],
            ["页面菜单", row.get("页面菜单", "")],
            ["前置条件", row.get("前置条件", "")],
            ["测试步骤", row.get("测试步骤", "")],
            ["预期结果", row.get("预期结果", "")],
            ["优先级 / 类型", f"{row.get('优先级','')} / {row.get('类型','')}"],
            ["关联流程 / 关联待澄清",
             f"{row.get('关联流程','') or '—'} / {row.get('关联待澄清','') or '—'}"],
            ["备注 / V3.2码", f"{row.get('备注','')} / {vid}"],
        ]
        L += _table(["项", "内容"], pairs)
        L.append("")

    # 边界值拆分：只列本批真有的阈值两侧检查点，举例从本批标题派生，不写死项目数值
    L += ["## 边界值拆分", ""]
    L.append("本批阈值按 min-1 / min / min+1 与 max-1 / max / max+1 两侧拆分，"
             "即 N-1 / N / N+1 形态；对应检查点见下列各行（数值均取自本批用例标题）。")
    L.append("")
    boundary = [[r.get("V3.2码", ""), r.get("用例标题", "")] for r in detail
                if re.search(r"\d", r.get("用例标题", "")) and
                BOUNDARY.search(r.get("用例标题", ""))]
    L += _table(["检查点编号", "边界取值"], boundary)
    L.append("")

    # §4.6 用例评审表：编号列取 xlsx 末列的 V3.2 码（mac 16:35 §2 选 (a)）
    L += ["## 用例评审表", ""]
    review = []
    for r in _rows(wb, "用例评审表"):
        r = (r + [""] * 6)[:6]
        review.append([r[5]] + r[1:5])
    L += _table(["编号", "名称", "优先级", "类型", "标签"], review)
    L.append("")

    # §4.7 矩阵自检
    L += ["## 通用覆盖矩阵自检", ""]
    L += _table(["维度", "本技能是否触发", "已覆盖/待澄清", "备注"],
                _rows(wb, "通用覆盖矩阵自检"))
    L.append("")

    # §7 文末待澄清清单
    L += ["## 待澄清清单", ""]
    L += _table(["编号", "待确认问题", "关联用例"], _rows(wb, "待澄清清单"))
    L.append("")

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(L), encoding="utf-8")
    print(f"[md] {src.name} → {out.name}")
    print(f"[md] {len(L)} 行 / 检查点 {len(detail)} 条 / 流程 {len(flows)} 条 / "
          f"追溯 {len(trace)} 行 / 评审 {len(review)} 行 / "
          f"待澄清 {wb['待澄清清单'].max_row - 1} 问 / 边界 {len(boundary)} 行")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="V3.2 七页稿 → Markdown")
    ap.add_argument("--src", default=str(SRC), help="输入 xlsx")
    ap.add_argument("--out", default=str(OUT), help="输出 md")
    ap.add_argument("--title", default="", help="文档标题里的项目名（缺省从文档信息取）")
    a = ap.parse_args(argv)
    return export(a.src, a.out, a.title)


if __name__ == "__main__":
    raise SystemExit(main())
