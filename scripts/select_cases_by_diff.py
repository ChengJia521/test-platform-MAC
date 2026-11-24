"""变更 → 受影响用例子集（变更—影响—用例映射的后半截）。

复用 core.generator.diff_surface.parse() 解析 diff 的 routes，
再经页面快照/路由表把 route 映射到存量用例的「页面菜单」，输出待回归子集。
不调模型、不改 core、不改 prompt。

用法:
  python scripts/select_cases_by_diff.py <diff.txt> <cases.xlsx> --project 冷链物流综合平台 --out subset.xlsx
  python scripts/select_cases_by_diff.py --self-test
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from openpyxl import Workbook, load_workbook

from core.generator.diff_surface import parse as parse_diff

SEG = re.compile(r"[>→／/]")


def _norm(s: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def read_cases(path: str | Path) -> tuple[list[str], list[dict]]:
    wb = load_workbook(path, read_only=True, data_only=True)
    # 多 sheet 交付稿的活动页常是「文档信息」，用例在「用例明细」——按表头找。
    ws = wb.active
    for name in wb.sheetnames:
        first = next(wb[name].values, ())
        if any(str(c or "").strip() == "用例编号" for c in first):
            ws = wb[name]
            break
    rows = list(ws.values)
    wb.close()
    head = [str(x or "") for x in rows[0]]
    out = []
    for r in rows[1:]:
        if any(str(x or "").strip() for x in r):
            out.append(dict(zip(head, r)))
    return head, out


def menu_segments(row: dict) -> set[str]:
    return {s.strip() for s in SEG.split(str(row.get("页面菜单") or "")) if s.strip()}


def hit(row: dict, labels: set[str]) -> bool:
    segs = menu_segments(row)
    return any(label in seg or seg in label for label in labels for seg in segs)


def route_labels(project: str, path: str, case_segments: set[str],
                 selectors_root: Path | None = None) -> tuple[set[str], list[Path]]:
    """route → 页面菜单标签。证据：路由表 + 菜单树 + 对应页面快照。

    # ponytail: 只认「少数快照才出现」的中文标签作为页面别名；全局菜单词会命中
    # 所有快照，不能用于收敛。若别名不准，改用人工维护 route→菜单别名表。
    """
    sel = (selectors_root or ROOT / "data" / "kb" / "selectors") / project
    labels: set[str] = set()
    routes_file = sel / "bsk_routes.json"
    if routes_file.exists():
        for item in json.loads(routes_file.read_text(encoding="utf-8")).get("routes", []):
            if _norm(item.get("path")) == _norm(path) and item.get("menu"):
                labels.add(str(item["menu"]))
    labels.discard("")

    snaps = sorted(sel.glob("*.html"))
    texts = {}
    for p in snaps:
        try:
            texts[p] = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
    key = _norm(path)
    matched = [p for p in texts if key and key in _norm(p.stem)]

    freq = {seg: 0 for seg in case_segments if len(seg) >= 2}
    for text in texts.values():
        for seg in freq:
            if seg in text:
                freq[seg] += 1
    ceiling = max(2, len(texts) * 0.08)
    specific = {seg for seg, n in freq.items() if n <= ceiling}
    for p in matched:
        label = re.search(r'class="tags-view-item"[^>]*>(.*?)<span', texts[p], re.S)
        if label:
            labels.add(re.sub(r"<[^>]+>", "", label.group(1)).strip())
        heading = re.search(r"<h1\b[^>]*>(.*?)</h1>", texts[p], re.S)
        if heading:
            htext = re.sub(r"<[^>]+>", "", heading.group(1)).strip()
            for seg in case_segments:
                if len(seg) >= 2 and seg in htext:
                    labels.add(seg)
        for seg in specific:
            if seg in texts[p]:
                labels.add(seg)
    labels.discard("")
    return labels, matched


def select(diff_text: str, project: str, rows: list[dict],
           selectors_root: Path | None = None) -> tuple[list[dict], dict]:
    surface = parse_diff(diff_text)
    paths = list(dict.fromkeys(r["path"] for r in surface.get("routes") or []))
    case_segments = set().union(*(menu_segments(r) for r in rows)) if rows else set()
    labels = set()
    unmapped = []
    uncovered = []
    snapshots = []
    for path in paths:
        got, snaps = route_labels(project, path, case_segments, selectors_root)
        snapshots.extend(snaps)
        if not got:
            unmapped.append(path)
            continue
        labels |= got
        if not any(hit(r, got) for r in rows):
            uncovered.append(path)
    chosen = [r for r in rows if hit(r, labels)]
    info = {
        "changed_routes": paths,
        "labels": sorted(labels),
        "snapshot_hits": len(snapshots),
        "no_label_route": unmapped,
        "uncovered_routes": uncovered,
        "total": len(rows),
        "selected": len(chosen),
        "ratio": round(len(chosen) / len(rows), 4) if rows else 0,
    }
    return chosen, info


def write_cases(path: str | Path, head: list[str], rows: list[dict]) -> None:
    wb = Workbook()
    ws = wb.active
    ws.append(head)
    for row in rows:
        ws.append([row.get(h) for h in head])
    wb.save(path)


def self_test() -> None:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        sel = base / "selectors" / "demo"
        sel.mkdir(parents=True)
        (sel / "bsk_routes.json").write_text(json.dumps({"routes": [
            {"menu": "仓库管理", "path": "/ops/coldStorage"},
            {"menu": "用户反馈", "path": "/user/feedback/list"}]}), encoding="utf-8")
        (sel / "ops-coldStorage.html").write_text(
            '<a class="tags-view-item" href="/ops/coldStorage">仓库管理</a><h1>冷库资源看板</h1>',
            encoding="utf-8")
        cx = base / "cases.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.append(["用例编号", "页面菜单", "预期结果"])
        ws.append(["T1", "运营管理 > 仓库管理", "通过"])
        ws.append(["T2", "运营管理 > 仓库管理", "通过"])
        ws.append(["T3", "运营管理 > 车辆管理", "通过"])
        wb.save(cx)
        head, rows = read_cases(cx)
        diff = "+++ b/src/ops.js\n@@ -1 +1,2 @@\n-  @get('/ops/coldStorage')\n+  @get('/ops/coldStorage')\n"
        chosen, info = select(diff, "demo", rows, base / "selectors")
        assert info["changed_routes"] == ["/ops/coldStorage"], info
        assert not info["no_label_route"] and not info["uncovered_routes"], info
        assert len(chosen) == 2, info
        out = base / "subset.xlsx"
        write_cases(out, head, chosen)
        head2, rows2 = read_cases(out)
        assert head2 == head and len(rows2) == 2
        # 回归：多 sheet 交付稿 + 菜单名包含关系（曾漏掉真实 FAIL 用例）
        cx2 = base / "cases2.xlsx"
        wb2 = Workbook()
        doc2 = wb2.active
        doc2.title = "文档信息"
        doc2.append(["项目", "内容"])
        ws2 = wb2.create_sheet("用例明细")
        ws2.append(["用例编号", "页面菜单", "预期结果"])
        ws2.append(["MC-1", "运营管理 > 用户反馈-反馈列表", "失败"])
        wb2.save(cx2)
        h2, r2 = read_cases(cx2)
        diff2 = chr(10).join(["+++ b/src/feedback.js", "@@ -1 +1,2 @@",
                              "+  @get('/user/feedback/list')"])
        c2, i2 = select(diff2, "demo", r2, base / "selectors")
        assert h2 == ["用例编号", "页面菜单", "预期结果"], h2
        assert len(c2) == 1 and c2[0]["用例编号"] == "MC-1", i2
    print("self-test PASS")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("diff", nargs="?", help="unified diff 文本")
    ap.add_argument("cases", nargs="?", help="存量用例 xlsx")
    ap.add_argument("--project", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()
    if args.self_test:
        self_test()
        return 0
    if not args.diff or not args.cases or not args.project:
        ap.error("需要 diff、cases、--project（或 --self-test）")
    diff_text = Path(args.diff).read_text(encoding="utf-8", errors="ignore")
    head, rows = read_cases(args.cases)
    chosen, info = select(diff_text, args.project, rows)
    out = args.out or str(Path(args.cases).with_name("affected_subset.xlsx"))
    write_cases(out, head, chosen)
    print(json.dumps({**info, "out": out}, ensure_ascii=False))
    if info["no_label_route"] or info["uncovered_routes"]:
        print("ALERT: 以下变更面未映射到用例: " +
              ", ".join(info["no_label_route"] + info["uncovered_routes"]), file=sys.stderr)
    if not chosen or info["ratio"] >= 0.9:
        print("ALERT: 子集未收敛（空集或 >=90% 全量），本次映射不可用", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
