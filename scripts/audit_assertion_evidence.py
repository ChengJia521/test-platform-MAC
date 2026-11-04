"""断言证据审计：把「这条断言凭什么这么写」补齐并分档报告。

用法：
  python scripts/audit_assertion_evidence.py            # 只读审计（默认）
  python scripts/audit_assertion_evidence.py --apply     # 补齐并落盘
  python scripts/audit_assertion_evidence.py --project 某项目 --verbose
  python scripts/audit_assertion_evidence.py --upgrade --apply   # 补侦察后升档并落盘

背景：`registry_schema.validate_assertions` 要求 det/llm 级条目带 evidence，而
`Cache.put()` 历史上从不写这个字段，于是缓存的断言能跑却无据可查。本脚本按
`assertion_evidence_infer` 的规则回填，并把「证据强度弱」的条目单独列出——
那些才是换项目时最该先复核的部分。

口径（别把「补齐」当「全部有据」）：
  strong   快照/探针命中文本字面量，页面确实有这行字；
  medium   控件名在侦察映射表里（控件存在，取值真值以用例为准）；
  partial  控件名与映射表只是近似匹配（全半角括号/拼合名差异），建议对齐；
  weak     控件名未进映射表（靠语义降级链定位）、纯结构断言，或断文案但侦察没覆盖；
  note     老条目里的整段人工说明文本（诚实但机器核不了，需人工过一遍）；
  none     推不出证据，保持空——不编占位串充数。
只有 kind 为 det/llm 且非 weak 的条目受「必须有证据」约束，其余不计入缺口。
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ui import assertion_evidence_infer as inf  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "data", "kb", "assertions")
TIERS = ("strong", "medium", "partial", "weak", "note", "none")
# 强度序（只用于「升档才覆盖」的判断，不参与分档本身）
_ORDER = {"strong": 5, "medium": 4, "partial": 3, "note": 2, "weak": 1, "none": 0}
# 这两类证据会随侦察数据变多而变强，其它前缀重推也不会变，白费时间
_UPGRADABLE = ("text_unverified#", "field_map_miss#")


def _projects(only: str = "") -> list[str]:
    out = [os.path.splitext(os.path.basename(p))[0]
           for p in sorted(glob.glob(os.path.join(ROOT, "*.json")))]
    return [p for p in out if not only or p == only]


def audit(project: str, apply: bool = False, verbose: bool = False,
          upgrade: bool = False) -> dict:
    path = os.path.join(ROOT, project + ".json")
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    rows = data.get("rows") or {}
    st = {"total": len(rows), "need": 0, "had": 0, "filled": 0, "upgraded": 0}
    buckets: dict[str, list] = {g: [] for g in TIERS}
    approx: list[str] = []
    hard: list[str] = []
    dead: list[str] = []
    changed = False
    from core.ui import assertion_cache as _ac
    from core.ui import assertion_evidence as _gate
    for k, v in rows.items():
        if not isinstance(v, dict):
            continue
        code = str(v.get("code") or "")
        kind = str(v.get("kind") or "llm")
        need = kind in ("det", "llm") and not v.get("weak")
        before = str(v.get("evidence") or "").strip()
        if need:
            st["need"] += 1
        if before:
            st["had"] += 1
            # 侦察数据变多之后（例如探针补采了结果区），弱证据应当能升档。
            # 只升不降、只对「靠侦察才能变强」的两种前缀重推：`note` 里是人工
            # 判断说明，任何规则结果都不该盖掉它。
            if upgrade and before.startswith(_UPGRADABLE):
                got = inf.infer(code, project)
                if _ORDER[inf.grade(got)] > _ORDER[inf.grade(before)]:
                    st["upgraded"] += 1
                    if apply:
                        v["evidence"] = got
                        changed = True
        else:
            got = inf.fill_row(v, project)
            if got:
                st["filled"] += 1
                changed = True
        # 死条目：证据门在生成期就会下架它（动态计数无快照/文档话术/构件名），
        # 留着只会让「缓存有 N 条」这个数字虚高，实际一条都用不上。
        try:
            with _ac.use(project):
                why = _gate.cache_evidence(k, code, str(v.get("module") or ""))
        except Exception:                   # noqa: BLE001
            why = ""
        if why:
            dead.append("%s ← %s" % (k[:52], why[:44]))
        ev = str(v.get("evidence") or "").strip()
        if not need:
            continue                        # weak/todo 允许无证据，不进缺口口径
        g = inf.grade(ev)
        buckets[g].append((k, ev))
        if g == "none":
            hard.append(k)
        elif g == "partial":
            approx.append(ev.split("field_map_partial#", 1)[-1])

    if apply and changed:
        data.setdefault("_meta", {})["evidence_backfill"] = {
            "at": time.strftime("%Y-%m-%d %H:%M:%S"), "filled": st["filled"],
            "upgraded": st["upgraded"]}
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1, sort_keys=True)

    print("== %s" % project)
    print("   条目 %d｜需证据 %d｜原有 %d｜本次补 %d｜可升档 %d"
          % (st["total"], st["need"], st["had"], st["filled"], st["upgraded"]))
    for g in TIERS:
        print("   %-8s %3d" % (g, len(buckets[g])))
        if verbose:
            for k, ev in buckets[g][:20]:
                print("      · %-44s | %s" % (k[:44], ev[:52] or "(空)"))
    if approx:
        print("   近似匹配（把用例侧控件名对齐到映射表侧，可省一层语义降级）：")
        for a in approx[:12]:
            print("      ·", a)
    if buckets["note"]:
        print("   人工说明型证据 %d 条（老格式，无法机器核对）：" % len(buckets["note"]))
        for k, ev in buckets["note"][:5]:
            print("      · %-30s | %s" % (k[:30], ev[:60]))
    if hard:
        print("   仍无证据 %d 条（需人工复核或补侦察）：" % len(hard))
        for k in hard[:12]:
            print("      ·", k[:60])
    if dead:
        print("   死条目 %d 条（证据门在生成期必然下架，实际用不上）：" % len(dead))
        for d in dead[:8]:
            print("      ·", d)
    st["hard"] = len(hard)
    st["approx"] = len(approx)
    st["dead"] = len(dead)
    return st


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default="", help="只审计某个项目")
    ap.add_argument("--apply", action="store_true", help="补齐证据并落盘")
    ap.add_argument("--verbose", action="store_true", help="列出每档明细")
    ap.add_argument("--upgrade", action="store_true",
                    help="重推弱证据（补过侦察后升档；只升不降，不碰 note）")
    a = ap.parse_args()
    filled = hard = approx = dead = up = 0
    for p in _projects(a.project):
        st = audit(p, apply=a.apply, verbose=a.verbose, upgrade=a.upgrade)
        filled += st["filled"]
        hard += st.get("hard", 0)
        approx += st.get("approx", 0)
        dead += st.get("dead", 0)
        up += st["upgraded"]
    print("\n合计：补 %d 条｜可升档 %d 条｜近似待对齐 %d 条｜仍无证据 %d 条｜死条目 %d 条"
          % (filled, up, approx, hard, dead))
    if not a.apply and (filled or up):
        print("（只读模式，未落盘；加 --apply 写回）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
