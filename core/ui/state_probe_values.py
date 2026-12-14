"""探针的真实取值来源：要「查得出来」才能看到结果区文案，假值只会返回空结果。

三条来源（优先级从高到低）：
1. `data/projects/<项目>/config/probe_values.json` —— 显式写「字段→取值」，
   最可控，也让人能指定「哪组值一定查得到数据」；
2. `data/projects/<项目>/data/` 下文件名含「正向」的 xlsx 首个数据行 ——
   这些模板本来就是用例要上传的真实取值，天然查得出来；
3. 都没有 → 返回空 dict，探针不出有效查询试探。**宁可少采一次，也不拿假值
   去撞后端**：假值只会得到「查无数据」，采到的是空态文案，反而误导断言。

字段名对齐做两件事：剥掉括号说明（「阈值分钟（选填, 5~10000）」→「阈值分钟」）、
允许双向包含（表头「编号」↔ 页签内字段「编号@页签」）。对齐不上就不取，
不猜。
"""

from __future__ import annotations

import glob
import json
import os

from core.ui.state_probe_plans import base_name

_ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "data", "projects")


def _proj_dir(project: str) -> str:
    from core import project_config
    d = project_config.project_dir(project)
    if not os.path.isdir(d):
        alt = os.path.join(_ROOT, project)
        if os.path.isdir(alt):
            return alt
    return d


def _conf(project: str) -> dict:
    path = os.path.join(_proj_dir(project), "config", "probe_values.json")
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:                           # noqa: BLE001
        return {}
    values = data.get("values") if isinstance(data, dict) else None
    return {str(k): str(v) for k, v in (values or {}).items() if str(v).strip()} \
        if isinstance(values, dict) else {}


def _first_row(project: str) -> dict:
    """正向模板的首个数据行：{表头: 值}。取不到就返回空 dict。"""
    base = os.path.join(_proj_dir(project), "data")
    files = [f for f in sorted(glob.glob(os.path.join(base, "*.xlsx")))
             if "正向" in os.path.basename(f) and not os.path.basename(f).startswith("~$")]
    if not files:
        return {}
    try:
        import openpyxl
    except Exception:                           # noqa: BLE001
        return {}
    for path in files:
        try:
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
            rows = wb.worksheets[0].iter_rows(values_only=True)
            head = next(rows, None)
            row = next(rows, None)
            wb.close()
        except Exception:                       # noqa: BLE001
            continue
        if not head or not row:
            continue
        out = {str(h): v for h, v in zip(head, row) if str(h or "").strip()
               and v is not None and str(v).strip()}
        if out:
            return out
    return {}


def _match(field: str, table: dict) -> str:
    """字段名 → 表头值。先精确，再双向包含（都按剥括号后的名字比）。"""
    want = base_name(field)
    if not want:
        return ""
    for head, value in table.items():
        if base_name(head) == want:
            return str(value).strip()
    for head, value in table.items():
        hb = base_name(head)
        if len(hb) >= 2 and (hb in want or want in hb):
            return str(value).strip()
    return ""


def values_for(project: str, fields: list[str]) -> dict[str, str]:
    """本次探针可用的真实取值（只返回能对上的字段）。"""
    if not str(project or "").strip():
        return {}
    table = _conf(project) or _first_row(project)
    if not table:
        return {}
    out: dict[str, str] = {}
    for field in fields or []:
        got = _match(field, table)
        if got:
            out[field] = got
    return out
