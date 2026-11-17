"""导航落地 / 查询反馈断言分支：句式识别、证据降级、否定排除、通用性。"""

from __future__ import annotations

import json
import os

import pytest

from core.ui.assertion_rules_nav import nav_branch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _hit(src: str, neg: bool = False):
    return nav_branch(src, [], neg)


def _no_evidence(monkeypatch):
    from core.ui import page_evidence as ev
    monkeypatch.setattr(ev, "has", lambda *a, **k: False)


# --------------------------------------------------------------- 五类导航句式
@pytest.mark.parametrize("src,target", [
    ("打开「甲功能」页面", "甲功能"),
    ("进入乙功能页面", "乙功能"),
    ("跳转到「丙功能」", "丙功能"),
    ("点击【开始校验】后进入字段校验页面", "字段校验"),
    ("切换到丁功能面板", "丁功能"),
])
def test_nav_sentences_become_visible_text(src, target):
    hit = _hit(src)
    assert hit and hit[1] == "visible_text"
    assert target in hit[0] and target in hit[2]


@pytest.mark.parametrize("src,target", [
    ("打开「甲功能」文件上传页面", "甲功能"),
    ("返回「乙功能」列表页面，未发起任何查询", "乙功能"),
    ("打开「丙功能」校验页面，可再次下载模板", "丙功能"),
])
def test_nav_name_with_descriptor_and_tail_clause(src, target):
    hit = _hit(src)
    assert hit and hit[1] == "visible_text" and target in hit[2]


def test_open_word_inside_sentence_is_not_nav():
    assert _hit("页面保持打开，不因停留超时退出登录") is None


def test_negative_nav_is_not_claimed():
    for src in ("停留在当前页面，不进入详情页",
                "点击【开始】后不进入字段校验页面",
                "无需打开「甲功能」页面"):
        assert _hit(src) is None, src


# --------------------------------------------------------------- 证据与结构降级
def test_evidence_hit_uses_hard_text_assertion():
    hit = _hit("打开「甲功能」页面")
    assert hit[0] == 'expect(page.locator("body")).to_contain_text("甲功能")'


def test_no_evidence_result_page_uses_structure(monkeypatch):
    _no_evidence(monkeypatch)
    hit = _hit("打开「甲列表」页面")
    assert hit and "table:visible" in hit[0] and "to_be_visible" in hit[0]


def test_no_evidence_file_page_uses_file_entry(monkeypatch):
    _no_evidence(monkeypatch)
    hit = _hit("进入乙上传页面")
    assert hit and "input[type=file]" in hit[0] and "to_be_attached" in hit[0]


def test_no_evidence_check_page_uses_stat_area(monkeypatch):
    _no_evidence(monkeypatch)
    hit = _hit("进入丙校验页面")
    assert hit and "[class*='statistic']" in hit[0] and "to_be_visible" in hit[0]


def test_no_evidence_no_structure_falls_back_to_none(monkeypatch):
    _no_evidence(monkeypatch)
    assert _hit("打开「丁其它」页面") is None


# --------------------------------------------------------------- 查询反馈
def test_query_success_uses_query_helper():
    hit = _hit("查询成功返回结果")
    assert hit and hit[0] == "_expect_query_ok(page)" and hit[1] == "weak"


def test_query_no_hint_uses_query_helper():
    hit = _hit("查询无异常，无跨度超限提示")
    assert hit and hit[0] == "_expect_query_ok(page)"


def test_request_count_expectation_is_not_claimed_as_query_ok():
    """「只发起1次查询请求…无重复请求错误提示」讲的是**调用次数**。

    断成「结果区有内容」是假绿：重复请求三次，结果区照样有内容，断言照样绿。
    这类必须留在 TODO 交人工（真机 2026-11-03 生成物 test_07 实测误判）。
    """
    for src in ("只发起1次查询请求，查询中不可重复触发，结果详情页只打开一次，无重复请求错误提示",
                "无重复请求错误提示",
                "无跨度超限提示"):
        assert _hit(src) is None, src


def test_negated_query_is_not_claimed():
    for src in ("不出现查询成功提示", "不应出现返回结果"):
        assert _hit(src) is None, src


