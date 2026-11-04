"""声明式造数（data-factory）：配置式生成项目数据文件，按项目隔离。

设计口径（阶段3）：
- 配置唯一真源：`data/projects/<项目>/data/data_factory.json`；
  产出文件也落在同目录（与上传用例的 data/ 扫描口径一致）。
- 值来源四类：`fixed`（定值/列表轮转）、`pool`（引用具名数据池 + 过滤）、
  `blank`（空串）、`choices`（随机抽取）。
- 行数：显式 `rows` 优先；缺省取各列值序列的最大长度。
- seed 前对已存在的同名文件自动落 `.bak-<时间戳>`，绝不静默覆盖；
  clean 只删 manifest 里登记过的生成物，手工文件一律不碰。

数据池条目形如 {"plate": "粤BEJ894", "color": "蓝色", "status": "confirmed"}，
列通过 {"pool": "plates", "key": "plate", "where": {"status": "confirmed"}}
按池序号对齐取值——同一过滤条件下各列取第 i 条池记录，天然成行。
"""

from __future__ import annotations

import json
import os
import re

__all__ = ["config_path", "load_config", "validate", "column_values",
           "build_rows", "SpecError"]

# core/ui 与 core/data_factory 同级：上两级 = test-platform 根
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class SpecError(ValueError):
    """配置不合法：seed 直接拒绝，绝不生成半截数据文件。"""


def project_root(project: str) -> str:
    safe = re.sub(r"[\\/:*?\"<>|]", "-", str(project or "").strip()) or "未命名"
    return os.path.join(_ROOT, "data", "projects", safe, "data")


def config_path(project: str) -> str:
    """配置路径：config/ 优先，遗留 data/ 位置兜底（core/project_config.py）。"""
    try:
        from core import project_config as _pc
        got = _pc.path(project, "data_factory.json", scope="project")
        if got:
            return got
    except Exception:                          # noqa: BLE001
        pass
    return os.path.join(project_root(project), "data_factory.json")


def load_config(project: str) -> dict:
    """读配置；文件缺失返回 {"pools": {}, "files": []}（空配置不算错）。"""
    p = config_path(project)
    if not os.path.isfile(p):
        return {"pools": {}, "files": []}
    with open(p, encoding="utf-8") as fh:
        cfg = json.load(fh)
    errs = validate(cfg)
    if errs:
        raise SpecError("data_factory.json 配置错误：" + "；".join(errs))
    cfg.setdefault("pools", {})
    cfg.setdefault("files", [])
    return cfg


def validate(cfg: dict) -> list[str]:
    """静态校验，返回错误列表（空 = 合法）。"""
    errs: list[str] = []
    if not isinstance(cfg, dict):
        return ["配置根必须是对象"]
    pools = cfg.get("pools") or {}
    if not isinstance(pools, dict):
        return ["pools 必须是对象"]
    for name, rows in pools.items():
        if not isinstance(rows, list) or not rows:
            errs.append(f"数据池 {name} 必须是非空数组")
    files = cfg.get("files") or []
    if not isinstance(files, list):
        return ["files 必须是数组"]
    names = set()
    for i, f in enumerate(files):
        tag = f"files[{i}]"
        if not isinstance(f, dict):
            errs.append(f"{tag} 必须是对象")
            continue
        name = str(f.get("name") or "").strip()
        if not name.lower().endswith(".xlsx"):
            errs.append(f"{tag}.name 缺失或不是 .xlsx：{name!r}")
        elif name in names:
            errs.append(f"{tag}.name 重复：{name}")
        else:
            names.add(name)
        cols = f.get("columns")
        if not isinstance(cols, dict) or not cols:
            errs.append(f"{tag}.columns 必须是非空对象")
            continue
        for col, spec in cols.items():
            if not isinstance(spec, dict) or not ({"fixed", "pool", "blank",
                                                   "choices"} & set(spec)):
                errs.append(f"{tag} 列「{col}」缺值来源（fixed/pool/blank/choices）")
                continue
            if "pool" in spec:
                pref = str(spec.get("pool"))
                key = str(spec.get("key") or "")
                if pref not in pools:
                    errs.append(f"{tag} 列「{col}」引用了不存在的数据池 {pref}")
                elif key and any(key not in r for r in pools[pref]
                                 if isinstance(r, dict)):
                    errs.append(f"{tag} 列「{col}」：池 {pref} 存在缺 {key} 键的记录")
    return errs


def _pool_rows(pools: dict, spec: dict) -> list[dict]:
    rows = pools.get(str(spec.get("pool"))) or []
    where = spec.get("where") or {}
    out = []
    for r in rows:
        if isinstance(r, dict) and all(r.get(k) == v for k, v in where.items()):
            out.append(r)
    return out


def column_values(spec: dict, pools: dict, n: int) -> list:
    """把单个列的值规格展开成 n 个值（不足按规则补齐）。"""
    if "blank" in spec:
        return [""] * n
    if "fixed" in spec:
        v = spec["fixed"]
        seq = v if isinstance(v, list) else [v]
        if not seq:
            return [""] * n
        return [seq[i % len(seq)] if spec.get("cycle", True) else
                (seq[i] if i < len(seq) else seq[-1]) for i in range(n)]
    if "choices" in spec:
        import random
        ch = spec["choices"] or [""]
        return [random.choice(ch) for _ in range(n)]
    if "pool" in spec:
        rows = _pool_rows(pools, spec)
        if not rows:
            raise SpecError(f"列值来源池过滤后为空：{spec.get('pool')}{spec.get('where') or ''}")
        key = str(spec.get("key") or "")
        vals = [(r.get(key) if key else r) for r in rows]
        # 行数 > 池大小时按池循环（2026-10-29：「超过100条」模板曾用 云F03786D1/2/3…
        # 这种假车牌凑数，100 行全是「非法车牌号」，校验未通过 100 条、【开始查询】
        # 点不动，批量查询用例必挂）。列之间循环周期相同（同一过滤顺序），
        # 车牌与颜色仍逐行对齐。
        if len(vals) < n and spec.get("cycle", True):
            vals = [vals[i % len(vals)] for i in range(n)]
        return vals[:n] or [""] * n
    raise SpecError(f"不支持的列值规格：{sorted(spec)}")


def build_rows(entry: dict, pools: dict) -> tuple[list[str], list[list]]:
    """单文件展开 → (表头, 数据行)。行数显式 rows 优先，否则取最长值序列。"""
    cols = entry.get("columns") or {}
    headers = [str(c) for c in cols]
    if entry.get("rows") is not None:
        n = int(entry["rows"])
    else:
        n = 0
        for spec in cols.values():
            if "pool" in spec:
                n = max(n, len(_pool_rows(pools, spec)))
            elif "fixed" in spec and isinstance(spec["fixed"], list):
                n = max(n, len(spec["fixed"]))
    if n <= 0:
        return headers, []
    series = [column_values(spec, pools, n) for spec in cols.values()]
    return headers, [list(col) for col in zip(*series)]
