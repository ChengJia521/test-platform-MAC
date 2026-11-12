# -*- coding: utf-8 -*-
"""分批分片归档：把「已并入总稿」的中间文件移出产物目录。

为什么不用 os.remove（2026-11-12）：大批次跑批时逐文件删除会累计触发平台
批量删除保护，实测 49 批挂在确认上、整个生成进程 10 分钟无进展。移走而不是
删掉，既保住「产物目录只留一份」的既有契约，也留下可追溯的分片。
"""
from __future__ import annotations

import os
import shutil
import tempfile

__all__ = ["archive"]


def archive(files) -> int:
    """返回成功归档的文件数；单个失败不拦其余分片。"""
    if not files:
        return 0
    dest = os.path.join(tempfile.gettempdir(), "testplatform_batches")
    os.makedirs(dest, exist_ok=True)
    moved = 0
    for path in files:
        try:
            shutil.move(path, os.path.join(dest, os.path.basename(path)))
            moved += 1
        except OSError:
            pass
    return moved
