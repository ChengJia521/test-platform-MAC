"""write_cases 的 JSON 容错读取：围栏、说明文字、尾逗号先修复再报错。"""

from __future__ import annotations

import json
import re

__all__ = ["load_cases"]


def load_cases(text: str):
    """返回 (对象, 错误)；能修就修，修不了把最后一个 JSONDecodeError 带回去。"""
    raw = str(text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    candidates = [raw]
    i, j = raw.find("["), raw.rfind("]")
    if i != -1 and j > i:
        candidates.append(raw[i:j + 1])
    last = None
    for cand in candidates:
        for variant in (cand, re.sub(r",\s*([}\]])", r"\1", cand)):
            try:
                return json.loads(variant), None
            except Exception as e:  # noqa: BLE001 汇总最后一个解析错误
                last = e
    return None, last
