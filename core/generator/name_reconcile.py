"""reconcile：备注里「实测口径待确认」名的候选归正（独立模块，控制 fact_observed 体量）。

归正条件刻意收紧：候选必须唯一最优、相似度达标，且**双向都不是对方的子串**
——砍修饰词（页面名→它的尾词）那类采纳，词面相似度答不了该不该换，只有真页能回答，
宁可全留人工核对，不自动改错。
"""
from __future__ import annotations

import re

from core.generator.fact_observed import _MARK, _near, _split_mark

def reconcile(cases: list, project: str, cols: tuple = ("用例标题", "测试步骤", "预期结果"),
              min_share: float = 0.6) -> tuple[list, dict]:
    """对已判 miss 的名字按备注候选自动归正。

    门槛从严（错一个词比留着待确认更伤）：候选里只有**唯一**一个相似度
    ≥min_share 的名字才采纳；两个候选分不开、相似度不够、或压根没有候选的，
    一律留给人工/真机核对。只换「」内的词，备注核对段同步重建。
    """
    import difflib

    from core.ui import menu_tree, page_evidence as pe

    # 菜单名有独立出处（菜单树），不许被「字面相近」改掉——砍修饰词这种
    # 采纳就是事故。树里的名字一律跳过，留给菜单域的核对链。
    menus: set[str] = set()

    def _collect(o) -> None:
        if isinstance(o, dict):
            for k, v in o.items():
                menus.add(str(k))
                _collect(v)
        elif isinstance(o, list):
            for x in o:
                _collect(x)
        elif isinstance(o, str):
            menus.add(o)

    try:
        _collect(menu_tree.tree(project))
    except Exception:                          # noqa: BLE001  菜单树缺了不拦归正
        pass
    # 路由表标题也是菜单出处（顶层路由不一定在侧边菜单树里）。
    import glob as _glob
    import json as _json
    for f in _glob.glob(os.path.join("data", "kb", "selectors", project, "bsk_routes.json")):
        try:
            for r in (_json.load(open(f, encoding="utf-8")).get("routes") or []):
                t = str(r.get("menu") or r.get("title") or "")
                if t:
                    menus.add(t)
        except Exception:                      # noqa: BLE001
            pass
    stats = {"cases": 0, "adopted": 0, "kept": 0, "no_cand": 0, "menu_kept": 0,
             "detail": []}
    out = []
    for c in cases or []:
        if not isinstance(c, dict):
            out.append(c)
            continue
        remark = str(c.get("备注") or "")
        head = _MARK + "："
        if head not in remark:
            out.append(c)
            continue
        parts = remark.split("｜")
        seg = parts[-1]
        if not seg.startswith(head):
            out.append(c)
            continue
        adopted: dict[str, str] = {}
        kept: list[str] = []
        for e in seg[len(head):].split("；"):
            e = e.strip()
            if not e:
                continue
            m = re.match(r"「([^」\n]{1,60})」(.*)", e)
            if not m:
                kept.append(e)
                continue
            name, tail = m.group(1), m.group(2)
            if name in menus:
                stats["menu_kept"] += 1
                kept.append(e)
                continue
            # 候选是 verify() 用「、」拼的裸词（非「」引用）：拆末段冒号后的列表。
            cands = ([x.strip() for x in tail.split("：")[-1].split("、") if x.strip()]
                     if "字面相近名" in tail else [])
            if not cands:
                stats["no_cand"] += 1
                kept.append(e)
                continue
            scored = sorted(((difflib.SequenceMatcher(None, name, x).ratio(), x)
                             for x in cands), reverse=True)
            best_r, best = scored[0]
            second_r = scored[1][0] if len(scored) > 1 else -1.0
            # 名字是候选的超集（砍修饰词后撞词）时不采纳：更具体的名字该不该换
            # 短名只有真页能回答，词面相似度回答不了（「上级菜单→菜单」类事故）。
            if best_r >= min_share and best_r - second_r >= 0.15 \
                    and best not in name and name not in best:
                adopted[name] = best
                kept.append(f"「{name}」→ 已采纳同页实名「{best}」（相似度 {best_r:.2f}）")
                stats["detail"].append(f"{name}→{best}")
            else:
                stats["kept"] += 1
                kept.append(e)
        if not adopted:
            out.append(c)
            continue
        patched = dict(c)
        for col in cols:
            t = str(patched.get(col) or "")
            for name, best in adopted.items():
                t = t.replace(f"「{name}」", f"「{best}」")
            patched[col] = t
        new_note = head + "；".join(kept) if kept else ""
        patched["备注"] = "｜".join(parts[:-1] + ([new_note] if new_note else []))
        stats["cases"] += 1
        stats["adopted"] += len(adopted)
        out.append(patched)
    return out, stats
