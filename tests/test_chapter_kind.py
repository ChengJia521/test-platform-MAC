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
        "9.1": _ch("验收标准", "全部用例通过"),
        "1.6": _ch("术语与缩略语", "巡检点：需要定期检查的设备位置"),
        "10": _ch("10. 开放问题", "待定"),
    }
    kept, dropped = ck.filter_keys(list(ch), ch)
    assert kept == []
    assert {d["key"] for d in dropped} == {"0.2", "8.1", "9.1", "1.6", "10"}
    assert all(d["reason"] for d in dropped)
    assert "已排除非功能章节 5 个" in ck.describe(dropped)


def test_functional_chapters_survive_even_with_doc_words_in_body():
    ch = {
        "4.1.1": _ch("设备台账查询", "页面入口：设备台账；查询条件区含设备编号、所属仓库；列表展示 6 列"),
        "4.1.2": _ch("批量导入", "点击「导入」按钮上传文件；校验字段长度不超过 128 字"),
    }
    kept, dropped = ck.filter_keys(list(ch), ch)
    assert kept == ["4.1.1", "4.1.2"] and dropped == []


def test_chapter_without_ui_signal_is_doc_structure():
    ch = {"2.3": _ch("成功指标", "上线三个月内日活达到 2000；巡检完成率 90%")}
    kept, dropped = ck.filter_keys(list(ch), ch)
    assert kept == [] and dropped[0]["reason"].startswith("标题与正文都没有")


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


def test_title_only_mode_ignores_missing_ui_signals():
    assert ck.classify("全量冷藏车位置更新", None)["role"] == "functional"
    assert ck.classify("4. 功能需求详述", None)["role"] == "doc_structure"


def test_config_words_are_not_in_core_code():
    """词表必须在 config/，代码里不出现业务词表。"""
    import pathlib
    src = pathlib.Path(ck.__file__).read_text(encoding="utf-8")
    for w in ("修订记录", "发布计划", "验收标准", "术语与缩略语"):
        assert w not in src
