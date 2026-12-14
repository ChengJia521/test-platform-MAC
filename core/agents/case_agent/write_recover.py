"""写盘前的抢救与跨线程暂存（从 tools_io 拆出，2026-12-14 第三轮返工）。

两件事都属于「落库那一刻的兜底」，与工具参数解析无关：
1. `split_by_gate`：检查点三问拦全批时逐条分拣，能过的落盘、不过的留档（不许静默丢）；
2. 大纲编号的进程级暂存：ToolNode 在线程池里跑工具，read_chapter 写的 ContextVar
   到 write_cases 那个线程读不到，只能靠这份兜底。
"""

from __future__ import annotations

from core.generator.checkpoint_lint import check_one

__all__ = ["split_by_gate", "note_outline", "read_outline",
           "unit_name", "dropped_rows"]

# shortcut: 进程内假定一次只跑一个生成任务；并发多项目时后者会覆盖前者，
# 要支持并发就改成按 project 分键。
_OUTLINE: list[str] = []


def split_by_gate(cases: list[dict]) -> tuple[list[dict], list[dict]]:
    """按检查点三问逐条判：能过的留下，不过的连原因一起留档。"""
    keep, drop = [], []
    for c in cases or []:
        if not isinstance(c, dict):
            continue
        issues = check_one(c)
        if not issues:
            keep.append(c)
            continue
        drop.append({"id": str(c.get("用例编号") or c.get("用例标题") or "?")[:60],
                     "title": str(c.get("用例标题") or "")[:40],
                     "why": "；".join(f"[{i['rule']}]{i['why']}" for i in issues[:3])})
    return keep, drop


def note_outline(ids: list[str] | None) -> None:
    global _OUTLINE
    _OUTLINE = [x for x in (ids or []) if x]


def read_outline(box: dict) -> list[str]:
    """优先读本次会话的 box，读不到用进程级兜底。"""
    got = [x for x in ((box or {}).get("outline") or []) if x]
    return got or list(_OUTLINE)


def unit_name(m: dict) -> str:
    """单元名 + 分片标记，形如「授权（2of3）：失败」。"""
    parts = int(m.get("parts") or 1)
    return (str(m.get("unit") or "未命名单元")
            + (f"（{m.get('part')}of{parts}）" if parts > 1 else "")
            + f"：{m.get('why') or '未产出'}")


def dropped_rows(meta: dict) -> list[tuple[str, str]]:
    """整批被拦后单条留档的用例：不落盘但不能消失（2026-12-14 返工 1）。"""
    drop = [d for d in (meta.get("dropped_cases") or []) if isinstance(d, dict)]
    if not drop:
        return []
    detail = "；".join(f"{d.get('id')}（{d.get('why')}）" for d in drop[:8])
    return [("未落盘用例", f"{len(drop)} 条未过检查点三问，已留档未写入：{detail}"
                          + ("…" if len(drop) > 8 else "")
                          + "。改完标题/预期后单独提交")]
