# -*- coding: utf-8 -*-
"""编号分配只有一处实现（case_ids.next_case_ids），且交付稿永远不重号。"""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from core.agents.case_agent.case_ids import next_case_ids
from core.agents.case_agent.spec_def import ID_COL, STANDARD_COLS
from scripts.check_case_ids import duplicates, scan
from tests._delivery_utils import delivery_files, is_delivery_file

COL = {h: i for i, h in enumerate(STANDARD_COLS)}


def _save(path, blocks):
    """blocks=[(sheet 名, [编号...], 表头行号)]；表头行号≠1 用来测「表头不在首行」。"""
    wb = Workbook()
    wb.remove(wb.active)
    for name, ids, head in blocks:
        ws = wb.create_sheet(name)
        for h, i in COL.items():
            ws.cell(head, i + 1, h)
        for r, cid in enumerate(ids, start=head + 1):
            ws.cell(r, COL[ID_COL] + 1, cid)
            ws.cell(r, COL["用例标题"] + 1, f"【{cid}】标题")
    wb.save(path)
    return path


def test_takes_global_max_across_sheets():
    wb = Workbook()
    wb.remove(wb.active)
    for name, ids in (("甲", ["UI-001", "UI-005"]), ("乙", ["UI-003", "UI-009"])):
        ws = wb.create_sheet(name)
        for r, cid in enumerate(ids, start=1):
            ws.cell(r, 1, cid)
    assert next_case_ids(wb, "UI", 2) == ["UI-010", "UI-011"]


def test_header_not_in_first_row():
    wb = Workbook()
    wb.remove(wb.active)
    ws = wb.create_sheet("甲")
    ws.cell(4, 1, ID_COL)
    ws.cell(5, 1, "UI-001")
    ws.cell(6, 1, "UI-007")
    assert next_case_ids(wb, "UI", 1) == ["UI-008"]


def test_empty_workbook_starts_at_001():
    assert next_case_ids(Workbook(), "UI", 2) == ["UI-001", "UI-002"]
    assert next_case_ids(Workbook(), "UI", 0) == []


def test_prefixes_and_also_are_isolated():
    wb = Workbook()
    wb.remove(wb.active)
    ws = wb.create_sheet("甲")
    for r, cid in enumerate(["UI-004", "CH-900", "T-01"], start=1):
        ws.cell(r, 1, cid)
    ws.cell(4, 1, "UI-002")
    assert next_case_ids(wb, "UI", 1) == ["UI-005"]
    assert next_case_ids(wb, "CH", 1) == ["CH-901"]
    assert next_case_ids(wb, "T", 1) == ["T-002"]
    # 还没写盘的场景：只靠 also 里的编号算号
    assert next_case_ids(None, "UI", 1, also=["UI-011", "CH-900"]) == ["UI-012"]


def test_append_xlsx_does_not_borrow_next_sheet_range(tmp_path):
    """前一个 sheet 的尾块紧邻后一个 sheet 的头块：追加不能借用后面的号段。"""
    from scripts.case_gap_fill import append_xlsx

    p = _save(str(tmp_path / "d.xlsx"),
              [("模块甲", ["UI-001", "UI-004", "UI-005"], 1),
               ("模块乙", ["UI-006", "UI-007"], 1)])
    assert append_xlsx(p, [{"模块": "模块甲", "用例标题": "边界：100 行上限"}]) == 1
    _, rows = scan(p)
    assert not duplicates(rows), duplicates(rows)
    assert [r[1] for r in rows if r[0] == "模块甲"][-1] == "UI-008"


def _deliveries():
    return delivery_files()


def test_delivery_file_predicate(tmp_path):
    """交付稿判定：目录/文件名约定说了算，新备份命名不会再被扫进来。"""
    ui = tmp_path / "proj" / "cases" / "ui"
    for name in ("【P】-UI测试用例-20261203.xlsx", "【P】-UI测试用例-20261203-v2备份.xlsx",
                 "【P】-UI测试用例-20261203-dryrun.xlsx",
                 "【P】-UI测试用例-20261203-重拍派生页前-2230.xlsx"):
        (ui / name).parent.mkdir(parents=True, exist_ok=True)
        (ui / name).touch()
    ok = {p.name for p in ui.iterdir() if is_delivery_file(p)}
    assert ok == {"【P】-UI测试用例-20261203.xlsx"}
    arch = tmp_path / "proj" / "archive" / "ui" / "old.xlsx"
    arch.parent.mkdir(parents=True)
    arch.touch()
    assert not is_delivery_file(arch)


