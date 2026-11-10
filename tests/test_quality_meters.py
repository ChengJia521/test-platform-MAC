"""验收用的两把尺子本身要准：需求点账本 + 可判定率分母。

尺子坏了，覆盖率和可判定率就都是假数，拿它们判用例质量会得出错误结论。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.generator import traceability as tr  # noqa: E402


def test_doc_meta_not_counted_as_requirement_point():
    """封面/修订记录/适用对象/术语表不是可测需求点，不能进账本分母。"""
    text = ("某系统需求规格说明书\n修订记录\n版本\n日期\n编制/审核\n"
            "V1.0\n2026-06-01\n适用对象\n角色\n说明\n"
            "1、输入编号后点击【查询】\n2、编号为空时提示「请输入编号」")
    pts = tr.extract_points(text)
    texts = [p["text"] for p in pts]
    for meta in ("修订记录", "版本", "日期", "编制/审核", "V1.0",
                 "2026-06-01", "适用对象", "角色", "说明", "某系统需求规格说明书"):
        assert meta not in texts, f"元信息「{meta}」混进了需求点"
    assert any("输入编号" in t for t in texts), "真正的需求点被误删"


def test_long_prd_points_not_truncated_by_cap():
    """上限不能把长文档后半段的正文需求点挤出账本。"""
    text = "\n".join(f"{i}、功能点{i}需要校验字段{i}" for i in range(1, 160))
    pts = tr.extract_points(text)
    assert len(pts) >= 150, f"需求点被上限截断，只剩 {len(pts)} 条"
    assert any("功能点155" in p["text"] for p in pts), "后半段需求点丢失"


def test_judgeable_reader_ignores_support_sheets(tmp_path):
    """交付稿的说明/追溯/评审页不是用例，混进分母会灌水。"""
    import openpyxl
    from scripts import audit_expect_judgeable as aj

    p = tmp_path / "cases.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "用例明细"
    ws.append(["用例编号", "用例标题", "测试步骤", "预期结果"])
    ws.append(["UI-001", "【正向】查询", "1、点击【查询】", "1、展示「结果」"])
    sup = wb.create_sheet("说明与覆盖自检")
    sup.append(["项目", "内容"])
    for i in range(20):
        sup.append([f"说明{i}", "一段不是用例的说明文字"])
    wb.save(p)

    cases = aj.read_cases(str(p))
    assert len(cases) == 1, f"附加页被当成用例：读到 {len(cases)} 条"
    assert cases[0]["title"].startswith("【正向】")
