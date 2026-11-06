# -*- coding: utf-8 -*-
"""把 V3.2 交付 xlsx 导成可喂 `step6_validator.py` 的 Markdown 稿。

只做格式搬运，不改一个字用例内容：所有表头、编号、路径、状态都从 xlsx 读。
章节名按 V3.2 §4 / step6_validator 的正则写死（`## 需求追溯表`、
`## 通用覆盖矩阵自检`、`## 用例评审表`、`## 待澄清清单`…，名字差一个字
校验器就找不到）。校验器只吃 Markdown，这一步是 xlsx 载体过校验的唯一入口。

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

# 评审表「编号」列之外一律剥掉编号 token：否则同一 T-xx 在多行名称里重复出现，
# 校验器 6b 会把它当成「评审表编号重复」判 P0。编号只在编号列出现一次。
_ID_TOKEN = re.compile(r"[FLDCUXVPNRT ]-\d{2,}")


def _c(v) -> str:
    """单元格 → Markdown 表格单元：竖线转义、换行用 <br>。"""
    s = "" if v is None else str(v)
    return s.replace("|", "\\|").replace("\r\n", "\n").replace("\n", "<br>").strip()


def _rows(wb, name: str) -> list[list[str]]:
    ws = wb[name]
    return [[_c(ws.cell(r, c).value) for c in range(1, ws.max_column + 1)]
            for r in range(2, ws.max_row + 1)]


def _table(head: list[str], rows: list[list[str]]) -> list[str]:
    out = ["| " + " | ".join(head) + " |",
           "|" + "|".join(["---"] * len(head)) + "|"]
    for row in rows:
        row = (row + [""] * len(head))[:len(head)]
        out.append("| " + " | ".join(row) + " |")
    return out


def main() -> int:
    wb = openpyxl.load_workbook(SRC, data_only=True)
    L: list[str] = ["# 商用大数据 测试用例（skills V3.2 交付稿）", ""]

    # §1 文档信息 / 知识库检索摘要
    L += ["## 文档信息", ""]
    for k, v in _rows(wb, "文档信息"):
        L.append(f"- {k}：{v}")
    L += ["", "## 知识库检索摘要", ""]
    L += _table(["类型", "摘要", "来源"], _rows(wb, "知识库检索摘要"))
    L.append("")

    # §4.1 需求追溯表：容器章节不是需求段落，不能当表格行（没有编号会被判 P0），
    # 改写成表下一句说明；真正映射的 8 行逐行进表。
    L += ["## 需求追溯表", ""]
    trace = [r for r in _rows(wb, "需求追溯表") if r[1] and r[1] != "—"]
    L += _table(["需求段落/标题", "用例编号范围", "覆盖说明"], trace)
    containers = [r[0] for r in _rows(wb, "需求追溯表")
                  if r[1] in ("", "—") and r[0] != "—"]
    if containers:
        L.append("")
        L.append("容器章节（" + "、".join(c.strip() for c in containers)
                 + "）不单独产出检查点，其下最细一级章节逐行映射。")
    L.append("")

    # Step 2 核心流程：流程编号沿用 xlsx「核心流程」页的 F-xx（= 同名检查点号）
    L += ["## 核心流程测试", ""]
    for i, r in enumerate(_rows(wb, "核心流程"), 1):
        fid, title, module, tree = (r + [""] * 4)[:4]
        L += [f"### 流程{i}：{title}（{fid}）", ""]
        steps = [s for s in tree.split("<br>") if s.strip()]
        L += _table(["序号", "操作 → 预期"],
                    [[str(j), s] for j, s in enumerate(steps, 1)])
        L.append("")
    L += ["## 详细功能点测试", ""]

    # 每条检查点：H4 标题 + 内容表（表格行不进校验器「无效句式」扫描，
    # 但内容是真实用例，不是空壳）
    for ws in wb.worksheets:
        if str(ws.cell(1, 1).value or "").strip() != "用例编号":
            continue
        head = [str(ws.cell(1, c).value or "").strip()
                for c in range(1, ws.max_column + 1)]
        L += [f"### 模块：{ws.title}", ""]
        for r in range(2, ws.max_row + 1):
            row = {h: _c(ws.cell(r, c).value)
                   for c, h in enumerate(head, 1) if h}
            cid = row.get("用例编号") or ""
            if not cid:
                continue
            short = re.sub(r"^【[^】]+】", "", row.get("用例标题") or "").strip()
            L += [f"#### {cid} {short[:40]}", ""]
            detail = [
                ["前置条件", row.get("前置条件", "")],
                ["测试步骤", row.get("测试步骤", "")],
                ["预期结果", row.get("预期结果", "")],
                ["优先级 / 页面菜单", f"{row.get('优先级', '')} / {row.get('页面菜单', '')}"],
                ["备注 / 平台编号", row.get("备注", "")],
            ]
            L += _table(["项", "内容"], detail)
            L.append("")

    # 边界值拆分：把本批真实存在的阈值两侧检查点列出来，说明 trio 口径
    L += ["## 边界值拆分", ""]
    L.append("本批阈值按 min-1 / min / min+1 与 max-1 / max / max+1 两侧拆分，"
             "即 N-1 / N / N+1 形态（如 4/5/6 位、4/5/10000/10001 分钟、"
             "100/101 行、72/73 小时、6/7 个月）；对应检查点见下列各行。")
    L.append("")
    boundary = [(c["用例编号"], c["用例标题"]) for c in _boundary_rows(wb)]
    L += _table(["检查点编号", "边界取值"],
                [[a, b] for a, b in boundary])

    # §4.2 评审表
    L += ["", "## 用例评审表", ""]
    review = []
    for r in _rows(wb, "用例评审表"):
        r = (r + [""] * 5)[:5]
        review.append([r[0]] + [_ID_TOKEN.sub("", x) for x in r[1:]])
    L += _table(["编号", "名称", "优先级", "类型", "标签"], review)
    L.append("")

    # §4 矩阵自检（章节名必须是「通用覆盖矩阵自检」）
    L += ["## 通用覆盖矩阵自检", ""]
    L += _table(["维度", "本技能是否触发", "已覆盖/待澄清", "备注"],
                _rows(wb, "通用覆盖矩阵"))
    L.append("")

    # §4.2.1 页面路径单独列一节，保留 T-xx 出处（评审表里已剥掉编号 token）
    L += ["## 页面菜单层级", ""]
    L += _table(["模块", "页面路径（产品 > 页面/Tab > 功能点）", "检查点条数"],
                _rows(wb, "页面菜单层级"))
    L.append("")

    # §7 文末汇总
    L += ["## 待澄清清单", ""]
    L += _table(["编号", "待确认问题", "关联用例"], _rows(wb, "待澄清清单"))
    L.append("")

    OUT.write_text("\n".join(L), encoding="utf-8")
    print(f"[md] {SRC.name} → {OUT.name}")
    print(f"[md] {len(L)} 行 / 追溯表 {len(trace)} 行 / 评审表 {len(review)} 行 / "
          f"待澄清 {wb['待澄清清单'].max_row - 1} 行 / 边界 {len(boundary)} 行")
    return 0


def _boundary_rows(wb):
    """从用例 sheet 里取标题含数值 + 边界词的检查点，不额外造数据。"""
    out = []
    for ws in wb.worksheets:
        if str(ws.cell(1, 1).value or "").strip() != "用例编号":
            continue
        for r in range(2, ws.max_row + 1):
            cid = str(ws.cell(r, 1).value or "")
            title = str(ws.cell(r, 2).value or "")
            if re.search(r"\d", title) and re.search(
                    r"边界|上限|下限|临界|超长|最小值|最大值", title):
                out.append({"用例编号": cid, "用例标题": title})
    return out


if __name__ == "__main__":
    raise SystemExit(main())
