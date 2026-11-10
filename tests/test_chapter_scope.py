# -*- coding: utf-8 -*-
"""章节拼装层（core.generator.chapter_scope）的回归测试。

钉三件事：
1. 与 web 端历史拼法逐字一致（web 已改为调用本模块，两边不许漂移）；
2. 章节号规整：非法丢弃、保序去重、支持中英文逗号/顿号/空格；
3. 依赖扩展：只把「真实存在且被引用」的章节带为背景，绝不为它生成用例。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.generator import chapter_scope as cs  # noqa: E402

CH = {
    "3.1": {"title": "登录", "text": "基线登录正文"},
    "3.2": {"title": "查询", "text": "查询规则见 3.3 的字段说明"},
    "3.3": {"title": "字段", "text": "字段说明正文"},
    "3.4": {"title": "导出", "text": "导出正文"},
}


def test_normalize_keys_dedup_and_filter():
    assert cs.normalize_keys("3.1, 3.2，3.1、9.9 3.2", CH) == ["3.1", "3.2"]
    assert cs.normalize_keys(["3.3", "3.3", "x"], CH) == ["3.3"]
    assert cs.normalize_keys("", CH) == []


def test_build_requirement_matches_web_parity():
    """A-only 逐字等于 web 历史输出（web 的 _build_requirement 应为同一函数）。"""
    r = cs.build_requirement(["3.1"], CH, "补充X", "")
    assert r == ("【3.1 登录】\n基线登录正文"
                 "\n\n补充要求：正向/异常/边界三类都要覆盖。\n用户补充约束：补充X")
    assert cs.BASELINE_LABEL not in r and cs.CHANGE_LABEL not in r


def test_build_requirement_dual_doc():
    r = cs.build_requirement(["3.1", "3.2"], CH, "", "本次改动：修复导出超时。")
    assert cs.BASELINE_LABEL in r and cs.CHANGE_LABEL in r
    base = r[r.index(cs.BASELINE_LABEL):r.index(cs.CHANGE_LABEL)]
    assert "基线登录正文" in base and "查询规则见" in base
    assert "【3.4" not in r                       # 未勾章节不进背景也不进重点
    assert "修复导出超时" in r[r.index(cs.CHANGE_LABEL):]


def test_find_references_only_real_and_unselected():
    # 3.2 正文引用了 3.3；3.1 未引用任何章
    assert cs.find_references(["3.2"], CH) == ["3.3"]
    assert cs.find_references(["3.1"], CH) == []
    # 已选中的不再算「依赖背景」
    assert cs.find_references(["3.2", "3.3"], CH) == []


def test_find_references_ignores_plain_numbers():
    ch = {"3.1": {"title": "x", "text": "最大 1.5 倍，参考 1000.5 元"}}
    assert cs.find_references(["3.1"], ch) == []


def test_compose_no_bg_equals_build_requirement():
    for wd in (False, True):                      # 无引用时开不开 deps 都一致
        assert cs.compose(["3.4"], CH, "e", "", with_deps=wd) == \
            cs.build_requirement(["3.4"], CH, "e", "")


def test_compose_with_deps_puts_refs_in_background():
    r = cs.compose(["3.2"], CH, "", "", with_deps=True)
    assert cs.BASELINE_LABEL in r and cs.CHANGE_LABEL in r
    bg = r[r.index(cs.BASELINE_LABEL):r.index(cs.CHANGE_LABEL)]
    focus = r[r.index(cs.CHANGE_LABEL):]
    assert "【3.3" in bg                           # 被引用章进背景
    assert "【3.3" not in focus                    # 不进重点（不为它生成）
    assert "【3.2" in focus                        # 选中章才是重点


def test_compose_explicit_background():
    r = cs.compose(["3.1"], CH, "", "", background=["3.3", "3.1"], with_deps=False)
    assert "【3.3" in r[r.index(cs.BASELINE_LABEL):r.index(cs.CHANGE_LABEL)]
    assert "【3.1" in r[r.index(cs.CHANGE_LABEL):]  # 选中章即便传入 background 也只当重点


def test_web_app_delegates_to_scope():
    """web/app2 的 _build_requirement 必须就是本模块的函数（防两处漂移）。"""
    import web.app2 as app
    assert app._build_requirement is cs.build_requirement
    assert app.BASELINE_LABEL == cs.BASELINE_LABEL
    assert app.CHANGE_LABEL == cs.CHANGE_LABEL


def test_load_default_background_missing_returns_empty():
    assert cs.load_default_background("__不存在的项目__") == []
    assert cs.load_default_background("") == []