def test_async_batch_query_waits_longer():
    """异步任务型查询（提交后后端排队）出结果要几分钟，60s 等必假失败。

    真机 2026-11-03 test_73 实证：批量提交后 60s 内页面既无表格也无空态，
    结果在反馈弹层里、2 分多钟才出现。判据只看步骤里的通用动作词。
    """
    sync = nav_branch("查询成功返回结果", [], False, step="输入条件后点击【查询】")
    async_ = nav_branch("查询成功返回结果", [], False, step="点击【开始查询】并查看结果")
    assert sync and async_ and "180000" not in sync[0] and "180000" in async_[0]


def test_neg_flag_short_circuits():
    assert nav_branch("打开「甲功能」页面", [], True) is None


def test_multiline_with_literals_is_left_to_literal_branch():
    src = "1、查询成功\n2、详情区展示「速度」\n3、点击【开始校验】后进入字段校验页面"
    assert nav_branch(src, ["速度"], False) is None


def test_query_with_quoted_literal_is_not_stolen():
    assert nav_branch("查询成功，详情区展示「速度」", ["速度"], False) is None


# --------------------------------------------------------------- 主链接入与通用性
def test_deterministic_chain_returns_visible_text():
    from core.ui.assertion_rules import _deterministic
    code, kind, note = _deterministic("打开「甲功能」页面")
    assert kind == "visible_text" and "甲功能" in code


def test_nav_helpers_assert_real_feedback_not_body_visible():
    from core.ui.assertion_helpers_nav import NAV_HELPERS
    assert "_expect_query_ok" in NAV_HELPERS
    assert "not_to_contain_text" in NAV_HELPERS
    assert "暂无" in NAV_HELPERS, "必须带空态兜底"
    assert ".to_be_visible()" not in NAV_HELPERS


def test_nav_output_has_no_business_words():
    with open(os.path.join(ROOT, "config", "business_words.json"),
              encoding="utf-8") as f:
        words = json.load(f)["words"]
    samples = ["打开「甲功能」页面", "进入乙列表页面", "进入丙上传页面",
               "查询成功返回结果", "查询无异常，无跨度超限提示"]
    for src in samples:
        hit = _hit(src)
        text = (hit[0] + hit[2]) if hit else ""
        assert not [w for w in words if w in text], (src, text)


# --------------------------------------------------------------- 近 N 个月窗口

def _recent_rows():
    from core.ui.assertion_helpers_nav import NAV_HELPERS
    ns = {"re": __import__("re")}
    exec(NAV_HELPERS, ns)                      # 与生成脚本共用同一块 helper
    return ns["_expect_recent_rows"]


class _RowsPage:
    """只喂给 _expect_recent_rows：locator() 返回固定行文本。"""

    def __init__(self, texts):
        self._texts = texts

    def locator(self, css):
        texts = self._texts

        class _Loc:
            def all_inner_texts(self):
                return texts
        return _Loc()

    def wait_for_timeout(self, ms):
        return None


def _days_ago(n):
    import datetime as _dt
    return (_dt.date.today() - _dt.timedelta(days=n)).strftime("%Y-%m-%d")


def test_recent_rows_pass_when_all_dates_in_window():
    rows = _recent_rows()
    rows(_RowsPage(["生成日期 %s 甲.pdf" % _days_ago(2),
                    "生成日期 %s 乙.pdf" % _days_ago(70)]))


def test_recent_rows_fails_on_date_outside_window():
    rows = _recent_rows()
    with pytest.raises(AssertionError) as ei:
        rows(_RowsPage(["生成日期 %s 甲.pdf" % _days_ago(10),
                        "生成日期 %s 乙.pdf" % _days_ago(120)]))
    assert "早于" in str(ei.value)


def test_recent_rows_without_any_date_is_data_gap():
    """一条日期都解析不到时不许判通过（空结果最容易被当成合规）。"""
    rows = _recent_rows()
    with pytest.raises(AssertionError) as ei:
        rows(_RowsPage(["甲.pdf 已下载"]))
    assert "数据缺口" in str(ei.value)
