#!/usr/bin/env python3
"""切分真实 PRD（车辆查询章节）为生成单元，产出 data/eval/real_vehicle/units.json。

8 个功能点单元 = 3.1.1 的 8 个叶子章节；1022 发版 BDD 变更按影响面并入
U1~U4（拆 table / 默认近24H+阈值5 / 一键查询 / 批量结果列表页三件套）。

1022 文档正文嵌在文本框（textbox）里，由 docx_parser.paragraph_text 统一解析
（已含 mc:AlternateContent 双副本去重）。
"""

from __future__ import annotations

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.parser import docx_parser  # noqa: E402

SPEC = r"D:/chengjia/日常测试工作记录/1019-【1022发版】车船可视化/需求文档/物流车船轨迹可视化查询-需求规格说明书.docx"
CHANGE = r"D:/chengjia/日常测试工作记录/1019-【1022发版】车船可视化/需求文档/1022发版优化调整部分.docx"
OUT_DIR = os.path.join("data", "eval", "real_vehicle")


def load_change_text() -> str:
    return "\n".join(docx_parser.body_texts(docx_parser.open_docx(CHANGE)))


# 1022 变更切片：按行关键字定位边界，避免行号写死。
def _slice(text: str, start_kw: str, end_kws: tuple[str, ...]) -> str:
    lines = text.splitlines()
    si = next((i for i, ln in enumerate(lines) if start_kw in ln), None)
    if si is None:
        return ""
    ei = len(lines)
    for i in range(si + 1, len(lines)):
        if any(k in lines[i] for k in end_kws):
            ei = i
            break
    return "\n".join(lines[si:ei])


def main() -> None:
    chapters = docx_parser.load_chapters(SPEC, min_depth=3)
    change = load_change_text()

    # BDD 变更切片：按「现交互优化」各条目的关键字定位边界。
    bdd_u1 = _slice(change, "（1）[车辆查询]菜单页面", ("（4）",))      # 双table拆分
    bdd_u2 = _slice(change, "（4）", ("（5）",))                        # 默认近24H+阈值5+一键查询
    bdd_list_rt = _slice(change, "a.多车实时位置批量查询", ("b.多车历史轨迹",))
    bdd_list_hist = _slice(change, "b.多车历史轨迹批量查询", ("图5",))

    units = [
        {"id": "U1", "title": "车辆实时位置查询", "no": "3.1.1.1.1",
         "change": bdd_u1},
        {"id": "U2", "title": "车辆历史轨迹查询", "no": "3.1.1.1.2",
         "change": bdd_u2},
        {"id": "U3", "title": "多车实时位置批量查询", "no": "3.1.1.2.1",
         "change": bdd_list_rt},
        {"id": "U4", "title": "多车历史轨迹批量查询", "no": "3.1.1.2.2",
         "change": bdd_list_hist},
        {"id": "U5", "title": "单一车辆轨迹可视化", "no": "3.1.1.3.1", "change": ""},
        {"id": "U6", "title": "批量车辆轨迹可视化", "no": "3.1.1.3.2", "change": ""},
        {"id": "U7", "title": "单一车辆信息导出", "no": "3.1.1.4.1", "change": ""},
        {"id": "U8", "title": "批量车辆信息导出", "no": "3.1.1.4.2", "change": ""},
    ]
    for u in units:
        ch = chapters.get(u["no"])
        if not ch:
            raise SystemExit(f"章节缺失：{u['no']}")
        u["text"] = ch["text"]

    os.makedirs(OUT_DIR, exist_ok=True)
    with open(os.path.join(OUT_DIR, "change_1022.txt"), "w", encoding="utf-8") as f:
        f.write(change)
    with open(os.path.join(OUT_DIR, "units.json"), "w", encoding="utf-8") as f:
        json.dump(units, f, ensure_ascii=False, indent=1)
    for u in units:
        print(f"{u['id']} {u['title']:12} 正文 {len(u['text']):>5} 字，"
              f"变更 {len(u['change'])} 字")


if __name__ == "__main__":
    main()
