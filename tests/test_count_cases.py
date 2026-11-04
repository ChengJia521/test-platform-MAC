"""首页「用例总数」统计：多 sheet 全算 + 按表头定位「用例标题」列。

回归旧 bug：原 `_count_cases` 只看每个文件的第一个 sheet、且固定数第 1 列，
导致 ①一模块一 sheet 的文件只算第一页（少算）；②接口用例(标题在第3列)、
旧文件(标题在第4列) 按错列计数；③「需求背景」表被当成用例页（多算）。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import openpyxl  # noqa: E402

import web.app2 as app  # noqa: E402


def _save(path, sheets):
    wb = openpyxl.Workbook()
    for i, (name, head, rows) in enumerate(sheets):
        ws = wb.active if i == 0 else wb.create_sheet(name)
        if i == 0:
            ws.title = name
        ws.append(head)
        for r in rows:
            ws.append(r)
    wb.save(path)


def test_count_all_sheets_and_skip_non_case_sheet(tmp_path):
    p = tmp_path / "a.xlsx"
    _save(p, [
        ("模块A", ["用例标题", "前置条件"], [["t1", ""], ["t2", ""]]),
        ("模块B", ["用例标题", "前置条件"],
         [["b1", ""], ["b2", ""], ["b3", ""], ["", ""]]),      # 空标题不算
        ("需求背景", ["产品原型", "说明"], [["x", "y"], ["z", "w"]]),  # 无用例列，跳过
    ])
    assert app._count_cases([{"file": str(p)}]) == 2 + 3


def test_title_column_located_by_header_not_position(tmp_path):
    # 接口用例：用例标题在第 3 列
    p = tmp_path / "b.xlsx"
    _save(p, [("接口用例", ["用例编号", "模块", "用例标题", "前置条件"],
               [["C1", "m", "tc1", ""], ["C2", "m", "tc2", ""]])])
    # 旧文件：用例标题在第 4 列，第一列「页面菜单」会重复，按列1数会错
    p2 = tmp_path / "c.xlsx"
    _save(p2, [("测试用例", ["页面菜单", "模块", "优先级", "用例标题"],
                [["首页", "m", "P0", "old1"], ["首页", "m", "P1", "old2"]])])
    assert app._count_cases([{"file": str(p)}, {"file": str(p2)}]) == 2 + 2


def test_missing_file_ignored(tmp_path):
    assert app._count_cases([{"file": str(tmp_path / "nope.xlsx")}]) == 0
