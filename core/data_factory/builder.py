"""造数执行器：把 spec 展开结果写成 xlsx，并用 manifest 支撑 seed/clean。

红线：
- seed 覆盖已存在文件前必须先落 `.bak-<时间戳>` 备份（防手工模板被冲掉）；
- clean 只删 manifest 登记过的生成物；manifest 没有的文件绝不删；
- 产物统一落 `data/projects/<项目>/data/`，与上传用例的数据扫描口径一致。
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import shutil

from core.data_factory.spec import (SpecError, build_rows, load_config,
                                    project_root)

__all__ = ["manifest_path", "seed", "clean", "status"]

MANIFEST = "data_factory_manifest.json"


def manifest_path(project: str) -> str:
    return os.path.join(project_root(project), MANIFEST)


def _load_manifest(project: str) -> dict:
    p = manifest_path(project)
    if not os.path.isfile(p):
        return {"generated": {}}
    try:
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:                    # noqa: BLE001 坏 manifest 当空表
        return {"generated": {}}
    return data if isinstance(data, dict) and "generated" in data else \
        {"generated": {}}


def _save_manifest(project: str, data: dict) -> None:
    with open(manifest_path(project), "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)


def _sha(path: str) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for blk in iter(lambda: fh.read(65536), b""):
            h.update(blk)
    return h.hexdigest()[:12]


def _write_xlsx(path: str, headers: list[str], rows: list[list]) -> None:
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.worksheets[0]
    ws.append(headers)
    for r in rows:
        ws.append(list(r))
    wb.save(path)


def seed(project: str, only: list[str] | None = None) -> dict:
    """按配置生成全部（或指定）数据文件，返回 {文件名: {"rows": n, "bak": ...}}。

    幂等：重复 seed 会重新生成并再次备份旧文件；不想覆盖就先 clean。
    """
    cfg = load_config(project)
    out_dir = project_root(project)
    os.makedirs(out_dir, exist_ok=True)
    manifest = _load_manifest(project)
    result: dict = {}
    for entry in cfg.get("files") or []:
        name = str(entry.get("name") or "")
        if only and name not in only:
            continue
        headers, rows = build_rows(entry, cfg.get("pools") or {})
        path = os.path.join(out_dir, name)
        bak = ""
        if os.path.isfile(path):
            bak = path + ".bak-" + _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
            shutil.copy2(path, bak)
        _write_xlsx(path, headers, rows)
        manifest["generated"][name] = {
            "seeded_at": _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "rows": len(rows), "sha1": _sha(path),
            "bak": os.path.basename(bak) if bak else "",
        }
        result[name] = {"rows": len(rows), "bak": bak}
    _save_manifest(project, manifest)
    return result


def clean(project: str, keep_bak: bool = True) -> list[str]:
    """删除 manifest 登记过的生成物；返回实际删除的文件名列表。"""
    manifest = _load_manifest(project)
    out_dir = project_root(project)
    removed: list[str] = []
    for name in sorted(list(manifest.get("generated") or {})):
        path = os.path.join(out_dir, name)
        if os.path.isfile(path):
            os.remove(path)
            removed.append(name)
        info = manifest["generated"][name] or {}
        bak = str(info.get("bak") or "")
        if bak and not keep_bak:
            bpath = os.path.join(out_dir, bak)
            if os.path.isfile(bpath):
                os.remove(bpath)
    manifest["generated"] = {}
    _save_manifest(project, manifest)
    return removed


def status(project: str) -> dict:
    """list 视图：配置里的文件 × 现状（存在/行数/是否本工具生成）。"""
    cfg = load_config(project)
    out_dir = project_root(project)
    manifest = _load_manifest(project)
    items = []
    for entry in cfg.get("files") or []:
        name = str(entry.get("name") or "")
        path = os.path.join(out_dir, name)
        gen = (manifest.get("generated") or {}).get(name) or {}
        items.append({
            "name": name, "module": entry.get("module") or "",
            "exists": os.path.isfile(path),
            "rows": gen.get("rows") if gen else None,
            "factory": bool(gen),
            "seeded_at": gen.get("seeded_at") or "",
        })
    return {"project": project, "dir": out_dir, "files": items}


def ensure_seed(project: str, names: list[str]) -> dict:
    """确保指定文件存在且为当前配置的产物（不存在才 seed，幂等版）。"""
    st = status(project)
    missing = [f["name"] for f in st["files"]
               if f["name"] in names and not f["exists"]]
    if missing:
        return seed(project, only=missing)
    return {}
