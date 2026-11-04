"""生成期间的命中/未命中账本：哪些名字查到了表、哪些没查到、没查到的怎么处置。

从 `selectors` 拆出来（那个文件顶破 300 行上限）。`Tracker` 只依赖「表 + 匹配函数」，
不碰 contextvar；挂表/取表与上下文切换在 `selectors`，纯匹配在 `selector_match`。
"""

from __future__ import annotations

from core.ui.selector_map import ENTRY_KEYS, entries_of, is_expired
from core.ui.selector_match import _ctx_of, _norm, lookup, other_contexts


class Tracker:
    """一次生成过程中的命中/未命中账本。

    除了按名字去重汇总（命中率），还逐条记录「元素词 + 用例 + 步骤」，
    生成结果页据此展开未命中清单，并落盘到 recon-miss-<日期>.json。
    """

    def __init__(self, table: dict, project: str = "", metas: list | None = None):
        self.table = entries_of(table or {})
        self.project = project
        self.metas = list(metas or [])
        self.hits: dict[str, dict] = {}
        self.misses: dict[str, None] = {}
        self.ctx_misses: dict[str, list] = {}     # 未命中但存在于别的页签
        self.records: list[dict] = []             # 每次未命中一条（含用例/步骤）
        self._ctx = ""
        self._case_no, self._case_title = 0, ""
        self._step_no, self._step_text = 0, ""

    @property
    def ready(self) -> bool:
        return bool(self.table)

    @property
    def context(self) -> str:
        return self._ctx

    def set_context(self, name) -> None:
        self._ctx = _norm(name)

    def begin_case(self, no, title) -> None:
        self._case_no, self._case_title = int(no or 0), str(title or "")

    def begin_step(self, no, text) -> None:
        self._step_no, self._step_text = int(no or 0), str(text or "")

    def has_context(self, name) -> bool:
        """这个名字是不是某个上下文的入口（点了就该切进去）。"""
        want = _norm(name)
        return bool(want) and any(_ctx_of(e) == want for e in self.table.values())

    def _record(self, name: str, kind: str, handling: str = "pending",
                reason: str = "") -> dict:
        """同一用例同一步里同名同动作只记一条；重复调用只更新处置结果。"""
        for rec in reversed(self.records):
            if (rec["case_no"], rec["step_no"], rec["name"], rec["kind"]) == (
                    self._case_no, self._step_no, name, kind):
                if handling != "pending":
                    rec["handling"], rec["reason"] = handling, reason
                return rec
        rec = {"name": name, "element": name, "kind": kind,
               "case_no": self._case_no, "case_title": self._case_title,
               "step_no": self._step_no, "step": self._step_text,
               "handling": handling, "reason": reason}
        self.records.append(rec)
        return rec

    def take(self, name: str, kind: str = "any") -> dict | None:
        """查表并记账：命中返回条目（同时记入「要注入脚本的表」），否则返回 None。"""
        got = lookup(self.table, name, kind, self._ctx)
        if got is None:
            key = str(name or "").strip()
            if key:
                self.misses.setdefault(key, None)
                self._record(key, kind)
                if kind == "field":
                    others = other_contexts(self.table, key, kind)
                    if others:
                        self.ctx_misses[key] = list(others)
            return None
        key, entry = got
        self.hits[key] = entry
        self.misses.pop(key, None)
        self.ctx_misses.pop(key, None)
        return entry

    def classify(self, handling: str, reason: str = "", name: str = "",
                 kind: str = "") -> None:
        """给当前步骤的上一条未命中记录定处置：low-conf / todo / cross-page。"""
        want = str(name or "").strip()
        for rec in reversed(self.records):
            if want and rec["name"] != want:
                continue
            if kind and rec["kind"] != kind:
                continue
            if (rec["case_no"], rec["step_no"]) != (self._case_no, self._step_no):
                continue
            rec["handling"], rec["reason"] = handling, reason
            return

    def record_miss(self, name: str, kind: str, handling: str,
                    reason: str = "") -> None:
        """没有查表动作的未命中（图标按钮 / 上传控件）也要进清单。"""
        key = str(name or "").strip()
        if not key:
            return
        self.misses.setdefault(key, None)
        self._record(key, kind, handling, reason)

    def case_records(self, case_no: int) -> list[dict]:
        return [r for r in self.records if r["case_no"] == int(case_no or 0)]

    def used_table(self) -> dict:
        """真正用到的条目：注入脚本的 `SELECTORS`（不带全表，脚本才不会臃肿）。"""
        return {k: {kk: v[kk] for kk in ENTRY_KEYS if kk in v}
                for k, v in self.hits.items()}

    def summary(self) -> dict:
        total = len(self.hits) + len(self.misses)
        expired = bool(self.metas) and all(is_expired(m) for m in self.metas)
        items = [dict(r) for r in self.records]
        return {"project": self.project, "map_ready": self.ready,
                "map_entries": len(self.table), "context": self._ctx,
                "used": len(self.hits),
                "hit": len(self.hits), "miss": len(self.misses), "total": total,
                "rate": round(len(self.hits) * 100.0 / total) if total else 0,
                "misses": list(self.misses)[:12], "expired": expired,
                "ctx_miss": len(self.ctx_misses),
                "ctx_misses": {k: v for k, v in list(self.ctx_misses.items())[:6]},
                "miss_items": items,
                "low_conf": sum(1 for r in items if r.get("handling") == "low-conf"),
                "todo": sum(1 for r in items if r.get("handling") == "todo")}


def describe(stats: dict) -> str:
    """一句人话：「环境侦察命中率 12/15（80%），未命中：甲、乙」。"""
    stats = stats or {}
    if not stats.get("total"):
        return ("未使用映射表（建议先跑一次环境侦察，定位器按真实 role 生成，"
                "不会第一步就超时）")
    head = ("环境侦察命中率 %d/%d（%d%%）" % (stats.get("hit", 0),
                                          stats.get("total", 0),
                                          stats.get("rate", 0)))
    misses = [m for m in (stats.get("misses") or []) if m]
    if misses:
        more = "" if stats.get("miss") == len(misses) else " 等 %d 项" % stats.get("miss")
        head += "，未命中：" + "、".join(misses) + more
    elif stats.get("expired"):
        head += "（映射表已过期，建议重新侦察）"
    if stats.get("ctx_miss"):
        head += "；其中 %d 项存在于其它 tab（缺切换动作）" % stats["ctx_miss"]
    return head
