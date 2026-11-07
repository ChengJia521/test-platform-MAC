# -*- coding: utf-8 -*-
"""核心流程用例（V3.2 Step 2「核心流程测试」口径）。

V3.2 的生成顺序是 **核心流程优先，再补详细功能点**：一条流程 = 一个端到端块
（8~15 个主节点），验证「主路径能不能走通」；字段级校验（填 4 被拦、填 10001
被拦）属于详细功能点，不进流程。

平台此前的补全层全是**字段级**（字段矩阵/特例/维度追问），一条端到端主流程都
没有——一份需求的主路径断在第 3 步，用例表再厚也发现不了。这一层就是补它。

流程本身是**项目知识**（哪个菜单、点什么按钮、用哪条测试数据），不是通用语言
模式，所以放在 `data/projects/<项目>/config/flows.json`，与测试数据池、环境账号同级。
本模块只做「读配置 → 按项目已有的模块名归位 → 套 10 列模板」，不含任何业务词。
"""

from __future__ import annotations

import io
import json
import os

__all__ = ["load", "supplement", "summary"]

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_CFG = os.path.join("config", "flows.json")


def load(project: str) -> dict:
    """读项目流程配置；没有就返回空（没配流程的项目不多造一条）。"""
    if not project:
        return {}
    path = os.path.join(_ROOT, "data", "projects", project, _CFG)
    if not os.path.exists(path):
        return {}
    try:
        with io.open(path, encoding="utf-8") as f:
            return json.load(f) or {}
    except (ValueError, OSError):
        return {}


def _case(flow: dict, module: str, menu: str) -> dict | None:
    """一条流程 → 一条用例；步骤与预期数不等就整条丢掉（C 维硬红线）。"""
    steps = [str(s.get("do") or "").strip() for s in flow.get("steps") or []]
    expects = [str(s.get("expect") or "").strip() for s in flow.get("steps") or []]
    steps = [s for s in steps if s]
    expects = [e for e in expects if e]
    if not steps or len(steps) != len(expects):
        return None
    pre = [str(p).strip() for p in flow.get("pre") or [] if str(p).strip()]
    return {
        "用例标题": str(flow.get("title") or "")[:60],
        "前置条件": "\n".join(f"{i}. {p}" for i, p in enumerate(pre, 1))
                   or f"1. 已登录并进入「{module}」页。",
        "测试步骤": "\n".join(f"{i}、{s}" for i, s in enumerate(steps, 1)),
        "预期结果": "\n".join(f"{i}、{e}" for i, e in enumerate(expects, 1)),
        "优先级": str(flow.get("priority") or "P0"),
        "备注": str(flow.get("note") or ""),
        "页面菜单": menu or module,
        "模块": module,
        "测试结果": "",
        "截图": "",
    }


def supplement(project: str, cases: list[dict]) -> tuple[list[dict], dict]:
    """把项目流程挂到已有用例的模块上（模块名走 field_matrix 的同一套匹配）。"""
    from collections import Counter

    from core.generator import field_matrix as _fm

    cfg = load(project)
    stat = {"flows": 0, "added": 0, "skipped": 0, "modules": []}
    if not cfg:
        return [], stat
    names = [n for n, _ in Counter(
        str(c.get("模块") or "").strip() for c in cases
        if str(c.get("模块") or "").strip()).most_common()]
    menus = {str(c.get("模块") or "").strip(): str(c.get("页面菜单") or "").strip()
             for c in cases}
    out: list[dict] = []
    for mod in cfg.get("modules") or []:
        keys = [str(x) for x in mod.get("match") or [] if str(x).strip()]
        if not keys:
            continue
        # match 里的第一段是章节号、第二段是章节名，拼起来正好是章节标题全文。
        # 用「去掉标点后完全相等」而不是相似度匹配：配置是人写死的业务事实，
        # 名字对不上就该新建自己的模块，不能借相似度塞进别的页面（那是串台）。
        core = _fm._core(" ".join(keys))
        module = next((n for n in names if _fm._core(n) == core), "") or keys[-1]
        made = 0
        for flow in mod.get("flows") or []:
            stat["flows"] += 1
            c = _case(flow, module, menus.get(module, module))
            if c is None:
                stat["skipped"] += 1
                continue
            out.append(c)
            made += 1
        if made:
            stat["added"] += made
            stat["modules"].append(f"{module}×{made}")
    return out, stat


def summary(stat: dict) -> str:
    if not stat or not stat.get("flows"):
        return "核心流程：本项目未配置 flows.json，未产出流程用例"
    return (f"核心流程：{stat['flows']} 条流程，产出 {stat['added']} 条用例"
            f"（{('、'.join(stat['modules']))[:120]}）"
            + (f"；{stat['skipped']} 条因步骤与预期数不等被丢弃"
               if stat.get("skipped") else ""))
