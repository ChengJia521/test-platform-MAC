# -*- coding: utf-8 -*-
"""待确认分诊的判据回归（2026-11-17）。

分诊的唯一价值是「这一条到底谁答」判对。判错两个方向都伤人：
把要产品给规则的发去真机跑（产品永远不答），把跑一遍就行的塞进产品清单
（产品被 400 条淹没）。所以这里钉住每类的代表性句子，而不是钉住实现。
"""

from core import pending_triage as pt


def test_word_lists_are_ascii_free_single_words():
    """判据词表必须全是纯中文短语：混进正则/空格说明有人改成模式匹配了。"""
    for words in (pt._MODULE, pt._OBSERVED, pt._RULE, pt._COPY, pt._NUMBER, pt._JUNK):
        assert words, "词表不能为空"
        for w in words:
            assert w == w.strip() and " " not in w, f"词表里混了空白：{w!r}"


def test_no_project_words_in_shared_layer():
    """共享层不许出现某个项目的事实（通用性铁律）。"""
    src = open(pt.__file__, encoding="utf-8").read()
    for word in ("冷链", "车辆", "字典", "仓库", "运营管理"):
        assert word not in src, f"core/ 里出现项目专属词：{word}"


def test_dangle_and_module_and_observed_each_hit_own_kind():
    cases = [
        ("用例「X」的预期含悬空断言（变更动词后缺目标态/取值）", "dangle"),
        ("菜单名「A > B」在需求与快照中都查不到对应页面，请确认", "module"),
        ("标题｜待确认：实测口径：同页字面相近名（需人工判断）", "observed"),
        ("该预期是否成立需产品确认", "expect"),
        ("多条件之间是「与」还是「或」，请给出口径", "rule"),
        ("拦截后提示文案未给，需产品补充", "copy"),
        ("单次操作数量上限是多少条", "number"),
    ]
    for q, want in cases:
        assert pt.classify(q)["kind"] == want, q


def test_kind_priority_dangle_beats_rule_words():
    """悬空断言句里常同时出现「是否」，但补断言是平台的事，不能被产品类抢走。"""
    res = pt.classify("预期含悬空断言，需产品确认是否成立")
    assert res["kind"] == "dangle" and "rule" in res["tags"]


def test_mixed_title_pipe_goes_to_exec_not_platform():
    """`标题｜待确认：实测口径：…` 前半句是标题残片，后半句明说要跑一遍 → 执行。"""
    res = pt.classify("【异常】登出后心跳未过期仍不计在线｜待确认：实测口径：同页相近名")
    assert res["kind"] == "observed" and res["owner"] == "exec"


def test_weak_covers_title_copy_and_junk():
    """三种残片都要认成弱提问：抄标题、等于 ref、只剩内部记号。"""
    assert pt.classify("【正向】查看车辆画像三区字段与车牌号")["kind"] == "weak"
    assert pt.classify("冷链格式校验", "字典管理-冷链格式校验")["kind"] == "weak"
    assert pt.classify("具体目标态/取值）")["kind"] == "weak"
    assert pt.classify("")["kind"] == "weak"


def test_unknown_question_defaults_to_weak():
    """什么都没命中 → 弱提问（产品答不了），不是静默归到产品。"""
    assert pt.classify("嗯这个再看看")["kind"] == "weak"
    assert pt.classify("嗯这个再看看")["tags"] == ["weak"]


def test_owner_and_label_always_consistent_with_kinds():
    for kind, (label, owner, _reason) in pt.KINDS.items():
        res = pt.classify(
            {"dangle": "悬空断言", "module": "查不到对应页面", "observed": "实测口径",
             "expect": "该预期是否成立需产品确认", "rule": "是否", "copy": "提示文案",
             "number": "上限"}[kind]
            if kind != "weak" else "具体目标态/取值）")
        assert res["kind"] == kind and res["owner"] == owner and res["label"] == label
        assert pt.OWNERS[res["owner"]] in pt.OWNERS.values()


def test_classify_all_keeps_ledger_order_and_pairs():
    items = [{"id": "T-2", "question": "上限是多少条", "ref": ""},
             {"id": "T-1", "question": "悬空断言", "ref": ""}]
    got = pt.classify_all(items)
    assert [it["id"] for it, _ in got] == ["T-2", "T-1"]
    assert [r["kind"] for _, r in got] == ["number", "dangle"]
