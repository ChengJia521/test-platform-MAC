"""ego-browser 侦察适配层（可选第二通道）。

把 ego-browser 的 snapshot / 页面元素（artifact JSON）转成平台既有的侦察产物
（selector_registry + selector_map + 菜单树），使生成器的翻译器 / page_texts
**零改动**即可消费真实环境的菜单、控件名与预期文案。

设计原则（铁律：可复用 / 可拓展，开发期总优先）：
- 不替换现有 Playwright 侦察（core/ui/recon.py），仅作为**可选**来源。
  source="recon" 与既有侦察回写同级别（合并优先级 manual > recon > scan）。
- 零业务词、零项目名、零 URL 硬编码：全部来自 artifact，与具体被测系统无关。
- 单文件 ≤300 行；artifact schema 由本模块定义并校验，agent 侧 ego 脚本照此产出。

artifact 形状（agent 侧 ego-browser 脚本应产出的 JSON）：
{
  "tool": "ego-browser", "version": "2.2.0",
  "base_url": "https://...", "login": "ok|handoff|failed",
  "topMenus": [ {"top": "系统管理",
                 "items": [ {"text":"用户管理","href":"/system/user"}, ... ]}, ... ],
  "pages": [ {"top":"系统管理","text":"用户管理","path":"/system/user",
              "title":"", "url":"https://.../system/user",
              "elements":[ {"tag":"button","id":"","name":"","ph":"",
                            "aria":"","role":"button","type":"",
                            "cls":"","t":"新增","vis":true}, ... ]}, ... ]
}
元素取数规则与 core/ui/selector_registry.scan_page_dom 同构：
action = upload(fill) 当 tag∈{input,textarea,select} 且非 file，否则 click；
target = 可见文本 t / placeholder / aria-label / data-testid 之一。
"""

from __future__ import annotations

import json
import os
import time
import urllib.parse

from core.ui import selector_registry as _reg
from core.ui import selectors as _sel

_FILL_TAGS = ("input", "textarea", "select")


def _path_of(url: str) -> str:
    """从页面 url 取路由路径（与扫描映射表同规则：`/a/b` 或根 `/`）。"""
    u = str(url or "").strip().split("?")[0]
    if not u:
        return "/"
    try:
        p = urllib.parse.urlsplit(u).path or "/"
    except Exception:  # noqa: BLE001
        p = "/"
    return p or "/"


def _normalize_element(e: dict, path: str) -> dict | None:
    """把一个 ego 元素映射成 selector_registry 条目（与 scan_page_dom 同构）。

    无锚点（没有任何可定位文本）的裸节点丢弃——那是坐标/布局的事，注册表只收
    「名字立得住」的元素。
    """
    if not isinstance(e, dict):
        return None
    tag = str(e.get("tag") or "").lower()
    etype = str(e.get("type") or "")
    target = str(e.get("t") or e.get("ph") or e.get("aria")
                 or e.get("tid") or "").strip()
    if not target:
        return None
    # 侧边栏 <li> 容器会把整列子菜单名拼成一段带换行的文本，不是真实控件名；
    # 真实控件名是单行短串（按钮/输入框/提示）。多行或超长一律丢弃，避免污染注册表。
    if "\n" in target or len(target) > 48 or target.count("  ") > 1:
        return None
    if tag in _FILL_TAGS and etype != "file":
        action = "fill"
    elif etype == "file":
        action = "upload"
    else:
        action = "click"
    return {"path": path, "action": action, "target": target,
            "tag": tag, "id": str(e.get("id") or ""),
            "role": str(e.get("role") or ""),
            "name": str(e.get("name") or ""),
            "placeholder": str(e.get("ph") or ""),
            "cls": str(e.get("cls") or "")}


def _page_table(page: dict) -> dict:
    """单页元素 → 侦查映射表形状（target → 条目），供 selectors.save_page 落盘。"""
    path = _path_of(page.get("url") or page.get("path") or "")
    table: dict[str, dict] = {}
    for e in page.get("elements") or []:
        ent = _normalize_element(e, path)
        if not ent:
            continue
        key = ent["target"]
        if key in table:        # 同名控件去重，保留首个含 role 的
            if not table[key].get("role") and ent.get("role"):
                table[key] = ent
            continue
        table[key] = ent
    return table


