"""V3.2 检查点三问硬闸接进 write_cases 的守护测试：不过不落盘、过则落盘。

判据纯函数测试见 tests/test_checkpoint_gate.py；这里只验「接线」——
硬闸返回体确实挡在 _archive 之前，且拦下时给得出条目清单。
"""
import json

from core.agents.case_agent import tools_io


def _good(title="【异常】密码错误时登录被拒"):
    return {"用例标题": title, "前置条件": "已打开登录页",
            "测试步骤": "1、输入错误密码。",
            "预期结果": "1、提示「密码错误」，停留登录页。",
            "优先级": "P1", "页面菜单": "登录页", "模块": "登录"}


def test_bad_cases_blocked_before_archive(monkeypatch):
    """空壳用例在 _archive 前被拦：返回体 ok=False、自查.阻断 有清单、没写盘。"""
    monkeypatch.setattr(tools_io, "_archive",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("不该落盘")))
    bad = _good("【正向】模板字段校验-车牌颜色")
    bad["测试步骤"] = "1、打开页面。\n2、点击查询。"
    bad["预期结果"] = "1、页面正常展示。"
    out = json.loads(tools_io.write_cases.func(json.dumps([bad], ensure_ascii=False)))
    assert out["ok"] is False
    assert out["自查"]["pass"] is False
    assert out["自查"]["拦截数"] >= 1
    assert out["自查"]["明细"][0]["id"] == bad["用例标题"]


def test_good_cases_reach_archive(monkeypatch):
    """合规用例照常落盘：_archive 被调用，返回 ok=True。"""
    called = []
    def fake_archive(cases, project, kind):
        called.append(len(cases))
        return {"name": "run-1", "file": "/tmp/fake.xlsx", "sheets": {"登录": 1}}
    monkeypatch.setattr(tools_io, "_archive", fake_archive)
    out = json.loads(tools_io.write_cases.func(json.dumps([_good()], ensure_ascii=False)))
    assert out["ok"] is True
    assert called == [1]
