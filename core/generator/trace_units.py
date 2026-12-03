# -*- coding: utf-8 -*-
"""需求追溯表：**按功能单元**建行（2026-11-16 重做）。

旧做法（`structure_map`）按需求原文的章节树建行，实际产不出可用的表：
生成侧拼给模型的标题是「【4.1.1 （1）功能描述】」这种**模板结构节**，章节树
解析出来 43 个单元全是同名的「（1）功能描述 /（2）前置条件…」，去重后只剩
10 行、且一行都落不到模块上（实测 225,584 字全量需求 → 10 行全「—」）。

改成按**生成计划单元**（`gen_plan.build` 的功能层）建行。单元自带 key/名字/菜单，
用例落盘时又记了真实编号（meta["module_ids"]），缺的只是「这个单元的用例被模型
起成了哪个模块名」——模型会把一个功能拆成几个模块 sheet（冷链平台实测 43 单元
→ 46 模块，26 个同名、6 个单元被拆成 2 个模块）。

所以做**模块→单元的反向归属**，不是单元→模块的正向匹配：
1. 与单元名归一后完全相同的模块，直接归该单元（不靠相似度）；
2. 其余模块按正文 2-gram 余弦找最像的单元，低于 _FLOOR 判未对齐；
3. 一个单元可以认领多个模块（拆分的正常情况），一个模块只会归一个单元；
4. 归属有歧义时**照样归给最高分**，但在「对齐说明」里写明与第二名差多少——
   丢掉模块等于从追溯视角里静默消失，比带标注更糟。

实测（冷链物流综合平台 1028 条）：46 个模块全部落到 43 个单元上，其中 6 个
单元各认领 2 个模块，无需人工兜底。
"""

from __future__ import annotations

import re

from core.generator.fact_refs import _TEXT_COLS  # 用例正文字段口径，别处已经定过

__all__ = ["build_rows", "rows_for", "COLS", "unit_text"]

COLS = ("功能单元", "需求名称", "对应模块", "用例编号范围", "条数", "对齐说明")

_FLOOR = 0.05      # 模块对单元的最高相似度低于此值 → 判未对齐（实测有效最低 0.114）
_GAP = 0.02        # 与第二名差距低于此值 → 标注「有歧义」，但照样归属
_NAME_OK = "同名"


def _norm(s: str) -> str:
    return re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", str(s or ""))


def _grams(text: str) -> set[str]:
    """中文 2-gram + 英文/数字词。与 traceability._grams 同口径，不另造一套相似度。"""
    s = re.sub(r"\s+", "", str(text or ""))
    out = {s[i:i + 2] for i in range(len(s) - 1)} if len(s) > 1 else ({s} if s else set())
    out.update(re.findall(r"[A-Za-z0-9_]+", str(text or "").lower()))
    return {g for g in out if g}


