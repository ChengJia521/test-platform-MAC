# -*- coding: utf-8 -*-
"""通用性闸（结构版）：禁止在共享层**新增**硬编码的中文字面量表。

为什么与 `test_generic_business_words.py` 并存而不是合并：
那条闸是**黑名单**——只有当某个项目词已经被登记进 `config/business_words.json`
才会报红。它拦不住新造的词表：2026-11-14 我在 `core/` 里写了一份
`("中心","列表","看板","工作台"…)` 的后缀表，一个词都不在黑名单里，闸全绿放行，
用户当场指出「这个问题你也犯了」。黑名单治不了新词，只能靠结构判据。

判据（与已有 `business_words.json` 同一套「只许减不许增」口径）：
`ast` 解析 core/、web/ 下每个 .py，数「中文短串字面量 ≥3 个的 tuple/list/set」；
账本 `config/vocab_budget.json` 记每个文件当前**允许的表数量**：
- 超出账本 → 红（你在共享层新加了一张词表）；
- 未记账的新文件 → 上限 0，出现即红；
- 想合法新增 → 改账本并留痕（`_meta.reason`），与 business_words 同一条路；
- 但**更好的路**：把词表挪进 `data/projects/<项目>/config/`，共享层只留读取逻辑。

为什么不是「一律禁止」：存量 300+ 张表是历史事实，一刀切会把整个生成层判死，
第二周就有人把闸注释掉——那还不如留一条能长期开着的闸。
"""

from __future__ import annotations

import ast
import io
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = os.path.join(ROOT, "config", "vocab_budget.json")
# 只查共享层；data/ 是项目专属内容，天然允许有词表。
SCOPE = ("core", "web")


def _is_cn(value) -> bool:
    """中文短串：≥2 字且含汉字（纯英文/数字的枚举不算项目词）。"""
    if not isinstance(value, str) or len(value) < 2 or len(value) > 30:
        return False
    return any("\u4e00" <= ch <= "\u9fa5" for ch in value)


def _tables(path: str) -> int:
    """该文件里「中文短串 ≥3 个的字面量容器」的个数。"""
    try:
        tree = ast.parse(io.open(path, encoding="utf-8").read())
    except (SyntaxError, OSError):
        return 0
    n = 0
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            continue
        cn = [e for e in node.elts
              if isinstance(e, ast.Constant) and _is_cn(e.value)]
        if len(cn) >= 3:
            n += 1
    return n


def _hits() -> dict[str, int]:
    out: dict[str, int] = {}
    for d in SCOPE:
        base = os.path.join(ROOT, d)
        for dirpath, _dirs, files in os.walk(base):
            if "__pycache__" in dirpath:
                continue
            for fn in files:
                if not fn.endswith(".py"):
                    continue
                p = os.path.join(dirpath, fn)
                n = _tables(p)
                if n:
                    out[os.path.relpath(p, ROOT).replace("\\", "/")] = n
    return out


def _cfg() -> dict:
    with io.open(CFG, encoding="utf-8") as f:
        return json.load(f)


def _allowed() -> dict[str, int]:
    """账本允许值。

    支持两种写法，避免账本变成一次性快照、每次改代码都要手改：
    `files`（逐文件精确值）与 `dirs`（目录级上限，目录下**表总数**不得超过）。
    目录级优先用来说明「这块存量就是这么多，别再涨」。
    """
    cfg = _cfg()
    files = dict(cfg.get("files") or {})
    for d, val in (cfg.get("dirs") or {}).items():
        prefix = d.rstrip("/") + "/"
        got = 0
        for rel, n in _hits().items():
            if rel.startswith(prefix):
                got += n
        if got > int(val):
            files[f"{prefix}*（目录合计）"] = int(val)
    return files


def test_ledger_is_wellformed():
    cfg = _cfg()
    assert isinstance(cfg.get("files") or {}, dict), "账本 files 必须是对象"
    assert isinstance(cfg.get("dirs") or {}, dict), "账本 dirs 必须是对象"
    assert cfg.get("_meta"), "账本要有 _meta 说明口径，否则下一个人不知道能不能改"


def test_no_file_exceeds_its_vocab_budget():
    """共享层不许出现账本之外的词表；账本内的文件不许涨。"""
    allowed = _all = None
    cfg = _cfg()
    files = dict(cfg.get("files") or {})
    dirs = dict(cfg.get("dirs") or {})
    hits = _hits()

    over: dict[str, str] = {}
    for rel, n in hits.items():
        # 目录级上限优先（更稳，不用逐文件记账）
        dir_cap = None
        for d, val in dirs.items():
            if rel.startswith(d.rstrip("/") + "/"):
                dir_cap = int(val)
                break
        if dir_cap is not None:
            continue                      # 目录级在下面单独核总量
        cap = int(files.get(rel, 0))
        if n > cap:
            over[rel] = f"{n} > {cap}"

    for d, val in dirs.items():
        prefix = d.rstrip("/") + "/"
        got = sum(n for rel, n in hits.items() if rel.startswith(prefix))
        if got > int(val):
            over[f"{prefix}*（目录合计）"] = f"{got} > {int(val)}"

    assert not over, (
        "共享层新增了硬编码中文字面量表（换项目就串味）。优先把它挪进 "
        "data/projects/<项目>/config/，只留读取逻辑；确属语言结构才改 "
        "config/vocab_budget.json 记账并写明理由：%s" % dict(list(over.items())[:8]))


def test_ledger_has_no_stale_entries():
    """账本里记的文件必须还在；文件没了数字留着会掩盖后来的新增。"""
    cfg = _cfg()
    stale = [p for p in (cfg.get("files") or {})
             if not p.endswith("（目录合计）")
             and not os.path.isfile(os.path.join(ROOT, p.replace("/", os.sep)))]
    assert not stale, "账本里有已不存在的文件，请同步删掉：%s" % stale[:6]
