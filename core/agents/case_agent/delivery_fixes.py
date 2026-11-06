# -*- coding: utf-8 -*-
"""交付稿正文修复：只认语言模式，不含任何项目词。

从 `scripts/build_v32_delivery.py` 拆出来的原因：正文修复规则会持续增加，
和编排放一起会顶破单文件 300 行红线。每条修复都返回留痕，便于逐条举证。

四类修复：
- 前置条件的「未登记」：有下文的删占位留有效信息，没下文的换成有出处的口径；
- 预期里被吃掉的模板词：从流程页原文取回，不自己造词；
- 备注引用：占位句换成待澄清编号，含提示类断言的用例补挂同一编号；
- 待澄清清单按问题文本合并重复项，引用号不重编（删了不补号、不复用）。
"""
from __future__ import annotations

import re

PROMPT_RE = re.compile(r"提示|弹出|toast|浮窗", re.I)
_UNREG = re.compile(r"^(\d+)\.\s*([^：:\n]{2,12})：未登记[，,]?\s*([^\n]*)$", re.M)
_TREF = re.compile(r"T-\d{2,}")
_TPL = re.compile(r"以(「[^」]+」)的形式")
_EMPTY_TPL = "以的形式"
_INTRANET = re.compile(
    r"https?://(?:10|172\.(?:1[6-9]|2\d|3[01])|192\.168)\."
    r"\d{1,3}\.\d{1,3}(?::\d+)?/?[^\s，。；）」]*")
_ACCOUNT = re.compile(r"(账号\s*)[A-Za-z][A-Za-z0-9_]{3,}")
_TEXT_COLS = ("用例标题", "前置条件", "测试步骤", "预期结果", "备注")


def redact_env_secrets(cases: list[dict]) -> list[str]:
    """跑批稿里模型把环境档案的内网地址/账号名写进了正文，交付稿要推公开仓库。

    只脱敏这两类标识，不动任何断言、数值或页面文案；执行端按环境档案取真值。
    """
    out: list[str] = []
    for c in cases:
        for col in _TEXT_COLS:
            v = str(c.get(col) or "")
            fixed = _INTRANET.sub("（测试环境入口地址见项目环境档案）", v)
            fixed = _ACCOUNT.sub(r"\1（测试账号见项目环境档案）", fixed)
            if fixed != v:
                c[col] = fixed
                out.append(f"{c.get('用例编号')} {col} 脱敏")
    return out


def prompt_cases(cases: list[dict]) -> list[dict]:
    """预期里写了提示类断言的用例：文案要有落点，否则这句今天没法判定。"""
    return [c for c in cases if PROMPT_RE.search(str(c.get("预期结果") or ""))]


def fix_preconditions(cases: list[dict], env_text: str) -> list[str]:
    """清「未登记」：不删有信息量的后半句，也不编一个环境名/版本号。"""
    out: list[str] = []
    for c in cases:
        pre = str(c.get("前置条件") or "")
        if "未登记" not in pre:
            continue

        def _repl(m: re.Match) -> str:
            num, key = m.group(1), m.group(2)
            rest = m.group(3).strip().rstrip("。")
            return (f"{num}. {key}：{env_text}" if not rest
                    else f"{num}. {key}：{rest}。")

        fixed = _UNREG.sub(_repl, pre)
        c["前置条件"] = fixed
        out.append(f"{c.get('用例编号')} 前置条件「未登记」→ "
                   f"{'脱敏环境口径' if env_text in fixed else '保留有效权限要求'}")
    return out


def fix_empty_template(cases: list[dict], flow_text: str) -> list[str]:
    """从流程页同一步的原文取回被吃掉的模板词，不从零编一句。"""
    m = _TPL.search(flow_text)
    if not m:
        return []
    out = []
    for c in cases:
        exp = str(c.get("预期结果") or "")
        if _EMPTY_TPL not in exp:
            continue
        c["预期结果"] = exp.replace(_EMPTY_TPL, f"以{m.group(1)}的形式")
        out.append(f"{c.get('用例编号')} 预期补回模板词 {m.group(1)}")
    return out


def rewrite_notes(cases: list[dict], text_tid: str) -> int:
    """备注里所有文案占位与提示类断言，统一指向同一条待澄清编号。"""
    n = 0
    for c in cases:
        note = str(c.get("备注") or "")
        if text_tid and "以实测为准" in note:
            note = note.replace("提示文案需求未写，以实测为准",
                                f"提示文案见 {text_tid}")
            note = note.replace("，以实测为准", f"，见 {text_tid}").replace(
                "以实测为准", f"见 {text_tid}")
        if (text_tid and text_tid not in note
                and PROMPT_RE.search(str(c.get("预期结果") or ""))):
            note = (note + "；" if note else "") + f"提示文案见 {text_tid}"
            n += 1
        c["备注"] = note
    return n


def merge_duplicate_pending(pending: list[dict], cases: list[dict]):
    """按问题文本合并同一问，关联用例取并集，返回 (清单, 旧号→保留号, 合并对)。

    引用号刻意不重编：清单编号是引用号，删了不补号、不复用；重编会让全稿
    百余处引用一起改号，引入新错的风险远大于跳号这点形式瑕疵。
    """
    seen: dict[str, dict] = {}
    keep: list[dict] = []
    dup: dict[str, str] = {}
    pairs: list[tuple[str, str]] = []
    for it in pending:
        key = re.sub(r"\s+", "", str(it.get("question") or ""))
        tid = str(it.get("id") or "")
        if key and key in seen:
            first = seen[key]
            parts = (str(first.get("ref") or "") + "、" +
                     str(it.get("ref") or "")).split("、")
            first["ref"] = "、".join(dict.fromkeys(x for x in parts if x))
            dup[tid] = str(first["id"])
            pairs.append((tid, str(first["id"])))
        else:
            if key:
                seen[key] = it
            keep.append(it)
    if dup:
        for c in cases:
            for col in ("用例标题", "前置条件", "测试步骤", "预期结果", "备注"):
                v = str(c.get(col) or "")
                if _TREF.search(v):
                    c[col] = _TREF.sub(
                        lambda m: dup.get(m.group(0), m.group(0)), v)
    return keep, dup, pairs


__all__ = ["prompt_cases", "fix_preconditions", "fix_empty_template",
           "rewrite_notes", "merge_duplicate_pending", "redact_env_secrets",
           "PROMPT_RE"]
