"""chain_hook 单测：默认开启写独立 sheet；任何失败/跳过都不阻断主生成。

不烧 token：monkeypatch chain_cases.generate，只验 hook 的编排（开关、幂等、
异常吞噬、编号前缀），生成质量由 tests/test_chain_cases.py 覆盖。
"""
import openpyxl

from web import chain_hook


def _xlsx(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "用户管理"
    ws.append(["用例编号", "用例标题"])
    ws.append(["UI-001", "主用例"])
    p = tmp_path / "deliver.xlsx"
    wb.save(p)
    return str(p)


def _patch(monkeypatch, cases=None, stats=None, raise_exc=None):
    import core.generator.chain_cases as cc

    def fake(_chapters, _project, covered=None):
        if raise_exc:
            raise raise_exc
        return (cases or []), (stats or {"raw": 0, "kept": 0})

    monkeypatch.setattr(cc, "generate", fake)


def test_writes_independent_sheet_with_chain_ids(tmp_path, monkeypatch):
    cases = [{"用例标题": "【正向】提交→审核→回流→再操作", "前置条件": "已登录",
              "测试步骤": "1.提交 2.审核 3.回流 4.再操作", "预期结果": "状态正确",
              "优先级": "P1", "备注": "来源 4.1", "模块": "跨角色全链路"}]
    _patch(monkeypatch, cases, {"raw": 2, "kept": 1, "dropped": {"空话预期": 1}})
    p = _xlsx(tmp_path)
    chain_hook.maybe("jid", {"file": p}, "冷链物流综合平台")
    wb = openpyxl.load_workbook(p)
    assert chain_hook.SHEET_NAME in wb.sheetnames
    assert "用户管理" in wb.sheetnames  # 主用例 sheet 未动
    ws = wb[chain_hook.SHEET_NAME]
    assert ws.cell(2, 1).value == "CH-001"
    assert ws.cell(2, 2).value == cases[0]["用例标题"]
    assert ws.cell(1, 1).value == "用例编号"  # 表头未被数据覆盖


def test_idempotent_no_duplicate_sheet(tmp_path, monkeypatch):
    _patch(monkeypatch, [{"用例标题": "链路"}], {"raw": 1, "kept": 1})
    p = _xlsx(tmp_path)
    chain_hook.maybe("jid", {"file": p}, "proj")
    chain_hook.maybe("jid", {"file": p}, "proj")
    wb = openpyxl.load_workbook(p)
    assert wb.sheetnames.count(chain_hook.SHEET_NAME) == 1


def test_no_cases_skips_without_sheet(tmp_path, monkeypatch):
    _patch(monkeypatch, [], {"reason": "no_chain"})
    p = _xlsx(tmp_path)
    chain_hook.maybe("jid", {"file": p}, "proj")
    wb = openpyxl.load_workbook(p)
    assert chain_hook.SHEET_NAME not in wb.sheetnames


def test_generate_exception_does_not_propagate(tmp_path, monkeypatch):
    _patch(monkeypatch, raise_exc=RuntimeError("模型挂了"))
    p = _xlsx(tmp_path)
    chain_hook.maybe("jid", {"file": p}, "proj")  # 不抛异常
    wb = openpyxl.load_workbook(p)
    assert chain_hook.SHEET_NAME not in wb.sheetnames


def test_disabled_by_env(tmp_path, monkeypatch):
    monkeypatch.setenv("TESTPLATFORM_CHAIN_SHEET", "0")
    _patch(monkeypatch, [{"用例标题": "链路"}], {"raw": 1, "kept": 1})
    p = _xlsx(tmp_path)
    chain_hook.maybe("jid", {"file": p}, "proj")
    wb = openpyxl.load_workbook(p)
    assert chain_hook.SHEET_NAME not in wb.sheetnames


def test_missing_file_noop(monkeypatch):
    _patch(monkeypatch, [{"用例标题": "链路"}], {"raw": 1, "kept": 1})
    chain_hook.maybe("jid", {"file": "/no/such/file.xlsx"}, "proj")  # 不抛


def test_empty_return_retried_once(tmp_path, monkeypatch):
    """模型空返回重试一次；撞闸门（raw>0/kept=0）不重试。"""
    import core.generator.chain_cases as cc
    calls = []

    def fake(_chapters, _project, covered=None):
        calls.append(1)
        return ([], {"raw": 0, "kept": 0}) if len(calls) == 1 else (
            [{"用例编号": "CH-001", "用例标题": "链路"}], {"raw": 1, "kept": 1})

    monkeypatch.setattr(cc, "generate", fake)
    p = _xlsx(tmp_path)
    chain_hook.maybe("jid", {"file": p}, "proj")
    assert len(calls) == 2
    assert chain_hook.SHEET_NAME in openpyxl.load_workbook(p).sheetnames
