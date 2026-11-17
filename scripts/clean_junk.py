"""定期清掉「跑一次就能重新生成」的垃圾，不用人工逐个文件夹看。

用法：
    .venv/bin/python scripts/clean_junk.py              # 只列要删什么（dry-run）
    .venv/bin/python scripts/clean_junk.py --apply      # 真删
    .venv/bin/python scripts/clean_junk.py --apply --if-stale 7   # 7 天内跑过就跳过

`start.py` 启动平台时自动跑一次 `--apply --if-stale 7`（失败静默，不影响启动）。

边界（重要）：
- 只删**可再生**的东西：缓存、旧日志、调试产物、跑批证据图。不碰 data/projects 的
  用例/报告、不碰 data/kb 的 json（检索语料）。
- 文档不自动删。`docs/*.md` 里超过 `DOC_STALE_DAYS` 天没改、且没被
  README/KB_GUIDE/SESSION_STATE/docs/collab/README 引用的，**移动**到
  `docs/archive/auto-<日期>/`——判错了还能捞回来。
"""

from __future__ import annotations

import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# (相对路径 glob, 说明)：一整类都算垃圾
_DIR_RULES = [
    ("**/__pycache__", "python 字节码缓存"),
    (".pytest_cache", "pytest 缓存"),
    ("data/exports/**", "导出临时产物"),
]
# (相对路径 glob, 说明)：按扩展名/前缀过滤的文件
_FILE_RULES = [
    ("logs/*.log", "跑批日志"),
    ("screenshots/*", "根目录旧留痕图"),
    ("data/**/locator_fail_*.json", "定位失败调试产物（归因已在 failure_analysis.json）"),
    ("data/kb/states/**/*.png", "页面探针证据图"),
    ("data/kb/states/**/*.html", "页面探针 DOM 快照"),
    ("**/.DS_Store", "macOS 元数据"),
]
SKIP_PARTS = {".venv", ".git", "node_modules"}
DOC_STALE_DAYS = 90
DOC_REF_FILES = ["README.md", "KB_GUIDE.md", "SESSION_STATE.md",
                 "docs/collab/README.md"]
DOC_KEEP = {"PROJECT_PROMPT.md", "开源合规说明.md", "生成与质量深潜.md",
            "待优化清单.md", "Agent体系建设知识库.md"}
STAMP = ROOT / "data" / ".clean_junk_stamp"


def _hits(root: Path, pattern: str) -> list[Path]:
    out = []
    for p in root.glob(pattern):
        if SKIP_PARTS & set(p.parts):
            continue
        if p.is_dir() or p.is_file():
            out.append(p)
    return out


def _size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def _referenced(root: Path) -> str:
    txt = []
    for rel in DOC_REF_FILES:
        f = root / rel
        if f.is_file():
            txt.append(f.read_text(encoding="utf-8", errors="ignore"))
    return "\n".join(txt)


def _stale_docs(root: Path, now: float) -> list[Path]:
    """docs/ 根下过时且没人引用的 md（只归档、不删）。"""
    refs = _referenced(root)
    cutoff = now - DOC_STALE_DAYS * 86400
    out = []
    for f in (root / "docs").glob("*.md"):
        if f.name in DOC_KEEP or f.name in refs:
            continue
        if f.stat().st_mtime < cutoff:
            out.append(f)
    return out


def clean(root: Path = ROOT, apply: bool = False, now: float | None = None) -> dict:
    """返回 {"removed": [...], "archived": [...], "freed": 字节}。apply=False 只统计。"""
    now = now or time.time()
    targets: list[Path] = []
    for pattern, _ in _DIR_RULES + _FILE_RULES:
        for p in _hits(root, pattern):
            if p not in targets:
                targets.append(p)
    freed = sum(_size(p) for p in targets)
    archived = _stale_docs(root, now) if apply else []
    if apply:
        for p in targets:
            try:
                shutil.rmtree(p) if p.is_dir() else p.unlink()
            except OSError:
                pass
        if archived:
            dest = root / "docs" / "archive" / ("auto-%s" % time.strftime("%Y%m%d"))
            dest.mkdir(parents=True, exist_ok=True)
            for f in archived:
                try:
                    shutil.move(str(f), str(dest / f.name))
                except OSError:
                    pass
    return {"removed": [str(p.relative_to(root)) for p in targets],
            "archived": [f.name for f in archived], "freed": freed}


def _human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return "%.1f %s" % (n, unit)
        n /= 1024.0
    return ""


def main(argv: list[str]) -> int:
    apply = "--apply" in argv
    if "--if-stale" in argv:
        days = float(argv[argv.index("--if-stale") + 1])
        if STAMP.is_file() and time.time() - STAMP.stat().st_mtime < days * 86400:
            print("[clean_junk] %d 天内跑过，跳过" % days)
            return 0
    res = clean(apply=apply)
    if not apply:
        for rel in res["removed"][:40]:
            print("  将删 %s" % rel)
        print("[clean_junk] dry-run：%d 项，%s（加 --apply 真删）"
              % (len(res["removed"]), _human(res["freed"])))
        return 0
    print("[clean_junk] 删除 %d 项，回收 %s"
          % (len(res["removed"]), _human(res["freed"])))
    for name in res["archived"]:
        print("  归档 docs/archive/auto-*/%s" % name)
    try:
        STAMP.parent.mkdir(parents=True, exist_ok=True)
        STAMP.write_text(time.strftime("%Y-%m-%d %H:%M:%S"), encoding="utf-8")
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
