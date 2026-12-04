"""非功能章节判定：只认结构信号，换 PRD 也要成立。"""

from __future__ import annotations

from core.generator import chapter_kind as ck


def _ch(title, text="", **kw):
    d = {"title": title, "text": text}
    d.update(kw)
    return d


def test_doc_titles_are_excluded_with_reason():
    ch = {
        "0.2": _ch("修订记录", "V1.0 2025-01-01 张三 初稿"),
        "8.1": _ch("里程碑", "M1 需求冻结 / M2 联调完成"),
        "1.6": _ch("术语与缩略语", "巡检点：需要定期检查的设备位置"),
        "10": _ch("10. 开放问题", "待定"),
    }
    kept, dropped = ck.filter_keys(list(ch), ch)
    assert kept == []
    assert {d["key"] for d in dropped} == {"0.2", "8.1", "1.6", "10"}
    assert all(d["reason"] for d in dropped)
    assert "已排除非功能章节 4 个" in ck.describe(dropped)


def test_acceptance_criteria_is_kept_as_test_source():
    """验收标准是最直接的测试点来源，不能被当文档排掉。"""
    ch = {"4.1.10": _ch("（10）验收标准", "1. 台账总数与导出文件行数一致；2. 删除后列表不再显示")}
    assert ck.filter_keys(list(ch), ch)[0] == ["4.1.10"]


def test_state_machine_with_arrow_kept_and_not_applicable_dropped():
    arrow = _ch("（7）状态机（如涉及）", "待审核 →（审核通过）→ 已审核；待审核 →（驳回）→ 已驳回")
    na = _ch("（7）状态机（如涉及）", "本功能不涉及状态机。")
    assert ck.classify(arrow["title"], arrow["text"])["role"] == "functional"
    assert ck.classify(na["title"], na["text"])["role"] == "doc_structure"


def test_tracking_plan_is_kept():
    ch = {"4.1.9": _ch("（9）埋点与数据上报", "点击「导出」上报 export_click 事件，参数含条数")}
    assert ck.filter_keys(list(ch), ch)[0] == ["4.1.9"]


def test_functional_chapters_survive_even_with_doc_words_in_body():
    ch = {
        "4.1.1": _ch("设备台账查询", "页面入口：设备台账；查询条件区含设备编号、所属仓库；列表展示 6 列"),
        "4.1.2": _ch("批量导入", "点击「导入」按钮上传文件；校验字段长度不超过 128 字"),
    }
    kept, dropped = ck.filter_keys(list(ch), ch)
    assert kept == ["4.1.1", "4.1.2"] and dropped == []


def test_unjudgeable_chapter_is_kept_by_default():
    """没有任何识别信号也保留，只点名不丢弃（宁多生成不漏）。"""
    ch = {"2.3": _ch("交互逻辑", "按主体归入部门并取角色权限")}
    kept, dropped = ck.filter_keys(list(ch), ch)
    assert kept == ["2.3"] and dropped == []
    assert ck.unjudged(["2.3"], ch)[0]["key"] == "2.3"
    assert "未判定章节 1 个（已保留）" in ck.describe_unjudged(ck.unjudged(["2.3"], ch))


def test_container_chapter_is_excluded_only_when_asked():
    ch = {
        "4": _ch("4. 功能需求详述", "各功能的页面入口与按钮见子章节。", is_parent=True),
        "4.1": _ch("FR-RES-001 设备台账", "页面入口：设备台账", is_parent=True),
    }
    kept, dropped = ck.filter_keys(list(ch), ch)
    assert "4" in [d["key"] for d in dropped]          # 汇总章节
    assert "4.1" in kept                                # 功能父章不误排
    res = ck.classify("4. 功能需求详述", "各功能的页面入口与按钮见子章节。", has_children=True)
    assert res["role"] == "functional"                  # 不开 container 时不排


def test_title_only_mode_keeps_unknown_titles():
    assert ck.classify("全量冷藏车位置更新", None)["role"] == "functional"
    assert ck.classify("某个没见过的章节名", None)["role"] == "functional"
    assert ck.classify("4. 功能需求详述", None, has_children=True, container=True)["role"] == "doc_structure"


def test_config_words_are_not_in_core_code():
    """词表必须在 config/，代码里不出现词表内容。"""
    import pathlib
    src = pathlib.Path(ck.__file__).read_text(encoding="utf-8")
    for w in ("修订记录", "发布计划", "验收标准", "术语与缩略语", "里程碑"):
        assert w not in src
