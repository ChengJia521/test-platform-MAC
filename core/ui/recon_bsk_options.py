# -*- coding: utf-8 -*-
"""BSK 下拉枚举采集：把「点开下拉 → 读候选值」搬到 BSK 后端。

为什么单独一个模块（2026-11-11 实测）：`recon_options` 是 playwright 侧实现，
BSK 链路（`recon_bsk`）没有对应能力——同一批页面用 BSK 重采后**枚举值全部归零**
（system-user 从 14 组枚举变 0 组）。枚举是「零编造、可判定」的核心资产：
没有它，枚举类断言只能标【待确认】。本模块把这段能力补到 BSK 侧。

实现要点（都是真机踩出来的）：
- BSK 的 `@eNN` 是**单次观测内**的编号，点开下拉后快照结构变化、编号重排，
  所以每采一个字段都要**重新快照、按名字定位**，不能复用上一轮 ref；
- 只点开、不选择：读完按 Escape 收起，绝不改变任何业务数据的取值；
- 只认通用结构（combobox 角色 / option·listitem 条目），不认业务词；
- 失败只跳过该字段，不抛给侦察主流程。
"""

from __future__ import annotations

import re
import time

from core.ui import recon_bsk as rb

MAX_FIELDS = 10          # 每页最多点开几个下拉（防长页面拖垮采集时长）
MAX_OPTIONS = 30         # 单字段最多记几项

_COMBO_RE = re.compile(r'@e(\d+)\s+combobox\s+"([^"]*)"')
_OPT_RE = re.compile(r'@e\d+\s+(?:option|listitem)\s+"([^"]+)"')

__all__ = ["collect", "merge_into"]


def _snapshot(sid: str) -> str:
    return rb._run(["snapshot", "--session", sid]).stdout or ""


def _combos(snap: str) -> list[str]:
    """本页可点开的下拉名（按出现顺序去重）。"""
    out: list[str] = []
    for _i, name in _COMBO_RE.findall(snap):
        n = re.sub(r"\s*\[has-submenu\]\s*", "", name).strip()
        if n and n not in out:
            out.append(n)
    return out


def _find_ref(snap: str, name: str) -> str:
    """按名字在当前快照里定位 combobox 的 ref（编号每轮都会变，必须现取）。"""
    for _i, nm in _COMBO_RE.findall(snap):
        clean = re.sub(r"\s*\[has-submenu\]\s*", "", nm).strip()
        if clean != name:
            continue
        m = re.search(r'(@e\d+)\s+combobox\s+"' + re.escape(nm) + '"', snap)
        if m:
            return m.group(1)
    return ""


def collect(sid: str, max_fields: int = MAX_FIELDS) -> dict[str, list[str]]:
    """采本页下拉的候选值：{字段名: [选项…]}。已打开的下拉会按 Escape 收起。"""
    out: dict[str, list[str]] = {}
    names = _combos(_snapshot(sid))[:max_fields]
    for name in names:
        snap = _snapshot(sid)
        ref = _find_ref(snap, name)
        if not ref:
            continue
        before = set(_OPT_RE.findall(snap))
        try:
            ctx, _o = rb._ids(rb._sync(sid))
            rb._run(["click", "--ref", ref, "--session", sid, "--context", ctx])
            time.sleep(1.0)
            after = _OPT_RE.findall(_snapshot(sid))
            vals: list[str] = []
            for v in after:
                t = re.sub(r"\s+", " ", str(v)).strip()
                if t and t not in vals and t not in before:
                    vals.append(t[:40])
            if not vals:                       # 兜底：点开前后文本 diff（去掉已知项）
                for v in after:
                    t = re.sub(r"\s+", " ", str(v)).strip()
                    if t and t not in vals and t not in before:
                        vals.append(t[:40])
            if vals:
                out[name] = vals[:MAX_OPTIONS]
        except Exception:                     # noqa: BLE001  单字段失败不影响其它
            pass
        finally:
            rb._run(["press", "--key", "Escape", "--session", sid])
            time.sleep(0.4)
    return out


def merge_into(table: dict, options: dict[str, list[str]]) -> int:
    """把枚举并入该页映射表：命中同名控件就挂 options，返回写入字段数。"""
    if not options or not isinstance(table, dict):
        return 0
    n = 0
    for name, vals in options.items():
        for key, entry in table.items():
            if not isinstance(entry, dict):
                continue
            ename = str(entry.get("name") or "").strip()
            if ename != name:
                continue
            entry["options"] = list(vals)
            entry["role"] = entry.get("role") or "select-container"
            n += 1
            break
    return n
