"""探针门控与文案漂移台账（P1，2026-11-15）。

从 `state_facts` 拆出来：本模块的判据是「这页还要不要探」，facts 管的是
「探到了什么」，两者读者不同（侦察/执行 vs 断言生成），且 facts 已顶到 300 行。

门控（借 Stagehand「重放缓存、变了才重探」）：重扫一页时默认 DOM 的文本签名与
上次一致 → 跳过全部只读探针（探针是侦察里唯一分钟级的部分），结构照常重采。
UI 改动后的重扫只为改过的页付探针时间。签名口径与 L2.5 同源（`locator_heal`），
两条路必须算出同一个串，否则「门控说没变」和「降级链说像同一页」会互相打脸。

回捞（借 Healenium 治愈台账）：库里探得到的文案在真机执行时报「页面上不存在」
（B 类失败）→ 这句话八成被开发改了，记进 `_stale.json` 给人看、供复采；
复采/快照里还找得到就自动销账。

`_` 前缀文件不是页面事实，`state_facts.load_raw` 会跳过它，不会污染证据索引。
ponytail: 面板内部的改动不反映在默认 DOM 签名里——面板漂移靠 `_stale` 回捞兜，
全量比面板签名等 agent 补洞（P2）上线再一起做。
"""

from __future__ import annotations

import json
import os
import time

from core.ui import state_facts as sf
from core.ui.locator_heal import text_sig           # noqa: F401  （对外同名转出）


def live_sig(page) -> str:
    """当前默认视图 DOM 的文本签名；取不到 DOM 返回空串（空串=不门控，照探）。"""
    try:
        return text_sig(page.content() or "")
    except Exception:                              # noqa: BLE001
        return ""


def saved_sig(project: str, path: str) -> str:
    """上次落库的签名；空串 = 没记过（必须探，宁多勿漏）。"""
    return str((sf.load_raw(project).get(sf.page_name(path)) or {}).get("sig") or "")


def has_facts(project: str, path: str) -> bool:
    """这页是否已有试探事实：从没探过的页不门控（否则旧 env=off 的库永远空着）。"""
    return bool((sf.load_raw(project).get(sf.page_name(path)) or {}).get("probes"))


def skip_probe(project: str, path: str, live: str) -> bool:
    """这页本轮要不要跳过探针。判定只在这一处，侦察侧不再复制条件。"""
    return bool(live) and has_facts(project, path) and live == saved_sig(project, path)


def gate(page, project: str, path: str) -> tuple[str, bool]:
    """回默认视图后问一次「要不要探」：返回 (本轮签名, 是否跳过)。

    任何异常 = 失灵，按「照探」处理（宁多勿漏）。
    """
    try:
        live = live_sig(page)
        return live, skip_probe(project, path, live)
    except Exception:                              # noqa: BLE001
        return "", False


def finish(page, project: str, path: str, live: str, html_files: list[str]) -> int:
    """本轮扫描收尾：签名落库（跳过轮也落——跳过即证明未变），并销掉快照里
    还在的待复采文案；返回销账条数。失败静默（门控是增益，不拦侦察）。"""
    try:
        put_sig(project, path, live or live_sig(page))
        import glob
        mine = html_files + glob.glob(os.path.join(
            sf.dir_of(sf.safe_project(project)),
            sf.page_name(path) + "*.probe.html"))
        return reconcile_stale(project, [f for f in mine if f])
    except Exception:                              # noqa: BLE001
        return 0


def put_sig(project: str, path: str, sig: str) -> None:
    """把本轮签名记回该页文件；空签名不写（写了就等于宣布「下次别探」）。"""
    if not str(sig or "").strip():
        return
    whole = sf.load_raw(project)
    key = sf.page_name(path)
    page = whole.get(key) or {"path": path, "probes": []}
    page["sig"] = sig
    page["sig_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    whole[key] = page
    out = sf.file_of(project, path)
    try:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(whole, fh, ensure_ascii=False, indent=1)
        sf.reset_cache()
    except OSError:
        pass


# ------------------------------------------------------------------ 漂移台账

def _stale_file(project: str) -> str:
    return os.path.join(sf.dir_of(project), "_stale.json")


def load_stale(project: str) -> dict:
    try:
        with open(_stale_file(project), encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:                              # noqa: BLE001
        return {}
    return data if isinstance(data, dict) else {}


def mark_stale(project: str, phrase: str, case: str = "") -> bool:
    """执行期发现「库里有这句话、页面上找不到」→ 记待复采（同文案合并计数）。

    太短的文案（`keep=False`）不记：什么都回捞会把每个断言错都当成漂移，台账会淹。
    """
    want = str(phrase or "").strip()
    if not want or not sf.keep(want):
        return False
    proj = sf.safe_project(project)
    whole = load_stale(proj)
    hit = whole.get(want) or {}
    whole[want] = {"count": int(hit.get("count") or 0) + 1,
                   "cases": sorted({*(hit.get("cases") or []), str(case or "")})[:5],
                   "at": time.strftime("%Y-%m-%d %H:%M:%S")}
    try:
        os.makedirs(sf.dir_of(proj), exist_ok=True)
        with open(_stale_file(proj), "w", encoding="utf-8") as fh:
            json.dump(whole, fh, ensure_ascii=False, indent=1)
    except OSError:
        return False
    return True


def stale_list(project: str) -> list[dict]:
    """待复采清单（按最近一次失败倒序）：{phrase, count, cases, at}。"""
    rows = [dict(v, phrase=k) for k, v in load_stale(project).items()
            if isinstance(v, dict)]
    return sorted(rows, key=lambda r: str(r.get("at") or ""), reverse=True)


def clear_stale(project: str, phrases) -> int:
    """复采又见到这些文案 → 说明页面没改（失败是场景/时序问题），销账。"""
    whole = load_stale(project)
    hit = 0
    for p in {str(x or "").strip() for x in phrases or []}:
        if p in whole:
            whole.pop(p)
            hit += 1
    if hit:
        try:
            with open(_stale_file(sf.safe_project(project)), "w",
                      encoding="utf-8") as fh:
                json.dump(whole, fh, ensure_ascii=False, indent=1)
        except OSError:
            return 0
    return hit


def reconcile_stale(project: str, html_files: list[str]) -> int:
    """本轮快照文本里还能找到某条待复采文案 → 它没漂移，销账。

    判据只认页面实抓（静态快照 + 查询后的 `*.probe.html`）；本轮一个文件都
    读不到时不销账——没证据不等于没改。
    """
    whole = load_stale(project)
    if not whole or not html_files:
        return 0
    blob = ""
    for f in html_files:
        try:
            blob += open(f, encoding="utf-8", errors="ignore").read()
        except Exception:                          # noqa: BLE001
            continue
    if not blob:
        return 0
    return clear_stale(project, [k for k in whole if k in blob])
