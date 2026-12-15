"""write_cases 的 JSON 容错读取：围栏、说明文字、尾逗号先修复再报错。"""

from __future__ import annotations

import json
import re

__all__ = ["load_cases", "write_failed"]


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


def write_failed(text: str) -> bool:
    """这次 write_cases 返回是不是「写盘失败」。

    统一前缀覆盖所有硬失败（非法 JSON、参数错误、异常，见 tools_io._fail）；
    另外兼容结构化 {"ok": false, "error": ...} 的裸返回。检查点三问的拦截
    返回也带 ok=false，但它带「自查」且是让模型按清单返修的正常回路，不算
    写盘失败——否则两轮就收尾，模型没机会改。
    """
    if text.startswith("[write_cases 失败]"):
        return True
    if not text.startswith("{"):
        return False
    try:
        body = json.loads(text)
    except ValueError:
        return False
    return (isinstance(body, dict) and body.get("ok") is False
            and "自查" not in body)
