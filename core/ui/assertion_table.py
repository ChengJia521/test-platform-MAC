# -*- coding: utf-8 -*-
"""结果集断言：把「展示了 X 列表 / 明细」翻成「表格行数 > 0」。

从 `assertion_struct` 拆出来（那个文件 314 行顶到 300 行红线）。拆出来的理由不是
行数，而是**它依赖另一套证据**：结构类断言看的是句式，这一条看的是「本项目到底
有没有真表格」。证据缺失时必须留 TODO，否则伪表格项目上 `table tbody tr` 恒为 0，
断出来的「通过」是假的。
"""

from __future__ import annotations

import re

__all__ = ["result_set", "table_evidence"]

# 结果集呈现类（「展示 X 列表」）：真值不在文案里，在「有没有行」这个结构上。
_RESULT_SET = re.compile(r"(?:展示|显示|呈现|列出|出现|看到)\s*[^，。；]{0,12}"
                         r"(?:列表|结果集|明细|清单|表格|结果)")
# 说了这些词的是**空态**用例，不能拿「行数 > 0」去断（那是假失败）。
_EMPTY_HINT = re.compile(r"空态|无数据|暂无|无记录|无结果|为空|没有|未查到|查无")


def table_evidence() -> bool:
    """侦察映射表里有没有真表格（role/tag = table）。没有就不许断行数。

    扫**项目全部**映射表而不是某一页：多页项目按页名取表，断言这里没有页名上下文；
    只要有一页是真 table，就说明这系统的结果集是表格形态（伪表格项目照样不接）。
    """
    try:
        import json
        import os

        from core.ui import page_evidence as _pe
        from core.ui import selector_map as _sm
        proj = _pe._project()
    except Exception:                              # noqa: BLE001
        return False
    if not proj:
        return False
    base = os.path.join(_sm.MAP_ROOT, _sm.safe_project(proj))
    try:
        files = [f for f in os.listdir(base) if f.endswith(".json")]
    except OSError:
        return False
    for fn in files:
        try:
            with open(os.path.join(base, fn), encoding="utf-8") as fh:
                table = json.load(fh)
        except Exception:                          # noqa: BLE001
            continue
        for ent in (table or {}).values():
            if not isinstance(ent, dict):
                continue
            if str(ent.get("role") or "") == "table" \
                    or str(ent.get("tag") or "") == "table":
                return True
    # 侦察只登记「控件」，表格不一定入册（真机实测：表里有 7 种 role，没有 table）。
    # 快照 HTML 里有没有真 `<table>` 才是硬证据——组件库的 el-table 也渲成真 table，
    # div 拼的伪表格不会，正好用来挡假断言。
    try:
        return "<table" in (_pe.corpus(proj) or "").lower()
    except Exception:                              # noqa: BLE001
        return False


def result_set(src: str, module: str = "", step: str = ""):
    """「展示 X 列表 / 查询结果明细」→ 断结果集非空（前提：映射表里有真表格）。

    只接**非空态**的句子：说了「空态/无数据/暂无」的是另一回事（那要断空态文案），
    拿行数 > 0 去断空态用例会当场变成假失败。没有表格证据也不接——用 div 拼的
    伪表格用 `table tbody tr` 数一定是 0，那种「断言」比 TODO 更坏。
    """
    if _EMPTY_HINT.search(src) or not _RESULT_SET.search(src):
        return None
    if not table_evidence():
        return None
    return ('expect(page.locator("table tbody tr")).not_to_have_count(0)', "weak",
            "结果集呈现 → 断表格行数 > 0（映射表有 table 证据；不断具体条数）")
