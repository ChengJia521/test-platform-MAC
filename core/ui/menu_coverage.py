# -*- coding: utf-8 -*-
"""覆盖对账：真机功能清单 ↔ 用例实际覆盖的模块，输出「有功能没用例」的缺口。

为什么需要（2026-11-11 对照 ego+V3.2 稿）：人工/ego 稿一次覆盖 28 个模块（登录、
首页框架、系统管理全量、运营管理…），平台那次只覆盖 13 个——不是模型不会写，
而是**没人对账**：批量生成按章节走，章节没选到就静默漏掉，交付时也没人发现。
本模块把「漏了什么」变成一句可复核的话：真机菜单树里有的功能，用例里有没有。

口径（与零编造一致）：
- 真机清单只取 `bsk/ego_menu_tree.json`（采集到才算数，没采集不做推断）；
- 命中判据是**字面包含**：功能名出现在模块名或页面菜单里即算覆盖；
- 没采集菜单树的项目返回空缺口 + 明确说明，不伪装成「全都能覆盖」。
"""

from __future__ import annotations

from core.ui import menu_tree

__all__ = ["check", "render"]


def _mods(cases: list[dict]) -> list[str]:
    """用例实际覆盖的名字：模块名 + 页面菜单末段（两者都算到达过该功能）。"""
    out: list[str] = []
    for c in cases or []:
        if not isinstance(c, dict):
            continue
        m = str(c.get("模块") or "").strip()
        if m and m not in out:
            out.append(m)
        page = str(c.get("页面菜单") or "").strip()
        if page:
            tail = page.split(">")[-1].strip()
            if tail and tail not in out:
                out.append(tail)
    return out


_SUFFIX = ("管理", "查询", "列表", "详情", "配置", "设置", "维护")


def _core(name: str) -> str:
    """去掉功能名尾部的通用后缀，便于和「功能名 + 业务限定」的模块名对齐。

    真机实测（2026-11-11）：菜单叫「社会主体管理」，模型写的模块名是
    「社会主体与同名部门联动」——字面包含判不出来，但去掉「管理」两字就命中。
    """
    s = str(name or "").strip()
    for suf in _SUFFIX:
        if len(s) > len(suf) + 1 and s.endswith(suf):
            return s[: -len(suf)]
    return s


def _hit(name: str, names: list[str]) -> bool:
    a = _core(name)
    if len(a) < 2:
        return False
    for n in names:
        b = _core(n)
        if len(b) >= 2 and (a in n or a in b or b in a):
            return True
    return False


def check(project: str, cases: list[dict]) -> dict:
    """返回 {ok, total, covered, missing, rate, hint}。

    missing 里是**真机有、用例没有**的功能名（带所属分组），供人工决定补不补。
    """
    pairs = menu_tree.paths(project or "")
    if not pairs:
        return {"ok": False, "total": 0, "covered": [], "missing": [], "rate": 0.0,
                "hint": "本项目没有真机菜单树（data/kb/selectors/<项目>/bsk_menu_tree.json），"
                        "无法对账；先跑 scripts/bsk_menu_tree.py 采集"}
    names = _mods(cases)
    covered: list[tuple[str, str]] = []
    missing: list[tuple[str, str]] = []
    for name, path in pairs:
        (covered if _hit(name, names) else missing).append((name, path))
    total = len(pairs)
    return {
        "ok": True, "total": total, "covered": covered, "missing": missing,
        "rate": (len(covered) / total) if total else 0.0,
        "hint": ("真机菜单树共 %d 项功能，用例覆盖 %d 项（%.0f%%）。"
                 "missing 里的功能要么补用例，要么在交付说明里写明本次不测。"
                 % (total, len(covered), 100 * (len(covered) / total if total else 0))),
    }


def render(res: dict, limit: int = 30) -> str:
    """给人看的一行段：覆盖结论 + 缺口清单（截断到 limit）。"""
    if not res.get("ok"):
        return res.get("hint") or "无法对账"
    lines = [res["hint"]]
    miss = res.get("missing") or []
    if miss:
        shown = "、".join(f"{p}" for _n, p in miss[:limit])
        lines.append("未覆盖：" + shown + ("等" if len(miss) > limit else ""))
    return "\n".join(lines)
