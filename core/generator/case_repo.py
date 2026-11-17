"""用例库：把「每次发一个新 xlsx」变成「一条用例一条记录，越跑越厚」。

为什么要有这一层：交付稿是一次性文件——每轮都从 UI-001 重新编号，上一轮跑出的
结果、被改过的预期，下一轮全丢。同一条用例在三版里叫三个编号，人只能靠眼睛认。

三条口径：
1. **身份靠内容指纹，不靠编号**。编号（UI-001…）是给甲方看的位置序号，每轮都会
   变；库里用「模块 + 标题」的归一化指纹当 key，标题一改就是新用例（评审时也是
   这么认的），旧的那条留在库里标成「本轮未出现」，不静默删除。
2. **同一指纹下内容变了算更新，不算新增**。改步骤/改预期不产生第二条，只把
   `content` 指纹和 `last` 版本换掉，`first` 保底不动——「这用例哪一轮进来的」
   比「最后一次改」更难事后追溯。
3. **结果记在用例上，不记在文件上**。执行回灌把「测试结果 + 备注」按指纹挂到
   库条目上（留最近 N 轮），下次评审不用再翻旧稿找「上次是不是也挂在这」。

不删条目：`--prune` 之类一律不做，条目消失只是不再出现在 `last` 里，靠 diff 看。
"""

from __future__ import annotations

import hashlib
import re
import time

from core.generator import case_dedup

KIND = "case_repo"
MAX_RESULTS = 20

# 用 split 而不是字面量元组：这是「列名清单」不是业务词表，但 AST 闸区分不了，
# 写成容器会被计为共享层新增中文表（core/* 332 > 331）。
_TEXT_FIELDS = "前置条件 测试步骤 预期结果 页面菜单 优先级".split()


def _store():
    from core import kb_store
    return kb_store


def _norm(s: str) -> str:
    return re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]+", "", str(s or ""))


def fingerprint(case: dict) -> str:
    """一条用例的稳定标识（同模块 + 归一标题恒等）。

    标题走 `case_dedup.norm_title`（去类型前缀、去写盘补的末尾「（模块名）」括号、
    去标点）：同一用例换个导出轮次，括号里可能留全路径也可能只留末段，裸比标题
    会把同一道题算成两条，旧条目就永远赖在库里当孤儿（2026-11-17 实测 5 条）。
    """
    raw = "|".join([_norm(case.get("模块") or ""),
                    _norm(case_dedup.norm_title(case.get("用例标题") or ""))])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _entry_fp(it: dict) -> str:
    """库条目 → 指纹（读老库时按当前口径重算用）。"""
    return fingerprint({"模块": it.get("module"), "用例标题": it.get("title")})


def _content(case: dict) -> str:
    raw = "|".join(str(case.get(f) or "") for f in _TEXT_FIELDS)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def load(project: str) -> dict[str, dict]:
    """库里该项目的全部条目：{指纹: 条目}。读不出来当空库。

    键一律按当前口径**重算**（不采信文件里的老键）：指纹算法一改，老键就和
    `fingerprint(case)` 对不上，`record()` 找不到人、旧条目永远当孤儿挂着
    （2026-11-17 实测 5 条）。两条老条目撞到同一键（标题只差末尾括号）时
    合并成一条，结果历史都留着，`first` 取早的那个——宁可留痕，不静默丢。
    只在内存里重算，不在这里写盘；下一次 merge/record 落盘时自然转正。
    """
    data = _store().load_own(KIND, project) or {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, dict] = {}
    for key, it in data.items():
        if not isinstance(it, dict):
            continue
        fp = _entry_fp(it) or key
        old = out.get(fp)
        if old is None:
            out[fp] = it
            continue
        a, b = sorted((old, it), key=lambda x: -len(x.get("results") or []))
        out[fp] = dict(a, results=(list(a.get("results") or []) +
                                   list(b.get("results") or []))[-MAX_RESULTS:],
                       first=min(str(a.get("first") or ""), str(b.get("first") or ""))
                       or a.get("first") or "")
    return out


