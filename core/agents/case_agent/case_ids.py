# -*- coding: utf-8 -*-
"""用例编号分配的唯一实现：扫全簿取最大号，往后连编。

2026-12-03：同一段「取最大号 +1」曾散在 boundary_fill / case_gap_fill /
repair_delivered / delivery_fixes 四处，其中两处只扫目标 sheet，追加到前一个
sheet 时正好撞进下一个 sheet 已占的号段（商数 25 组、冷链 137 组重号）。

编号只认**全簿**最大号；前缀各自独立（UI 与 CH、T 互不影响）。
写盘侧的对应实现是 spec_io.write_workbook（一次调用内 seq 单调递增），
本模块负责「往已有工作簿追加」这一侧，两处口径必须一致。
"""
from __future__ import annotations

import re

_ID = re.compile(r"^\s*([A-Za-z]+)-(\d+)\s*$")


def next_case_ids(wb=None, prefix: str = "UI", n: int = 1, also=()) -> list[str]:
    """返回从全簿最大值 +1 起的 n 个连号。

    纯函数：只读 wb，不改任何单元格。按**值**匹配「前缀-数字」，所以表头
    在第几行、编号在第几列都无所谓；空簿 / 没有该前缀时从 001 起。
    wb 传 None 时只用 also 里的编号（纯内存场景，如还没写盘就先算号）。
    """
    if n < 1:
        return []
    want = str(prefix).rstrip("-").lower()
    top = 0
    for v in also or ():
        m = _ID.match(str(v or ""))
        if m and m.group(1).lower() == want:
            top = max(top, int(m.group(2)))
    if wb is not None:
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                for v in row:
                    if not isinstance(v, str):
                        continue
                    m = _ID.match(v)
                    if m and m.group(1).lower() == want:
                        top = max(top, int(m.group(2)))
    base = str(prefix).rstrip("-")
    return [f"{base}-{k:03d}" for k in range(top + 1, top + 1 + n)]
