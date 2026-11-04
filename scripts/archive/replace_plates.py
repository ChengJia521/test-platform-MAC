#!/usr/bin/env python3
"""车牌替换（阶段3）：按 plates.json 的 assignments 以用例标题精确替换。

做什么：
  1. 对目标 xlsx（缺省 = 执行真源 runs/20261027-173000/input.xlsx + cases/ui 归档）
     里命中的用例，替换其「测试步骤 / 预期结果」中的车牌文本；
  2. 改前自动落 `<file>.bak-stage3`（已存在则不覆盖最早备份，可重放）；
  3. 把预期结果里因替换而变化的行同步迁移 LLM 断言缓存
     （data/kb/assertions/<项目>.json，键=预期原文），避免缓存失配退化成 TODO；
  4. 产出 docs/车牌替换清单_YYYYMMDD.md（逐条 old→new + 理由 + 保留清单）。

红线：只替换 assignments 点名的用例；keep 清单（空态/边界）绝不碰；
     没命中的标题会在清单里显式列出，绝不静默跳过。
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PROJECT = "商用大数据"


def _plates_json() -> str:
    """plates.json：config/ 优先，遗留 data/ 位置兜底（core/project_config.py）。"""
    try:
        from core import project_config as _pc
        got = _pc.path(PROJECT, "plates.json")
        if got:
            return got
    except Exception:                          # noqa: BLE001
        pass
    return os.path.join(ROOT, "data", "projects", PROJECT, "data", "plates.json")


PLATES_JSON = _plates_json()
DEFAULT_FILES = [
    os.path.join(ROOT, "data", "projects", PROJECT, "runs",
                 "20261027-173000", "input.xlsx"),
    os.path.join(ROOT, "data", "projects", PROJECT, "cases", "ui",
                 "【商用大数据】-UI测试用例-修改后.xlsx"),
]
DOC = os.path.join(ROOT, "docs", "车牌替换清单_%s.md"
                   % _dt.date.today().strftime("%Y%m%d"))
# 特殊修复：缓存键里不含车牌、但 LLM 断言代码体引用了旧车牌的行
# （键=预期原文「地图上显示该车…」，代码里的车牌其实来自步骤上下文）。
SPECIAL_CODE_FIXES = {
    "地图上显示该车车辆图标定位，详情页标题区显示车牌号与车牌颜色":
        [("陕YH0009", "云F07017D")],
}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _key(s: str) -> str:
    """断言缓存键口径：空白归一 + 剥「N、」序号前缀（断言管线同款）。"""
    return re.sub(r"^\d+、", "", _norm(s))


def _header_map(ws) -> dict[str, int]:
    return {str(c.value).strip(): c.column for c in ws[1] if c.value is not None}


def patch_file(path: str, assigns: list[dict], keep_titles: list[str],
               save: bool = True) -> dict:
    """单文件替换；返回 {matched, cells, lines:[(old,new)]}。"""
    import openpyxl
    by_title = {a["title"]: a for a in assigns}
    wb = openpyxl.load_workbook(path)
    matched, cells, lines = set(), 0, []
    for ws in wb.worksheets:
        head = _header_map(ws)
        if "用例标题" not in head:
            continue
        ti, si, ei = head["用例标题"], head.get("测试步骤"), head.get("预期结果")
        for r in range(2, ws.max_row + 1):
            title = ws.cell(r, ti).value
            if not title or not str(title).strip():
                continue
            title = str(title).strip()
            a = by_title.get(title)
            if not a:
                continue
            matched.add(title)
            for col in (si, ei):
                if not col:
                    continue
                old = ws.cell(r, col).value
                if old is None:
                    continue
                new = str(old)
                for o, n in a["pairs"]:
                    new = new.replace(o, n)
                if new != str(old):
                    ws.cell(r, col).value = new
                    cells += 1
                    if col == ei:
                        ol, nl = str(old).split("\n"), new.split("\n")
                        if len(ol) == len(nl):
                            lines += [(o, n) for o, n in zip(ol, nl) if o != n]
    unmatched = [a["title"] for a in assigns if a["title"] not in matched]
    kept_hits = [t for t in keep_titles
                 if any(str(ws.cell(r, ti).value or "").strip() == t
                        for ws in wb.worksheets
                        if "用例标题" in _header_map(ws)
                        for r in range(2, (ws.max_row or 1) + 1))]
    if not save:
        wb.close()
        return {"file": path, "matched": sorted(matched), "cells": cells,
                "lines": lines, "unmatched": unmatched, "kept_hits": kept_hits}
    if cells and save:
        bak = path + ".bak-stage3"
        if not os.path.isfile(bak):
            import shutil
            shutil.copy2(path, bak)
        wb.save(path)
    wb.close()
    return {"file": path, "matched": sorted(matched), "cells": cells,
            "lines": lines, "unmatched": unmatched, "kept_hits": kept_hits}


def migrate_cache(line_map: dict[str, str], pairs: list[tuple[str, str]]) -> list[str]:
    """断言缓存键迁移：旧预期行 → 新预期行（代码体同步换车牌字面量）。

    代码替换的守卫：只有当 (old, new) 同时出现在「旧键 + 旧 code」和「新键」里
    才替换——同一旧车牌在不同用例映射到不同新车牌（蓝/黄绿），靠新键消歧。
    """
    from core.ui import assertion_cache as ac
    p = ac.path_for(PROJECT)
    if not os.path.isfile(p) or not (line_map or pairs):
        return []
    with open(p, encoding="utf-8") as fh:
        data = json.load(fh)
    moved = []

    def repair(key: str, entry: dict) -> dict:
        code = str(entry.get("code") or "") if isinstance(entry, dict) else ""
        if not code:
            return entry
        # 常规通道：新车牌已进键、旧车牌残留在 code → 按 (o,n) 对替换
        for o, n in pairs:
            if n in key and o in code and o != n:
                code = code.replace(o, n)
        # 特殊通道：键里没有车牌但 code 引用了被退役的旧车牌
        for o, n in SPECIAL_CODE_FIXES.get(key, []):
            code = code.replace(o, n)
        if code != entry.get("code"):
            entry = dict(entry)
            entry["code"] = code
        return entry

    for bucket in ("rows", "skipped"):
        src = data.get(bucket) or {}
        for old_key in list(src):
            new_key = line_map.get(_key(old_key))
            if new_key and new_key not in src:
                entry = src.pop(old_key)
                if bucket == "rows" and isinstance(entry, dict):
                    entry = repair(new_key, entry)
                src[new_key] = entry
                moved.append(new_key)
            elif old_key in src and bucket == "rows":
                src[old_key] = repair(old_key, src[old_key]) or src[old_key]
    if moved:
        data.setdefault("_meta", {})["updated"] = _dt.datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S")
    # repair 通道可能只改 code 不移动键，也要落盘
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    return moved


def write_doc(results: list[dict], moved: int) -> None:
    plates = json.load(open(PLATES_JSON, encoding="utf-8"))
    assigns = {a["title"]: a for a in plates["assignments"]}
    lines = ["# 车牌替换清单（%s）" % _dt.date.today().strftime("%Y-%m-%d"), "",
             "真源：`data/projects/商用大数据/data/plates.json`；"
             "口径详见同目录《车牌数据约定.md》。", ""]
    for res in results:
        lines += ["## %s" % os.path.relpath(res["file"], ROOT), "",
                  "- 命中用例：%d，替换单元格 %d，断言缓存迁移 %d 行"
                  % (len(res["matched"]), res["cells"], moved)]
        for t in res["matched"]:
            for o, n in assigns.get(t, {}).get("pairs", []):
                lines.append("  - %s ｜ `%s` → `%s`" % (t, o, n))
        if res["unmatched"]:
            lines += ["", "**未命中（标题与该文件不符，需人工核对）**："]
            lines += ["  - " + t for t in res["unmatched"]]
        lines.append("")
    lines += ["## 保留无效车牌（不许替换）", ""]
    for k in plates.get("keep", []):
        lines.append("- %s ｜ 车牌 `%s` ｜ %s" % (k["title"], k["plate"], k["reason"]))
    with open(DOC, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def main() -> int:
    plates = json.load(open(PLATES_JSON, encoding="utf-8"))
    assigns = plates["assignments"]
    keep_titles = [k["title"] for k in plates.get("keep", [])]
    files = sys.argv[1:] or DEFAULT_FILES
    results, line_map = [], {}
    for f in files:
        if not os.path.isfile(f):
            print("[skip] 文件不存在:", f)
            continue
        res = patch_file(f, assigns, keep_titles)
        if not res["lines"] and os.path.isfile(f + ".bak-stage3"):
            # 幂等重跑：正文已替换过，从最早的 .bak 重建行映射补做缓存迁移
            import shutil
            import tempfile
            tmp = os.path.join(tempfile.mkdtemp(prefix="plate_bak_"),
                               "_bak.xlsx")
            shutil.copy2(f + ".bak-stage3", tmp)
            try:
                res["lines"] = patch_file(tmp, assigns, keep_titles,
                                          save=False)["lines"]
            finally:
                os.remove(tmp)
        results.append(res)
        for o, n in res["lines"]:
            line_map[_key(o)] = _key(n)
        print("[patch] %s ｜ 命中 %d 用例 / %d 单元格"
              % (os.path.relpath(f, ROOT), len(res["matched"]), res["cells"]))
        for t in res["unmatched"]:
            print("  !! 未命中:", t)
    moved = len(migrate_cache(line_map, [p for a in assigns for p in a["pairs"]]))
    print("[cache] 断言缓存迁移 %d 行" % moved)
    write_doc(results, moved)
    print("[doc] 替换清单 →", os.path.relpath(DOC, ROOT))
    return 0 if all(not r["unmatched"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