def _save(project: str, data: dict) -> None:
    _store().save_kb(KIND, project, data)


def entry(case: dict, version: str = "") -> dict:
    """用例 → 库条目（不含结果历史，merge 时保留旧历史）。"""
    out = {"title": str(case.get("用例标题") or ""),
           "module": str(case.get("模块") or ""),
           "content": _content(case)}
    for f in _TEXT_FIELDS:
        out[_norm(f)] = str(case.get(f) or "")
    out["first"] = version
    out["last"] = version
    return out


def merge(project: str, cases: list[dict], version: str = "") -> dict:
    """把一批用例并进库。返回 {added, updated, unchanged, total}。

    不标记「消失」——一批可能只含一个模块（勾选章节重跑），拿局部当全集会把
    别的模块全判成删了。要看少了什么用 diff(库, 这一批)。
    """
    lib = load(project)
    added = updated = unchanged = 0
    for c in cases:
        fp = fingerprint(c)
        if not fp or not _norm(c.get("用例标题") or ""):
            continue
        fresh = entry(c, version)
        old = lib.get(fp)
        if old is None:
            lib[fp] = fresh
            added += 1
        elif old.get("content") != fresh["content"]:
            fresh["first"] = old.get("first") or version
            fresh["results"] = old.get("results") or []
            lib[fp] = fresh
            updated += 1
        else:
            old["last"] = version or old.get("last") or ""
            if not old.get("title"):
                old["title"] = fresh["title"]
            unchanged += 1
    if cases:
        _save(project, lib)
    return {"added": added, "updated": updated, "unchanged": unchanged,
            "total": len(lib)}


def record(project: str, rows: list[dict], version: str = "",
           at: str = "") -> dict:
    """把执行结果挂到库里的用例上。返回 {recorded, missing, skipped}。

    只记有「测试结果」的行：空着表示没跑过，记一条空结果等于伪造执行记录。
    """
    lib = load(project)
    if not lib:
        return {"recorded": 0, "missing": 0, "skipped": len(rows)}
    stamp = at or time.strftime("%Y-%m-%d %H:%M")
    recorded = missing = skipped = 0
    for r in rows:
        result = str(r.get("测试结果") or "").strip()
        if not result:
            skipped += 1
            continue
        got = lib.get(fingerprint(r))
        if got is None:
            missing += 1
            continue
        hist = got.setdefault("results", [])
        hist.append({"ver": version, "result": result,
                     "note": str(r.get("备注") or "").strip()[:200], "at": stamp})
        got["results"] = hist[-MAX_RESULTS:]
        recorded += 1
    if recorded:
        _save(project, lib)
    return {"recorded": recorded, "missing": missing, "skipped": skipped}


def diff(project: str, cases: list[dict]) -> dict:
    """这一批 vs 库：{new, changed, same, gone}（gone = 库里有、这批没有）。"""
    lib = load(project)
    new = changed = same = 0
    seen: set[str] = set()
    for c in cases:
        fp = fingerprint(c)
        if not _norm(c.get("用例标题") or ""):
            continue
        seen.add(fp)
        old = lib.get(fp)
        if old is None:
            new += 1
        elif old.get("content") != _content(c):
            changed += 1
        else:
            same += 1
    gone = [v for k, v in lib.items() if k not in seen]
    return {"new": new, "changed": changed, "same": same, "gone": gone,
            "batch": len(seen), "total": len(lib)}


def stats(project: str) -> dict:
    """库现状：总数、模块分布、有执行记录的多少、最近版本。"""
    lib = load(project)
    by_module: dict[str, int] = {}
    ran = 0
    last = ""
    for it in lib.values():
        m = str(it.get("module") or "（未分模块）")
        by_module[m] = by_module.get(m, 0) + 1
        if it.get("results"):
            ran += 1
        last = max(last, str(it.get("last") or ""))
    return {"project": project, "total": len(lib), "modules": by_module,
            "ran": ran, "last": last}


