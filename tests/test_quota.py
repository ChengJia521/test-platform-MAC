"""配额裁剪必须保护 PRD 强制场景、异常/边界占比，并报告裁剪原因。"""

from __future__ import annotations

from core.generator import quota


def _case(title, module="M", **extra):
    return {"用例标题": title, "模块": module, "前置条件": "1. 已登录。",
            "测试步骤": "1、执行操作。", "预期结果": "1、符合预期。", **extra}


def test_quota_preserves_required_coverage_cases():
    cases = [_case(f"【正向】普通场景{i}") for i in range(18)]
    cases[0] = _case("【正向】核心验收场景", required_coverage=True)
    cases[7] = _case("【异常】关键异常场景", required_coverage=["AC-2"])
    kept, stats = quota.trim(cases, cap=10)
    titles = [c["用例标题"] for c in kept]
    assert len(kept) == 10
    assert "【正向】核心验收场景" in titles
    assert "【异常】关键异常场景" in titles
    assert stats["dropped"] == len(cases) - 10
    assert stats["required_kept"] == 2


def test_quota_keeps_exception_and_boundary_share():
    cases = ([_case(f"【正向】常规流程{i}") for i in range(30)]
             + [_case("【异常】异常场景甲"), _case("【异常】异常场景乙")]
             + [_case("【边界】边界场景甲"), _case("【边界】边界场景乙")])
    kept, stats = quota.trim(cases, cap=10)
    titles = [c["用例标题"] for c in kept]
    assert len(kept) == 10 and stats["dropped"] == 24
    assert sum("【异常】" in t for t in titles) >= 2
    assert sum("【边界】" in t for t in titles) >= 2
    assert stats["exception_kept"] >= 2
    assert stats["boundary_kept"] >= 2


def test_quota_reports_dropped_required_cases():
    cases = [_case(f"【正向】强制场景{i}", required_coverage=True) for i in range(6)]
    kept, stats = quota.trim(cases, cap=3)
    assert len(kept) == 3
    assert len(stats["dropped_required"]) == 3
    assert stats["dropped_required_detail"]
    assert all("required_coverage" in d["reason"] or "预算" in d["reason"]
               for d in stats["dropped_required_detail"])
    assert stats["lost_detail"] and all(d.get("reason") for d in stats["lost_detail"])
    summary = quota.summary(stats)
    assert "强制场景" in summary and "required_coverage" in summary
