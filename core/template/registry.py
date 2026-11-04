"""Store and retrieve parsed template specs.

Uploaded templates are kept both as the original xlsx (needed to reproduce its
exact formatting on export) and as a parsed JSON spec.
"""

from __future__ import annotations

import json
import os
import shutil
import time

from core.template.inspector import inspect_workbook, to_dict

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TPL_DIR = os.path.join(ROOT, "data", "templates")
FILES_DIR = os.path.join(TPL_DIR, "files")
INDEX = os.path.join(TPL_DIR, "index.json")


def _ensure():
    os.makedirs(FILES_DIR, exist_ok=True)
    if not os.path.exists(INDEX):
        json.dump([], open(INDEX, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


def list_templates() -> list[dict]:
    _ensure()
    return json.load(open(INDEX, encoding="utf-8"))


def _save_index(items):
    json.dump(items, open(INDEX, "w", encoding="utf-8"), ensure_ascii=False, indent=2)


def register(path: str, name: str) -> dict:
    """Parse an xlsx, store it, and add it to the registry."""
    _ensure()
    tid = "tpl-" + str(int(time.time() * 1000))
    dest = os.path.join(FILES_DIR, tid + ".xlsx")
    shutil.copy(path, dest)

    spec = inspect_workbook(dest, tid, name)
    json.dump(
        to_dict(spec),
        open(os.path.join(TPL_DIR, tid + ".json"), "w", encoding="utf-8"),
        ensure_ascii=False,
        indent=2,
    )

    items = list_templates()
    entry = {
        "id": tid,
        "name": name,
        "source": path,
        "spec_id": spec.spec_id,
        "sheet_count": len(spec.sheets),
        "case_count": sum(s.case_count for s in spec.sheets),
        "file": dest,
    }
    items.append(entry)
    _save_index(items)
    return entry


def load_spec(tid: str) -> dict:
    return json.load(open(os.path.join(TPL_DIR, tid + ".json"), encoding="utf-8"))


def original_file(tid: str) -> str:
    return os.path.join(FILES_DIR, tid + ".xlsx")