def test_no_duplicate_ids_in_existing_deliveries():
    """全仓交付稿 0 重号（2026-12-03 逐份回写清零，含多式联运三份）。"""
    files = _deliveries()
    if not files:
        pytest.skip("没有交付稿")
    bad = {}
    for f in files:
        _, rows = scan(str(f))
        d = duplicates(rows)
        if d:
            bad[f"{f.parent.parent.parent.name}/{f.name}"] = sorted(d)[:5]
    assert not bad, bad


def test_structure_map_covers_all_ids_or_ratchet():
    """结构映射/需求追溯表里出现的编号并集必须覆盖全部用例编号。

    2026-12-03 两份当前交付件（商数 12 章 336 条、冷链 1219 条）实测 0 漏。
    棘轮 39 全部来自 3 份商数历史稿，每份漏 13 条（详见断言消息）：

    - `【商用大数据】-UI测试用例-20261202.xlsx`（125 条，漏 UI-113~118 等 13）
    - `【商用大数据】-UI测试用例-20261202-补边界后.xlsx`（125 条，同上 13）
    - `【商用大数据】-UI测试用例-20261203-3.1.1.1、3.1.1.2等10章.xlsx`（289 条，漏 UI-277~282 等 13）

    为什么暂不修（2026-12-03 实测，选了"丙·保留棘轮并写明"）：
    ① "补拍一次降到 0" 已证伪——三份各跑 `refresh_selfcheck.refresh_derived`
       都返回成功（自检页 51/51/60 行），重算后缺口仍是 13/13/13。根因在结构映射
       生成器：它只按 PRD 功能单元产出，补边界追加的模块在 PRD 里没有对应单元，
       改它属于改尺子，不在本轮。
    ② 移出 `cases/**` 只是让棘轮空转，并不消除缺口，且这 3 份是商数 125/289 条
       口径的唯一留档，移走就再没有"补边界前 vs 补边界后"的对照物。
    ③ SESSION_STATE.md:29 已把这三份记作"历史稿"，不是当前交付件；当前交付件是
       `…-20261203-1、2等12章.xlsx`，0 漏。
    只许减不许增：新增漏覆盖会直接红。
    """
    files = _deliveries()
    if not files:
        pytest.skip("没有交付稿")
    total, detail = 0, {}
    for f in files:
        _, rows = scan(str(f))
        ids = {r[1] for r in rows if r[1].startswith("UI-")}
        wb = load_workbook(f)
        if "结构映射" not in wb.sheetnames:
            continue
        cov = set()
        for name in ("结构映射", "需求追溯表"):
            if name not in wb.sheetnames:
                continue
            ws = wb[name]
            for r in range(2, ws.max_row + 1):
                v = " ".join(str(c.value or "") for c in ws[r])
                for a, b in re.findall(r"(UI-\d+)\s*~\s*(UI-\d+)", v):
                    cov |= {f"UI-{i:03d}" for i in range(int(a[3:]), int(b[3:]) + 1)}
                cov |= set(re.findall(r"UI-\d+", v))
        miss = ids - cov
        if miss:
            total += len(miss)
            detail[f"{f.parent.parent.parent.name}/{f.name}"] = len(miss)
    assert total <= 39, f"追溯漏覆盖 {total} 条 > 存量 39：{detail}"


def test_boundary_fill_runs_without_pythonpath():
    """`python scripts/boundary_fill.py` 直跑要能 import core（脚本文档的用法）。"""
    r = subprocess.run([sys.executable, "scripts/boundary_fill.py", "--help"],
                       cwd=str(Path(__file__).resolve().parents[1]),
                       capture_output=True, text=True, env={**os.environ, "PYTHONPATH": ""})
    assert r.returncode == 0, r.stderr[-500:]