def _cos(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / ((len(a) * len(b)) ** 0.5)


def unit_text(unit: dict, chapters: dict) -> str:
    """单元正文：直接拼章节 text，**不拼标题**。

    标题是「（1）功能描述」这类模板节名，拼进去只会把 43 个单元的相似度一起
    抬向模板结构、压低区分度。
    """
    return "\n".join(str((chapters.get(k) or {}).get("text") or "")
                     for k in (unit.get("keys") or []))


def _fmt_ids(ids: list[str]) -> str:
    if not ids:
        return "—"
    if len(ids) <= 4:
        return "、".join(ids)
    return f"{ids[0]} ~ {ids[-1]}（{len(ids)} 条）"


def cited_chapters(cases: list[dict]) -> set[str]:
    """本批用例「需求依据/备注」里点到的章节号（3.1.1.1.1 这类）。

    用于区分两种 0 条：本批根本没生成该单元 vs 生成了但模块名没对齐。
    """
    seen: set[str] = set()
    for c in cases or []:
        for text in (c.get("备注"), c.get("需求依据"), c.get("诉求依据")):
            for num in re.findall(r"\d+(?:\.\d+){1,}", str(text or "")):
                seen.add(num)
    return seen


def build_rows(units: list[dict], module_ids: dict[str, list[str]],
               unit_texts: dict[str, str], case_texts: dict[str, str],
               cited: set[str] | None = None,
               unit_titles: dict[str, list[str]] | None = None) -> list[list]:
    """功能单元 + 落盘编号 → 追溯行（一个单元一行）。

    units: [{key, name}]（gen_plan.build 的 units）
    module_ids: {模块名: [用例编号]}（spec_io 落盘时记的真实编号，顺序即 sheet 顺序）
    unit_texts: {单元 key: 正文}
    case_texts: {模块名: 该模块全部用例正文拼串（标题+步骤+预期）}
    unit_titles: {单元 key: [该单元覆盖章节的标题/菜单名]}——模块名与章节标题同名时
        直接归属，不靠相似度。章节标题是需求自己写的功能名，比词袋余弦稳：
        2026-12-03 实测商数 21 个模块里 14 个只靠相似度永远归不进 4 个粗单元。
    """
    units = list(units or [])
    mods = list(module_ids or {})
    by_key = {str(u.get("key") or ""): u for u in units}
    by_name = {_norm(u.get("name") or ""): str(u.get("key") or "") for u in units}
    unit_grams = {k: _grams(t) for k, t in (unit_texts or {}).items()}

    owner: dict[str, str] = {}          # 模块 → 单元 key
    why: dict[str, str] = {}
    for m in mods:
        k = by_name.get(_norm(m))
        if k:
            owner[m], why[m] = k, _NAME_OK
    # 章节标题对齐：模块名就是需求里那节的功能名（长名还会带上「-轨迹信息导出」这类
    # 子功能后缀，所以用包含关系），不必等词袋相似度。
    titles = {k: v for k, v in (unit_titles or {}).items() if v}
    if titles:
        for m in mods:
            if m in owner:
                continue
            nm = _norm(m)
            if len(nm) < 3:
                continue
            best_len, best_key, best_raw = 0, "", ""
            for k, ts in titles.items():
                for t in ts:
                    tn = _norm(t)
                    if (len(tn) >= 3 and (tn == nm or tn in nm or nm in tn)
                            and len(tn) > best_len):
                        best_len, best_key, best_raw = len(tn), k, str(t)
            if best_key:
                owner[m] = best_key
                why[m] = f"模块名与章节功能名「{best_raw}」对齐"
    for m in mods:
        if m in owner:
            continue
        g = _grams((case_texts or {}).get(m) or "")
        scored = sorted(((_cos(g, ug), k) for k, ug in unit_grams.items()), reverse=True)
        if not scored or scored[0][0] < _FLOOR:
            why[m] = "正文与任何功能单元都不相似，无法判断归属"
            continue
        best, k = scored[0]
        note = f"按正文相似度对齐（{best:.3f}）"
        if len(scored) > 1 and best - scored[1][0] < _GAP:
            other = by_key.get(scored[1][1], {})
            note += (f"，与「{other.get('name') or scored[1][1]}」得分接近"
                     f"（{scored[1][0]:.3f}），归属需人工确认")
        owner[m], why[m] = k, note

    rows: list[list] = []
    for u in units:
        key = str(u.get("key") or "")
        mine = [m for m in mods if owner.get(m) == key]
        ids = [i for m in mine for i in (module_ids.get(m) or [])]
        notes = [f"「{m}」{why[m]}" for m in mine if why.get(m) != _NAME_OK]
        if not mine:
            hit = sorted(k for k in (cited or set())
                         if k == key or k.startswith(key + "."))
            notes = ([f"本批用例引用了本单元章节 {hit[0]}，但模块名未对齐，需人工确认"]
                     if hit else ["本批用例未引用本单元（本批未生成该单元）"])
        rows.append([key, str(u.get("name") or "") or key,
                     "、".join(mine) or "—", _fmt_ids(ids), len(ids),
                     "；".join(notes) or "按模块名同名对齐"])
    for m in mods:                      # 归不进任何单元的模块：列出来，不静默吞掉
        if m in owner:
            continue
        ids = list(module_ids.get(m) or [])
        rows.append(["—", "（无对应功能单元）", m, _fmt_ids(ids), len(ids),
                     why.get(m) or "未对齐"])
    return rows


def rows_for(project: str, cases: list[dict], module_ids: dict[str, list[str]]) -> list[list]:
    """生产入口：项目 + 落盘用例 + 编号 → 追溯行。算不出来返回 []（页面照旧给提示行）。

    只依赖项目知识库（章节 + 生成计划），不需要调用方再传需求原文。
    """
    project = str(project or "").strip()
    if not project or not module_ids:
        return []
    from core.generator import chapter_scope, gen_plan
    plan = gen_plan.build(project)
    if not plan.get("ok"):
        return []
    chapters = chapter_scope.load_chapters(project) or {}
    units = plan.get("units") or []
    unit_texts = {u["key"]: unit_text(u, chapters) for u in units}
    case_texts: dict[str, str] = {}
    for c in cases or []:
        mod = str(c.get("模块") or "")
        if not mod:
            continue
        blob = " ".join(str(c.get(k) or "") for k in _TEXT_COLS)
        case_texts[mod] = (case_texts[mod] + "\n" + blob) if mod in case_texts else blob
    unit_titles = {}
    for u in units:
        ts = [str((chapters.get(k) or {}).get("title") or "") for k in u.get("keys") or []]
        ts += [_m.strip() for _m in str(u.get("menu") or "").split(">")]
        unit_titles[u["key"]] = [t for t in ts if t]
    return build_rows(units, module_ids, unit_texts, case_texts,
                      cited_chapters(cases or []), unit_titles)


def demo() -> None:
    """自检：同名直通 / 反向归属 / 一单元多模块 / 分差不足要标注 / 归不进的列出来。"""
    units = [{"key": "1.1", "name": "模块甲"}, {"key": "1.2", "name": "1.2"},
             {"key": "1.3", "name": "功能丙"}, {"key": "1.4", "name": "功能丁"}]
    mods = {"模块甲": ["UI-001", "UI-002"], "别名甲": ["UI-003"],
            "功能丙列表": ["UI-004"], "含糊甲": ["UI-005"], "孤儿模块": ["UI-007"]}
    texts = {"1.1": "无关正文", "1.2": "别名甲字段必填校验",
             "1.3": "功能丙列表查询分页", "1.4": "含糊甲沾边的说明"}
    cases = {"模块甲": "无关", "别名甲": "别名甲字段必填校验",
             "功能丙列表": "功能丙列表查询分页", "含糊甲": "含糊甲沾边说明",
             "孤儿模块": "完全不同的东西"}
    rows = {r[0]: r for r in build_rows(units, mods, texts, cases)}
    assert rows["1.1"][2] == "模块甲" and rows["1.1"][3] == "UI-001、UI-002", rows["1.1"]
    assert "同名" in rows["1.1"][5], rows["1.1"]
    assert rows["1.2"][2] == "别名甲" and rows["1.2"][4] == 1, rows["1.2"]  # 名字是章节号→靠正文
    assert rows["1.3"][2] == "功能丙列表", rows["1.3"]                      # 拆出的模块归同一单元
    assert rows["1.4"][2] == "含糊甲", rows["1.4"]
    assert rows["—"][2] == "孤儿模块" and rows["—"][4] == 1, rows["—"]       # 归不进的单列
    # 每个模块的编号只被计一次，总数守恒
    assert sum(r[4] for r in rows.values()) == len({i for v in mods.values() for i in v})


if __name__ == "__main__":
    demo()
    print("trace_units 自检通过")
