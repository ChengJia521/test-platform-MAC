# -*- coding: utf-8 -*-
"""协作报告脚本（覆盖台账 / 基准稿差异）的可复现性与比对口径。

两件事必须有测试兜底，否则报告是「看着像」而不是「算得出」：
1. 台账同一输入连跑两次逐字节一致（M5 判据，不写时间戳/不靠 dict 顺序）；
2. 基准稿别名换算与末段命中（旧菜单名 → 真机名）按预期工作。
"""
import importlib.util
import os
import sys

import pytest
from openpyxl import Workbook

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def ledger():
    return _load("coverage_ledger", "scripts/coverage_ledger.py")


@pytest.fixture(scope="module")
def diff():
    return _load("baseline_diff", "scripts/baseline_diff.py")


def _cases():
    return [
        {"模块": "系统管理 > 用户管理", "页面菜单": "系统管理 > 用户管理",
         "用例标题": "【正向】新增用户", "优先级": "P0"},
        {"模块": "系统管理 > 用户管理", "页面菜单": "系统管理 > 用户管理",
         "用例标题": "【异常】重复账号", "优先级": "P1"},
        {"模块": "运营管理 > 运营看板", "页面菜单": "运营管理 > 运营看板",
         "用例标题": "【边界】分页 0 条", "优先级": "P1"},
    ]


def test_ledger_is_byte_stable(ledger, monkeypatch):
    monkeypatch.setattr(ledger.spec_io, "read_workbook", lambda p: _cases())
    monkeypatch.setattr(ledger.menu_tree, "paths",
                        lambda p: [("用户管理", "系统管理 > 用户管理"),
                                   ("部门管理", "系统管理 > 部门管理")])
    monkeypatch.setattr(ledger.menu_coverage, "check", lambda p, c: {
        "covered": [("用户管理", "系统管理 > 用户管理")],
        "missing": [("部门管理", "系统管理 > 部门管理")],
        "rate": 0.5})
    monkeypatch.setattr(ledger.question_store, "counts",
                        lambda p: {"open": 1, "archived": 2, "closed": 0, "na": 0})
    monkeypatch.setattr(ledger.question_store, "items",
                        lambda p: [{"id": "T-02", "question": "乙问", "status": "open", "ref": "UI-2"},
                                   {"id": "T-01", "question": "甲问", "status": "archived", "ref": ""}])

    a = ledger.build("自测项目", "/tmp/稿-1.xlsx")
    b = ledger.build("自测项目", "/tmp/稿-1.xlsx")
    assert a == b
    assert "已覆盖 1 项（50%）" in a
    assert "| 系统管理 | 部门管理 | 否 |" in a
    # 未闭环只列 open，按编号排序
    assert "| T-02 | 乙问 | UI-2 |" in a and "T-01" not in a


def test_baseline_read_alias_and_hit(diff, tmp_path, monkeypatch):
    wb = Workbook()
    ws = wb.active
    ws.title = "需求追溯表"
    ws.append(["需求编号", "需求名称", "交付 sheet", "菜单路径"])
    ws.append(["FR-VIS-001", "冷库资源可视", "冷链可视化", "冷链可视化 > 冷库资源"])
    ws.append(["FR-OPS-004", "异常报警", "个人中心", "个人中心 > 异常报警记录"])
    ws.append(["FR-GEN-000", "系统能力（无菜单）", "公共与系统能力", "系统能力（无菜单）"])
    p = tmp_path / "基准.xlsx"
    wb.save(p)

    rows = diff.read_baseline(str(p), "需求追溯表")
    assert [r["id"] for r in rows] == ["FR-VIS-001", "FR-OPS-004", "FR-GEN-000"]

    assert diff._alias("冷链可视化 > 冷库资源", {"冷链可视化": "冷链一张图"}) == \
        ("冷链一张图 > 冷库资源", "冷链可视化→冷链一张图")
    assert diff._seg_hit("运营管理 > 用户管理", ["系统管理 > 用户管理"])
    assert not diff._seg_hit("运营管理 > 用户管理", ["系统管理 > 角色管理"])
