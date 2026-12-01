"""覆盖补录：只补助未覆盖需求点，重复/不合规丢弃。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import case_gap_fill as g  # noqa: E402


def test_fill_dedupes_and_drops_bad(monkeypatch):
    monkeypatch.setattr(g, "gaps", lambda *a, **k: [
        {"id": "REQ-1", "text": "库容（自有）必填，取值范围 ≥0"},
        {"id": "REQ-2", "text": "解除绑定后再次绑定按新增处理"}])
    monkeypatch.setattr(g, "_assign", lambda miss, units, ch: {"品类管理": miss})
    monkeypatch.setattr(g, "_unit_text", lambda *a, **k: "")
    monkeypatch.setattr(g, "_ask", lambda *a, **k: [
        {"用例标题": "新增品类-库容必填", "前置条件": "1. 已登录",
         "测试步骤": "1. 库容留空\n2. 点击保存", "预期结果": "1. 库容输入框提示「请输入库容」\n2. 保存失败",
         "优先级": "P1", "页面菜单": "品类管理", "备注": ""},
        {"用例标题": "新增品类-库容必填", "前置条件": "", "测试步骤": "",
         "预期结果": "", "优先级": "P1", "页面菜单": "", "备注": ""},
        {"用例标题": "解除后重绑", "前置条件": "", "测试步骤": "1. 解除\n2. 重绑",
         "预期结果": "1. 解绑成功\n2. 重新绑定按新增处理", "优先级": "P2", "页面菜单": "", "备注": ""}])
    new, stats = g.fill("示例项目", "需求", [{"用例标题": "已有用例"}])
    titles = [c["用例标题"] for c in new]
    assert titles[0] == "新增品类-库容必填"
    assert "解除后重绑" in titles
    assert len(titles) == len(set(titles))      # 重复标题只留一条
    assert all(c["模块"] == "品类管理" for c in new)


def test_标题缺前缀按内容补():
    from scripts.case_gap_fill import _prefix

    assert _prefix("绑定仓库支持纯手工录入仓库名称") == "【正向】绑定仓库支持纯手工录入仓库名称"
    assert _prefix("关系证明材料未上传时提交被拦截") == "【异常】关系证明材料未上传时提交被拦截"
    assert _prefix("【边界】容量取上限") == "【边界】容量取上限"
    assert _prefix("") == ""