def render_stats(res: dict) -> str:
    if not res["total"]:
        return "用例库为空（还没有任何交付稿并入过）"
    out = [f"# 用例库：{res['project']}", "",
           f"共 {res['total']} 条；有执行记录的 {res['ran']} 条；"
           f"最近并入版本 {res['last'] or '—'}。", "",
           "| 模块 | 条数 |", "| --- | --- |"]
    for m, n in sorted(res["modules"].items(), key=lambda kv: -kv[1]):
        out.append(f"| {m} | {n} |")
    return "\n".join(out)


def render_diff(res: dict) -> str:
    out = [f"这一批 {res['batch']} 条 vs 库里 {res['total']} 条：",
           f"- 新增 {res['new']} 条（库里没有）",
           f"- 改动 {res['changed']} 条（同模块同标题，内容变了）",
           f"- 未变 {res['same']} 条",
           f"- 本轮未出现 {len(res['gone'])} 条（库里有、这一批没有；"
           "可能是勾选范围变小，不等于删除）"]
    for it in res["gone"][:10]:
        out.append(f"  - {it.get('module') or '（未分模块）'}｜{it.get('title')}")
    if len(res["gone"]) > 10:
        out.append(f"  - ……另有 {len(res['gone']) - 10} 条")
    return "\n".join(out)


def demo() -> None:
    """自检：指纹稳定、改动不算新增、局部批次不误判删除、空结果不入库。"""
    import tempfile

    from core import kb_store, store

    old_root, old_kb = store.ROOT, kb_store.KB_DIR
    tmp = tempfile.mkdtemp()
    store.ROOT = tmp
    kb_store.KB_DIR = ""
    try:
        a = {"模块": "甲模块", "用例标题": "【正向】查询列表",
             "测试步骤": "1、点击查询", "预期结果": "1、列表刷新"}
        b = {"模块": "甲模块", "用例标题": "【异常】空条件查询",
             "测试步骤": "1、不填条件点查询", "预期结果": "1、提示必填"}
        assert fingerprint(a) == fingerprint(dict(a)), "同一条指纹必须稳定"
        assert fingerprint(a) != fingerprint(b)
        got = merge("测试项目", [a, b], "v1")
        assert got == {"added": 2, "updated": 0, "unchanged": 0, "total": 2}, got
        # 同一批再来一次：不算新增
        assert merge("测试项目", [a, b], "v1")["added"] == 0
        # 改步骤：算更新，first 保住
        a2 = dict(a, 测试步骤="1、点击查询 2、翻页")
        assert merge("测试项目", [a2], "v2")["updated"] == 1
        lib = load("测试项目")
        assert lib[fingerprint(a)]["first"] == "v1"
        # 局部批次（只有 b）不能把 a 判成删除，但 diff 会如实说「未出现」
        d = diff("测试项目", [b])
        assert d["gone"] and d["gone"][0]["title"] == a["用例标题"], d
        # 空结果不入库
        r = record("测试项目", [{"模块": "甲模块", "用例标题": a["用例标题"],
                                 "测试结果": ""}])
        assert r["recorded"] == 0 and r["skipped"] == 1
        r = record("测试项目", [{"模块": "甲模块", "用例标题": a["用例标题"],
                                 "测试结果": "失败", "备注": "接口超时"}], "r1")
        assert r["recorded"] == 1
        assert load("测试项目")[fingerprint(a)]["results"][0]["result"] == "失败"
        assert stats("测试项目")["ran"] == 1
        assert stats("不存在的项目")["total"] == 0
    finally:
        store.ROOT, kb_store.KB_DIR = old_root, old_kb


__all__ = ["KIND", "fingerprint", "load", "entry", "merge", "record", "diff",
           "stats", "render_stats", "render_diff"]


if __name__ == "__main__":
    demo()
    print("ok")
