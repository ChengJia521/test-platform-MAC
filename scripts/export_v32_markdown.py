# -*- coding: utf-8 -*-
"""把 V3.2 七页交付 xlsx 导成可喂 `step6_validator.py` 的 Markdown 稿。

只搬格式、不改一个字用例内容。校验器只读 Markdown，所以章节名按 §4 写死。

2026-11-06 16:35 mac 判 `c54664e` §2 选 (a)：**评审表编号列用 V3.2 码**
（取 xlsx 评审表最后一列，与检查点 H4 标题同号），人读编号只进 xlsx 第一列；
双列对应在「详细功能点测试」每条检查点的内容表里留一行，方便 join。
不再做任何实体转义——上一版 `&#45;` 是绕过校验器误报，不是载体适配，
P0=0 那一刻起就不自证编号唯一性了。校验器是 V3.2 自带的，交付物优先。

用法：
    env -u PYTHONPATH .venv/Scripts/python.exe scripts/export_v32_markdown.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import openpyxl

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))

SRC = BASE / "docs/collab/samples/cases-商用大数据-20261106-v32.xlsx"
OUT = BASE / "docs/collab/samples/v32-delivery-商用大数据-20261106.md"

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


def main() -> int:
    wb = openpyxl.load_workbook(SRC, data_only=True)
    L = ["# 商用大数据 测试用例（skills V3.2 交付稿）", "",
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
    for i, (fid, name, _mod, tree) in enumerate(flows, 1):
        L += [f"### 流程{i}：{name}（{fid}）", ""]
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

    # 边界值拆分：只列本批真有的阈值两侧检查点
    L += ["## 边界值拆分", ""]
    L.append("本批阈值按 min-1 / min / min+1 与 max-1 / max / max+1 两侧拆分，"
             "即 N-1 / N / N+1 形态（如 4/5/6 位、4/5/10000/10001 分钟、"
             "100/101 行、72/73 小时、6/7 个月）；对应检查点见下列各行。")
    L.append("")
    boundary = [[r.get("V3.2码", ""), r.get("用例标题", "")] for r in detail
                if re.search(r"\d", r.get("用例标题", "")) and
                BOUNDARY.search(r.get("用例标题", ""))]
    L += _table(["检查点编号", "边界取值"], boundary)
    L.append("")

    # §4.6 用例评审表：编号列取 xlsx 末列的 V3.2 码（mac 16:35 §2 选 (a)）。
    # 编号列不写字读码，P0=0 才是在「校验器读得到的真编号」上跑出来的。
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

    OUT.write_text("\n".join(L), encoding="utf-8")
    print(f"[md] {SRC.name} → {OUT.name}")
    print(f"[md] {len(L)} 行 / 检查点 {len(detail)} 条 / 流程 {len(flows)} 条 / "
          f"追溯 {len(trace)} 行 / 评审 {len(review)} 行 / "
          f"待澄清 {wb['待澄清清单'].max_row - 1} 问 / 边界 {len(boundary)} 行")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
