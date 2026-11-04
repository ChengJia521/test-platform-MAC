# -*- coding: utf-8 -*-
"""通用性闸：平台代码里不许把某个项目的业务对象写成判定依据。

为什么不是「业务词出现即失败」：`core/ui` 是**语言模式层**，句式词典与控件
语义表天然要写样例词（「清空 ××× 输入框」这类句式得有个名词位置）。一刀切
会把整个翻译层判死，第二周就有人把闸注释掉。

所以口径是**只许减不许增**：`config/business_words.json` 记每个文件当前的
命中次数当债务账本，新文件（不在账本里）必须 0 命中。这样
- 新增业务词 → 立刻红（正是要拦的）；
- 存量债 → 不阻断（清理是持续的活，但每清一处就把账本数字往下调，调完删行）；
- 想合法写业务词 → 进项目配置（`data/projects/<项目>/config/`），不进代码。

配合 `test_generic_thinking.py`（查项目名）一起看：那条查「叫什么项目」，
这条查「惦记哪个业务对象」，互补不重叠。
"""

from __future__ import annotations

import io
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = os.path.join(ROOT, "config", "business_words.json")


def _cfg() -> dict:
    with io.open(CFG, encoding="utf-8") as f:
        return json.load(f)


def _hits() -> dict[str, int]:
    """scope 下每个 .py 的业务词命中次数（只统计 >0 的）。"""
    cfg = _cfg()
    words = cfg["words"]
    out: dict[str, int] = {}
    for d in cfg["scope"]:
        base = os.path.join(ROOT, d)
        for dirpath, _dirs, files in os.walk(base):
            if "__pycache__" in dirpath:
                continue
            for fn in files:
                if not fn.endswith(".py"):
                    continue
                path = os.path.join(dirpath, fn)
                rel = os.path.relpath(path, ROOT).replace("\\", "/")
                text = io.open(path, encoding="utf-8", errors="replace").read()
                n = sum(text.count(w) for w in words)
                if n:
                    out[rel] = n
    return out


# ------------------------------------------------------------------ 词表自检
def test_word_list_is_clean():
    cfg = _cfg()
    words = cfg["words"]
    assert words, "词表空了等于闸失效"
    assert len(words) == len(set(words)), "词表有重复项"
    assert not [w for w in words if not str(w).strip()], "词表有空词"
    assert cfg["scope"] and all(os.path.isdir(os.path.join(ROOT, d))
                                for d in cfg["scope"])


# ------------------------------------------------------------- 只许减不许增
def test_no_file_exceeds_its_baseline():
    """各文件命中数 ≤ 账本；账本里没有的文件必须一条都没有。"""
    base = _cfg()["baseline"]
    over = {p: "%d > %d" % (n, base.get(p, 0))
            for p, n in _hits().items() if n > base.get(p, 0)}
    assert not over, (
        "平台代码里新增了业务词，换项目就串味。要么改成语言模式/项目配置，"
        "要么（确认合理时）显式记账：%s" % dict(list(over.items())[:6]))


def test_baseline_has_no_stale_entries():
    """账本里的文件必须还在：文件删了/改名了，数字留着会掩盖后来的新增。"""
    stale = [p for p in _cfg()["baseline"]
             if not os.path.isfile(os.path.join(ROOT, p.replace("/", os.sep)))]
    assert not stale, "账本里有已不存在的文件，请同步删掉：%s" % stale[:6]


def test_baseline_values_are_sane():
    for path, n in _cfg()["baseline"].items():
        assert isinstance(n, int) and n > 0, "%s 的账本值不合理：%r" % (path, n)


# ------------------------------------------------------- 已清理的地方别再长回来
def test_traceability_has_no_business_words():
    """边界特征词已外置到项目配置，这段代码是最容易被顺手加回业务词的地方。"""
    text = io.open(os.path.join(ROOT, "core", "generator", "traceability.py"),
                   encoding="utf-8").read()
    hits = [w for w in _cfg()["words"] if w in text]
    assert not hits, "traceability 里又出现业务词了：%s（应写项目 trace_boundary.json）" % hits


def test_trace_boundary_platform_config_is_generic():
    """平台级边界词表只放通用技术口径；业务词属于项目，放平台级会串味。"""
    path = os.path.join(ROOT, "config", "trace_boundary.json")
    with io.open(path, encoding="utf-8") as f:
        kws = json.load(f).get("keywords") or []
    hits = [w for w in _cfg()["words"] for k in kws if w in k]
    assert not hits, "config/trace_boundary.json 里混进了业务词：%s" % hits
