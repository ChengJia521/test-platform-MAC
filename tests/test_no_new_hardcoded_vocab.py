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
import glob
import io
import json
import os

import pytest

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


def test_directory_cap_is_retired():
    """目录合计闸已废弃（2026-12-14）：合计上限会被别的文件摊平，等于开门。

    改按文件明细记账后，`dirs` 必须保持为空——再往里塞一个目录上限，
    就等于重新允许「这个文件涨、那个文件降」互相抵消。
    """
    assert not (dict(_cfg().get("dirs") or {})), (
        "config/vocab_budget.json 的 dirs 已废弃，请按文件明细记 files")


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


# ---- 数据驱动的串味闸（2026-12-11）----------------------------------------
# 上面的结构闸数「代码形状」，看不见单个字符串里的词表。这条换个思路：判据来自
# 数据——把 data/projects/*/config/ 里登记的角色名/账号名收集起来，断言它们不以
# 子串形式出现在 core/ 的**活代码**字面量里。集合随配置自动增长：新增一个项目，
# 覆盖范围自动扩大，不靠谁记得写测试。
#
# 口径与边界（别指望它包打天下）：
#   - 只看中文词：admin / user_001 这类 ASCII 登录名是通用占位，不算项目事实
#   - 只看活代码：docstring 与注释是叙述，不参与运行；它们里的项目名由评审把关
#   - 只看角色/账号：菜单名、数据集键暂不纳入，否则要先清理一批存量示例
#   - 它抓不到「用了一个任何项目都没登记的角色词」那种情况（那正是本闸诞生前的
#     事故形态），所以结构闸和评审都不能撤。

def _cjk_project_names() -> set:
    """data/projects/*/config/*.json 里登记的中文角色名/账号名。"""
    names = set()
    for path in glob.glob(os.path.join("data", "projects", "*", "config", "*.json")):
        try:
            data = json.loads(io.open(path, encoding="utf-8").read())
        except Exception:  # noqa: BLE001  配置坏了不能挡住闸，读不了就跳过
            continue
        if not isinstance(data, dict):
            continue
        for acct in data.get("accounts") or []:
            if not isinstance(acct, dict):
                continue
            for key in ("role", "user", "username"):
                value = str(acct.get(key) or "").strip()
                if _is_cn(value):
                    names.add(value)
    return names


def _live_literals(path: str):
    """(行号, 文本)：跳过 docstring 与注释，只留参与运行的字符串常量。"""
    src = io.open(path, encoding="utf-8").read()
    tree = ast.parse(src)
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", None)
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                docs.add(id(body[0].value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            yield node.lineno, node.value


def test_project_roles_do_not_leak_into_shared_code():
    names = _cjk_project_names()
    if not names:
        pytest.skip("项目配置里没有中文角色名，无从比对")
    hits = []
    for path in glob.glob(os.path.join("core", "**", "*.py"), recursive=True):
        try:
            for lineno, text in _live_literals(path):
                for name in names:
                    if name in text:
                        hits.append("%s:%s 含项目角色名「%s」" % (path, lineno, name))
        except SyntaxError:
            continue
    assert not hits, (
        "共享层活代码里出现了项目配置登记的角色名（换项目就串味）。"
        "改成从 config/env_profile.json 读，或把这项事实挪进项目配置：\n  "
        + "\n  ".join(hits[:10]))