def ingest_artifact(path: str, project: str, root: str = "") -> dict:
    """解析 artifact → 写 selector_registry + 每页 selector_map + 菜单树。

    返回 {pages, entries, by_page, menu_tree, errors}。幂等：重复摄入只增量合并，
    同键同内容不算变更（selector_registry.merge 已保证）。
    """
    with open(path, encoding="utf-8") as fh:
        art = json.load(fh)
    pages = art.get("pages") or []
    entries: list[dict] = []
    by_page: dict[str, int] = {}
    errors: list[str] = []
    for pg in pages:
        tbl = _page_table(pg)
        if not tbl:
            continue
        rpath = _path_of(pg.get("url") or pg.get("path") or "")
        try:
            _sel.save_page(project, rpath, tbl,
                           url=str(pg.get("url") or ""), groups=None)
        except Exception as e:                  # noqa: BLE001  单页失败不拖垮整体
            errors.append("%s: %s" % (pg.get("text"), e))
        ents = [_normalize_element(e, rpath) for e in (pg.get("elements") or [])]
        ents = [x for x in ents if x]
        if ents:
            try:
                _reg.merge(project, ents, source="recon", root=root)
            except Exception as e:              # noqa: BLE001
                errors.append("%s: %s" % (pg.get("text"), e))
            entries.extend(ents)
        by_page[str(pg.get("text") or rpath)] = len(tbl)

    # 菜单树（真实环境口径）——生成器若读取即可对齐模块命名，否则作为结果产物留档
    try:
        _save_menu_tree(project, art.get("topMenus") or [], root=root)
    except Exception as e:                      # noqa: BLE001
        errors.append("menu_tree: %s" % e)

    return {"pages": len(pages), "entries": len(entries),
            "by_page": by_page, "errors": errors,
            "registry": _reg.stats(project, root)}


def _save_menu_tree(project: str, top_menus: list, root: str = "") -> str:
    """真实菜单树落盘（data/kb/selectors/<项目>/ego_menu_tree.json）。"""
    base = root or os.getcwd()
    d = os.path.join(base, "data", "kb", "selectors",
                     _reg.safe_project(project) if hasattr(_reg, "safe_project")
                     else project)
    os.makedirs(d, exist_ok=True)
    out = os.path.join(d, "ego_menu_tree.json")
    data = {"captured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "topMenus": top_menus}
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    return out


def handoff_auth_gate(project: str, url: str, reason: str = "") -> dict:
    """返回一份「鉴权闸门」指令，供 agent 在登录 / 验证码处调用 ego 的 handOff。

    本函数本身不驱动浏览器（平台是 Python 仓库，ego 是 agent 侧技能）；它产出的是
    给 agent 的结构化契约：agent 据此在 ego 脚本里写 `await task.handOff()` 并暂停，
    等人工登录 / 过验证码后复用同一 space 继续。现有 recon 遇到验证码直接 ok=False
    放弃，这是 ego 相对它唯一的结构性优势，故单独成函数、可被生成链路按需调用。
    """
    return {"project": project, "login_url": str(url or ""),
            "action": "ego_handoff",
            "instruction": ("在 ego-browser 中打开 %s 并完成登录（含验证码/双因子）；"
                            "登录态就绪后调用 task.handOff() 暂停，待人工确认后"
                            "复用同一 TaskSpace 继续侦察。" % (url or "<被测地址>")),
            "reason": reason or "站点要求人工登录或验证码，现有自动侦察无法越过"}


def build_recon_result(project: str, root: str = "") -> dict:
    """镜像 recon._cached_result 的形状，让生成器把 ego 产物当「缓存侦察」直接消费。

    仅聚合已写入的 selector_map / registry，不启浏览器、不登录。
    """
    out = []
    for item in _sel.pages(project):
        p, meta = item["page"], item.get("meta") or {}
        groups = [{"context": "", "label": "默认页", "count": len(item.get("table") or {}),
                   "options": 0, "shot": "", "html": ""}]
        out.append({"path": p, "url": str(meta.get("url") or ""),
                    "count": len(item.get("table") or {}),
                    "table": item.get("table") or {}, "groups": groups,
                    "skipped": [], "raw": 0, "file": item.get("file"),
                    "cached": True, "shot": "", "html": ""})
    total = sum(p["count"] for p in out)
    return {"ok": bool(out), "cached": True, "login": "ego", "project": project,
            "pages": out, "entries": total,
            "contexts": sum(len(p.get("groups") or []) for p in out),
            "skipped": [], "map_files": [p["file"] for p in out if p.get("file")],
            "elapsed": 0.0, "error": "" if out else "没有可复用的映射表"}
