"""备注列瘦身：把台账复述、控件/入口警示挤出备注（2026-12-14 评审返工）。

为什么要这一步：沉淀到备注里的东西越堆越多（T-xx 标题复述 + 多条【待确认】
+ 判据参考 + 清理套话 + 控件警示），实测单条 230~273 字。备注本来是给执行的人
看的一句话依据，长到这个程度，真正要看的信息被埋了；而待澄清清单 sheet 里
同样的内容已经有完整一份，备注再抄一遍只是重复。

保留：本条 T 编号 + 【执行受阻】类硬标记 + 清理句（执行完要恢复现场）。
挤出：其余【待确认】细节、判据参考、控件/入口警示——它们都在待澄清清单里。
判据只看结构（T 编号、方括号硬标记、清理句关键词），不认任何业务词。
"""

from __future__ import annotations

import re

# 单条备注上限：超过就说明又在往里堆东西了。
MAX_NOTE = 80

# T-01 / T-12 这类台账编号（前缀形式，含全角冒号）。
_TID = re.compile(r"^T-?\d{1,3}\s*[：:]")

# TP-01/TP-12 这类测试点编号：写_cases 的大纲覆盖校验按它点名，压备注时必须留住，
# 否则「备注带 TP 编号」这条契约在瘦身后自己就断了（2026-12-14 评审 D）。
_TP = re.compile(r"TP-\d{1,3}")

# 硬标记：执行不了的状态比细节更重要，必须留在备注里。
_HARD = ("【执行受阻】", "【待确认】执行受阻")

# 清理句：执行完要恢复现场，执行的人需要看到。
_KEEP_WORDS = ("清理", "恢复现场")


def _keep(seg: str) -> bool:
    if any(w in seg for w in _HARD):
        return True
    return any(w in seg for w in _KEEP_WORDS)


def slim_note(note: str, limit: int = MAX_NOTE) -> str:
    """把一条备注压到 `limit` 字内，保留 T 编号 + 硬标记 + 清理句。"""
    text = str(note or "").strip()
    if not text or len(text) <= limit:
        return text
    segs = [s.strip() for s in re.split(r"[；;]", text) if s.strip()]
    if not segs:
        return text[:limit]
    head, rest = "", segs
    m = _TID.match(segs[0])
    if m:
        head, rest = segs[0][:m.end()].strip(), segs[1:]
        # 编号后面紧跟的那句通常是本条的判定理由，短就留着。
        if rest and len(rest[0]) <= 30 and not rest[0].startswith("【待确认】"):
            head += rest[0]
            rest = rest[1:]
    kept = [s for s in rest if _keep(s)]
    tps = []
    for s in segs:
        for tp in _TP.findall(s):
            if tp not in tps:
                tps.append(tp)
    out = "；".join([x for x in [head.rstrip("；：")] if x] + kept)
    if tps:
        out = (out + "；覆盖 " + "/".join(tps)).lstrip("；")
    if not out:
        out = head or segs[0]
    if len(out) > limit:
        # 截断时优先保证 TP 编号还在：先按 TP 从句尾巴上剥，再退到硬截。
        if tps:
            tail = "；覆盖 " + "/".join(tps)
            out = out[:max(0, limit - len(tail))].rstrip("；，、") + tail
        else:
            out = out[:limit].rstrip("；，、")
    return out


def slim(cases: list[dict], limit: int = MAX_NOTE) -> dict:
    """就地压一遍备注列；返回 {处理条数, 压缩前均长, 压缩后均长}。"""
    rows = [c for c in (cases or []) if isinstance(c, dict) and c.get("备注")]
    before = sum(len(str(c.get("备注") or "")) for c in rows)
    changed = 0
    for c in rows:
        old = str(c.get("备注") or "")
        new = slim_note(old, limit)
        if new != old:
            c["备注"] = new
            changed += 1
    after = sum(len(str(c.get("备注") or "")) for c in rows)
    n = len(rows) or 1
    return {"处理条数": changed, "压缩前均长": round(before / n),
            "压缩后均长": round(after / n)}
