"""clean_junk 只删再生垃圾：可再生的删掉，文档只归档不删。"""

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import clean_junk


def _mk(root: Path, *rels: str) -> None:
    for rel in rels:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x", encoding="utf-8")


def test_removes_junk_keeps_real_assets(tmp_path):
    _mk(tmp_path,
        "core/__pycache__/a.pyc",
        ".pytest_cache/v",
        "logs/full.log",
        "data/exports/tmp.csv",
        "data/projects/P/runs/r1/locator_fail_1.json",
        "data/kb/states/P/page.probe.png",
        "screenshots/old.png",
        # 不该动的
        "data/projects/P/cases/ui/case.xlsx",
        "data/kb/prd_baseline_chapters/P.json",
        "core/rag.py")
    res = clean_junk.clean(root=tmp_path, apply=True)
    assert not (tmp_path / "core/__pycache__").exists()
    assert not (tmp_path / "logs/full.log").exists()
    assert not (tmp_path / "data/projects/P/runs/r1/locator_fail_1.json").exists()
    assert not (tmp_path / "data/kb/states/P/page.probe.png").exists()
    assert (tmp_path / "data/projects/P/cases/ui/case.xlsx").exists()
    assert (tmp_path / "data/kb/prd_baseline_chapters/P.json").exists()
    assert (tmp_path / "core/rag.py").exists()
    assert res["freed"] > 0


def test_dry_run_deletes_nothing(tmp_path):
    _mk(tmp_path, "logs/a.log")
    res = clean_junk.clean(root=tmp_path, apply=False)
    assert res["removed"] == ["logs/a.log"]
    assert (tmp_path / "logs/a.log").exists()


def test_stale_docs_are_archived_not_deleted(tmp_path):
    old = time.time() - 200 * 86400
    _mk(tmp_path, "docs/老方案.md", "docs/被引用.md", "docs/PROJECT_PROMPT.md", "README.md")
    for name in ("老方案.md", "被引用.md", "PROJECT_PROMPT.md"):
        os.utime(tmp_path / "docs" / name, (old, old))
    (tmp_path / "README.md").write_text("见 docs/被引用.md", encoding="utf-8")
    res = clean_junk.clean(root=tmp_path, apply=True, now=time.time())
    assert res["archived"] == ["老方案.md"]
    assert not (tmp_path / "docs/老方案.md").exists()
    assert list((tmp_path / "docs/archive").glob("auto-*/老方案.md"))
    assert (tmp_path / "docs/被引用.md").exists()
    assert (tmp_path / "docs/PROJECT_PROMPT.md").exists()
