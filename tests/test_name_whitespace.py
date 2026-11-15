"""按钮名空白归一：页面写「确 定」，用例写「确定」时必须能命中。

背景（2026-11-15 真机）：uView 把两字按钮拆开排版成「确 定」「取 消」，
而 Playwright 的 name=/get_by_text 都是**逐字连续**匹配，精确与非精确全部
count=0，L2 的 `:has-text("确定")` 同样 0 命中 —— 整条定位链一起失守。
冷链真机 run 20261115-172625 里 16 条失败全栽在同一个「确定」上。

修复口径：名字 → 去掉全部空白后逐字插入 `\\s*` 并锚定，**只归空白不改文案**
（不做模糊推断，不做项目词表）。本测试只断言正则形态，不依赖浏览器。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.ui.element_names import ALIAS_HELPERS  # noqa: E402


def _runtime_ns():
    """取注入模板里的真实 `_name_pattern` / `_name_candidates`（与生成脚本同源）。"""
    start = ALIAS_HELPERS.index("def _name_pattern")
    end = ALIAS_HELPERS.index("def _click_icon")
    ns = {"re": re}
    exec(ALIAS_HELPERS[start:end], ns)
    return ns


NS = _runtime_ns()


def test_pattern_matches_spaced_two_char_button():
    """核心回归：页面「确 定」必须被「确定」的模式命中。"""
    pat = NS["_name_pattern"]("确定")
    assert pat, "空格归一生成了空模式"
    assert re.fullmatch(pat, "确 定")
    assert re.fullmatch(pat, "确定")
    assert re.fullmatch(pat, "确  定")


def test_candidates_returns_compileable_regex_not_string():
    """必须返回 Pattern：Playwright 收到字符串时按字面量匹配，正则形同失效。"""
    out = NS["_name_candidates"]("确定")
    assert out[0] == "确定"
    assert isinstance(out[-1], re.Pattern), "第二个候选必须是已编译正则"


def test_plain_name_keeps_original_first():
    """原名先试：页面上真有「确定」时行为与历史版本一致，不走正则。"""
    out = NS["_name_candidates"]("新增主体")
    assert out[0] == "新增主体"


def test_pattern_does_not_cross_word_boundary():
    """不能误伤别的词：「确定」的正则不许命中「确认」「确认删除」。"""
    pat = re.compile(NS["_name_pattern"]("确定"))
    assert not pat.fullmatch("确认")
    assert not pat.fullmatch("确认删除")
    assert not pat.fullmatch("确定删除")   # 锚定后整名相等，不是子串


def test_empty_name_yields_no_pattern():
    assert NS["_name_pattern"]("") == ""
    assert NS["_name_pattern"]("   ") == ""
    assert NS["_name_candidates"]("") == [""]
