# -*- coding: utf-8 -*-
"""交付稿判定：目录约定优先，文件名关键词兜底（只防历史命名回潮）。

为什么不按"同一前缀最新 mtime"：mtime 在 git clone / checkout 后全部重置成同一时刻，
换台机器扫出来的交付集就不一样，测试会在别人机器上假红；语义选最新还得先做前缀
归一，而备份名（`…-重拍派生页前-20261203-2229.xlsx`）恰恰比正稿新，选出来还是错的。
"""
from pathlib import Path

# 目录约定：归档/备份目录下的都不算交付稿
_BACKUP_DIRS = {"_backup", "archive"}
# 文件名兜底：历史命名成对出现的备份后缀（"…前""回写"）与常见备份词
_BACKUP_WORDS = ("备份", "前", "回写", "副本", "bak", "copy", "dry", "tmp", "旧")


def is_delivery_file(path) -> bool:
    """这份 xlsx 是不是要参与校验的交付稿。"""
    p = Path(path)
    if p.suffix.lower() != ".xlsx":
        return False
    if _BACKUP_DIRS & {part.lower() for part in p.parts}:
        return False
    name = p.name.lower()
    return not any(w in name for w in _BACKUP_WORDS)


def delivery_files(root: str = "data/projects") -> list:
    """`<项目>/cases/**` 下的全部交付稿（按路径排序，结果稳定）。"""
    base = Path(__file__).resolve().parents[1] / root
    return sorted(f for f in base.glob("*/cases/**/*.xlsx") if is_delivery_file(f))
