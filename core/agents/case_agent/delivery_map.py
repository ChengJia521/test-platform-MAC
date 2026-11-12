# -*- coding: utf-8 -*-
"""V3.2 交付的模块码 / 页面路径配置生成（通用层，零项目词）。

优先级：人工精修 map > 自动派生。自动派生只认两处**有出处**的数据：
  ① 模块名 = 用例稿的 sheet 名；② 页面/Tab 名 = PRD 原文引号里的页面短语。
查不到页面出处的，页面层退回模块名本身（用例稿自带，不是编的），并往 gaps
登记一条待澄清，由管线写进 T-xx 清单——绝不编一个页面名。

模块码按模块名排序给纯字母序号码（MA/MB/…），不含任何业务含义，也不含数字，
换任何项目都稳定可复算。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

# 页面/Tab 的技术后缀词，不是业务词；只抓引号里的原文短语，不猜裸词。
_PAGE_TOKEN = r"(?:页面|页|Tab|tab|table|列表|详情|配置区)"
_QUOTED = re.compile(
    r"[「\[\"']([^」\]\"'，,；;。:：\n]{1,24}?" + _PAGE_TOKEN + r")[」\]\"']")
_SUFFIX = re.compile(r"(?:页面|页|Tab|tab|table|列表|详情|配置区)$")


def _code(i: int) -> str:
    """0→MA、25→MZ、26→MAA；纯字母，供人读编号与追溯区间共用。"""
    n, out = i + 1, ""
    while n:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return "M" + out


def pages_in_prd(prd_text: str) -> list[str]:
    """PRD 原文里被引号标出的页面名，去重保序。"""
    out: list[str] = []
    for hit in _QUOTED.findall(str(prd_text or "")):
        name = hit.strip()
        if name and name not in out:
            out.append(name)
    return out


def _common_len(stem: str, module: str) -> int:
    """最长公共子串长度；只用来挑最贴切的页名，不产生新词。"""
    best = 0
    for i in range(len(stem)):
        for j in range(i + best + 1, len(stem) + 1):
            if stem[i:j] not in module:
                break
            best = j - i
    return best


def match_page(module: str, pages: list[str]) -> str:
    """取与模块名最长公共子串最长的页名，且至少 3 字；否则返回空（不硬凑）。

    只认 2 字会踩坑：多个模块共享「模块」「查询」这类通用词时，第一张页名
    会被分给所有模块——等于给它编了一个没出处的页面路径。
    """
    m = str(module or "")
    scored = [(_common_len(_SUFFIX.sub("", p).strip() or p, m), p)
              for p in pages]
    best, hit = max(scored, default=(0, ""))
    return hit if best >= 3 else ""


def _module_entry(module: str, code: str, prd_pages: list[str],
                  prd_text: str) -> dict:
    page = match_page(module, prd_pages)
    if page:
        source = "PRD 原文引号内的页面/Tab 名；与模块名共现，出处见需求原文"
    else:
        page = module
        source = ("PRD 未明示该模块的页面/Tab 名；页面层沿用用例稿 sheet 名"
                  "（有出处），真机菜单树另登记待澄清")
    return {"code": code, "page": page, "source": source}


def _registered_page(project: str, module: str, prd: str) -> str:
    """查项目页面登记表，回答「这个模块在哪个页面」。

    与生成侧的 `module_grounded` 复用同一张表与同一道安全闸：目标页必须在
    需求原文/侦察快照里有出处，配置不能绕过零编造。查不到就返回空，让上层
    照旧沿用模块名并登记待澄清——**不替产品起名**。
    """
    try:
        from core.generator import page_map
        from core.generator.fact_guard import FactGuard
        return page_map.page_for(project, module, FactGuard(prd, project))
    except Exception:                       # noqa: BLE001  登记表坏了不拖垮交付
        return ""


def build_map(project: str, modules: list[str], prd_text: str = "",
              product: str = "", requirement: str = "",
              existing: dict | None = None) -> tuple[dict, list[dict]]:
    """返回 (cfg, gaps)。existing 有值时不覆盖任何人工字段，只补缺模块。"""
    mods = sorted({str(m) for m in modules if str(m).strip()})
    prd = str(prd_text or "")
    pages = pages_in_prd(prd)
    base = dict(existing or {})
    cfg = {
        "说明": base.get("说明") or "模块码与页面路径表；业务词只在本数据文件里出现。",
        "product": base.get("product") or product or project,
        "requirement": base.get("requirement") or requirement or project,
        "modules": dict(base.get("modules") or {}),
        "无独立章节的模块": dict(base.get("无独立章节的模块") or {}),
        "侧栏菜单名仍待澄清": base.get("侧栏菜单名仍待澄清") or "",
        "doc_notes": dict(base.get("doc_notes") or {}),
    }
    gaps: list[dict] = []
    if existing:
        # 人工精修过的表视为已完成出处核对，不新增缺输入追问。
        for i, m in enumerate(mods):
            if m not in cfg["modules"]:
                cfg["modules"][m] = _module_entry(m, _code(i), pages, prd)
            else:
                # 刷新仍缺父级或仍带层级的页面路径：已有 map 里写死的同名回退项、
                # 或 path_of 留下的两级「top > item」，用真机菜单树反推所属一级
                # 菜单补成单级真实路径（保证 V3.2 三级格式）；人工精修过的字段
                # 若已是单级真实页面名则不动。
                it = cfg["modules"][m]
                if it.get("page") == m or ">" in str(it.get("page") or ""):
                    try:
                        from core.ui import menu_tree_top
                        t = menu_tree_top.top_of(project, m)
                        if t:
                            it["page"] = t
                            it["source"] = ("真机菜单树（页面侦察采集）已确认所属"
                                            "一级菜单：页面层用该顶部菜单名")
                        else:
                            it["page"] = m   # 仍无父级：保持模块名，render_path 兜底重复末级
                    except Exception:       # noqa: BLE001
                        pass
        return cfg, gaps

    missing: list[str] = []
    for i, m in enumerate(mods):
        item = _module_entry(m, _code(i), pages, prd)
        confirmed = False
        if item["page"] == m:
            # PRD 没给页面/Tab 名，但项目可能已经用真机答案登记过「这模块在哪页」。
            # 有登记就用真实入口，不再把 sheet 名冒充页面名、也不再重复追问产品。
            # 除人工登记表外，再查真机菜单树：先用路由嵌套 + 菜单分组反推所属
            # 一级菜单（单级父名，保证 V3.2 三级路径恰好三级），查不到才退回
            # 两级侧栏路径（原逻辑）。
            known = _registered_page(project, m, prd)
            source = ("项目页面登记表已确认所属页面（有出处）；页面层用该"
                      "真实入口，页内 Tab/面板见模块名")
            if not known:
                try:
                    from core.ui import menu_tree_top
                    known = menu_tree_top.top_of(project, m)
                    source = ("真机菜单树（页面侦察采集）已确认所属一级菜单："
                              "页面层用该顶部菜单名，页内功能见模块名")
                except Exception:           # noqa: BLE001  菜单树坏了不拖垮交付
                    known = ""
            if not known:
                try:
                    from core.ui import menu_tree
                    p = menu_tree.path_of(project, m)
                    # 只取一级菜单名，保证 page 是单级（V3.2 三级路径要求「产品 >
                    # 页面 > 功能点」恰好三级；path_of 返回的两级「top > item」
                    # 直接拼会变成四级，这里降回单级顶部菜单名）。
                    known = p.split(" > ")[0] if p else ""
                    source = ("真机菜单树（页面侦察采集）已确认所属一级菜单："
                              "页面层用该顶部菜单名，页内功能见模块名")
                except Exception:           # noqa: BLE001
                    known = ""
            if known:
                item["page"] = known
                item["source"] = source
                confirmed = True
        cfg["modules"][m] = item
        cfg["无独立章节的模块"][m] = {
            "label": "PRD 未提供独立章节号，按用例稿模块名归属",
            "note": "不编造章节编号；需求段落↔检查点的映射见需求追溯表",
        }
        # 「page 等于模块名」只是回退的代理判据：登记表确认过的模块即使同名
        # （模块本身就是真实页面名）也算有出处，不该再问产品要菜单树。
        if item["page"] == m and not confirmed:
            missing.append(m)
    if missing:
        gaps.append({
            "question": ("【待确认】以下模块的页面/Tab 名在 PRD 原文中无明示出处，"
                         "交付稿页面层暂用用例稿模块名（非真机菜单树），"
                         "请提供真机侧栏菜单名与页面路径"),
            "ref": "页面路径 · " + "、".join(missing[:6]),
        })
    if not prd.strip():
        gaps.append({
            "question": "【待确认】本次未提供 PRD 原文，需求追溯表只能按模块归属，"
                        "无法给出章节号；请补充需求文档以便逐段追溯",
            "ref": "需求追溯表 · 全部模块",
        })
    return cfg, gaps


def load_or_build(map_path: str | Path | None, project: str,
                  modules: list[str], prd_text: str = "", product: str = "",
                  requirement: str = "") -> tuple[dict, list[dict]]:
    """有人工 map 就复用；否则现推一份，并把结果落盘供自检旁路使用。"""
    p = Path(map_path) if map_path else None
    if p and p.exists():
        return build_map(project, modules, prd_text, product, requirement,
                         existing=json.loads(p.read_text(encoding="utf-8")))
    cfg, gaps = build_map(project, modules, prd_text, product, requirement)
    if p:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2),
                     encoding="utf-8")
    return cfg, gaps


def save(cfg: dict, path: str | Path) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


__all__ = ["build_map", "load_or_build", "pages_in_prd", "match_page", "save"]
