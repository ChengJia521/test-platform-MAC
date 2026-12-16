"""选择器注册表：DOM 扫描 → 合并入册 → 翻译器优先引用。

它是「侦察映射表」的姊妹层，定位不同：
- 侦察映射表（selector_map）：人驱动、逐页深度采集，带 context/快照，TTL 管控；
- 注册表（本模块）：机器扫描、**增量合并**、按「页面URL路径:动作:目标」建元素
  索引，记录 source 来源与快照引用，给翻译器一个「先查注册表、未命中才走降级
  链或 TODO」的兜底来源，也把散落在各测试文件里的定位器收敛成同一份定义。

文件按项目隔离：`data/kb/selectors/<项目>/selector_registry.json`。
形状：{"<路径>::<动作>:<目标>": {"path","action","target","css","struct",
      "role","id","name","placeholder","cls","source","ts","snap"}}

source 取值（层级纪律同样适用于来源）：scan（DOM 扫描）/ manual（人工）/
recon（侦察回写）。同键合并时 manual > recon > scan，先到者的细节保留。
"""

from __future__ import annotations

import json
import os
import time

# source 优先级：数字越大越可信（合并时胜出）
_SRC_RANK = {"scan": 1, "recon": 2, "manual": 3}
_KEYS = ("path", "action", "target", "css", "struct", "role", "id", "name",
         "placeholder", "cls", "snap")

# 页面候选语义锚点：可点 / 可填 / 有语义属性的最小集合（运行时经 JS 采集）
_SCAN_JS = ("() => Array.from(document.querySelectorAll("
            "'a,button,input,select,textarea,[role],[data-testid],[contenteditable]'))"
            ".map(e=>({tag:e.tagName.toLowerCase(),id:e.id||'',"
            "name:e.getAttribute('name')||'',ph:e.getAttribute('placeholder')||'',"
            "aria:e.getAttribute('aria-label')||'',tid:e.getAttribute('data-testid')||'',"
            "role:e.getAttribute('role')||'',type:e.getAttribute('type')||'',"
            "cls:(e.className&&e.className.baseVal===undefined?"
            "String(e.className):'').slice(0,80),"
            "t:(e.innerText||e.value||'').trim().slice(0,30),"
            "vis:!!(e.offsetWidth||e.offsetHeight)}))")
_FILL_TAGS = ("input", "textarea", "select")


def reg_file(project: str, root: str = "") -> str:
    base = root or os.getcwd()
    return os.path.join(base, "data", "kb", "selectors", project,
                        "selector_registry.json")


def load(project: str, root: str = "") -> dict:
    path = reg_file(project, root)
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:                              # noqa: BLE001
        return {}
    if not isinstance(data, dict):
        return {}
    try:                                           # schema 校验：只 warn 不阻断
        from core import registry_schema as _rs
        errs = _rs.validate_selector_registry(data)
        if errs:
            import warnings
            base = os.path.abspath(root or os.getcwd())
            try:
                shown = os.path.relpath(os.path.abspath(path), base)
            except ValueError:
                shown = os.path.basename(path)
            shown = shown.replace(os.sep, "/")
            warnings.warn("选择器注册表 %s 有 %d 处不合规（首位：%s）"
                          % (shown, len(errs), errs[0]))
    except Exception:                              # noqa: BLE001
        pass
    return data


def _save(project: str, table: dict, root: str = "") -> None:
    path = reg_file(project, root)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(table, f, ensure_ascii=False, indent=1, sort_keys=True)


def entry_key(path: str, action: str, target: str) -> str:
    return "%s::%s:%s" % ((path or "/").rstrip("/"), action,
                          str(target or "").strip())


def scan_page_dom(page, url: str = "") -> list[dict]:
    """扫一页：只收可见、有语义锚点（text/placeholder/aria/testid）的候选。

    无锚点的裸 div 不收——那是 L3S/坐标的事，注册表只收「名字立得住」的元素。
    """
    try:
        rows = page.eval_on_selector_all(_SCAN_JS) or []
    except Exception:                              # noqa: BLE001
        return []
    path = "/"
    try:
        path = str(url or page.url or "").split("?")[0] or "/"
        host = path.split("://", 1)[-1]
        path = "/" + host.split("/", 1)[1] if "/" in host else "/"
    except Exception:                              # noqa: BLE001
        path = "/"
    out = []
    for r in rows:
        target = str(r.get("t") or r.get("ph") or r.get("aria")
                     or r.get("tid") or "").strip()
        if not target:
            continue
        if str(r.get("tag")) in _FILL_TAGS and str(r.get("type")) != "file":
            action = "fill"
        elif str(r.get("type")) == "file":
            action = "upload"
        else:
            action = "click"
        out.append({"path": path, "action": action, "target": target,
                    "tag": str(r.get("tag") or ""), "id": str(r.get("id") or ""),
                    "role": str(r.get("role") or ""),
                    "name": str(r.get("name") or ""),
                    "placeholder": str(r.get("ph") or ""),
                    "cls": str(r.get("cls") or "")})
    return out


def _struct_of(entry: dict) -> str:
    """简化结构路径：tag 优先带 id/class（L2.5 的候选来源）。"""
    tag, eid, cls = entry.get("tag") or "", str(entry.get("id") or ""), \
        str(entry.get("cls") or "")
    if eid:
        return "%s#%s" % (tag, eid) if tag else "#%s" % eid
    first = cls.split()[0] if cls else ""
    if first and all(c.isalnum() or c in "-_" for c in first.lstrip(".")):
        return "%s.%s" % (tag, first) if tag else first
    return tag or ""


def _same_entry(old: dict, fresh: dict) -> bool:
    """内容比对（忽略 ts）：ts 只表达「这条何时变过」，不能让它把重扫算成变更。

    2026-10-29：merge 原先每次都写 now 再整体比对，跨秒重扫必被判成「变了 2 条」，
    「同键重扫零变更」这条单测因此按机器速度随机红。
    """
    return all(str(old.get(k) or "") == str(fresh.get(k) or "")
               for k in list(_KEYS) + ["source", "struct"])


def merge(project: str, entries: list[dict], source: str = "scan",
          root: str = "") -> int:
    """增量合并：同键后到者不覆盖更高优先级 source 的条目。返回新增/更新数。"""
    table = load(project, root)
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    changed = 0
    for e in entries or []:
        key = entry_key(e.get("path"), e.get("action"), e.get("target"))
        if not key.endswith(":") and ":" in key.split("::", 1)[1]:
            fresh = {k: str(e.get(k) or "") for k in _KEYS}
            fresh["source"] = source
            fresh["struct"] = _struct_of(e)
            old = table.get(key)
            if old is not None and _SRC_RANK.get(source, 0) < _SRC_RANK.get(
                    str(old.get("source")), 0):
                continue                     # 低优先级来源不许打回高优先级
            if old is not None and _same_entry(old, fresh):
                continue                     # 内容没变：不算变更、也不刷 ts
            fresh["ts"] = now                # ts 只表达「这条何时变过」
            changed += 1
            table[key] = fresh
    if changed:
        _save(project, table, root)
    return changed


def attach_snapshot(project: str, keys: list[str], snap: str,
                    root: str = "") -> int:
    """给指定条目补快照引用（侦察/扫描落盘的 png/html 相对路径）。"""
    table = load(project, root)
    changed = 0
    for k in keys or []:
        if k in table and str(table[k].get("snap") or "") != str(snap or ""):
            table[k]["snap"] = str(snap or "")
            changed += 1
    if changed:
        _save(project, table, root)
    return changed


def query(project: str, path: str, action: str, target: str,
          root: str = "") -> dict | None:
    return load(project, root).get(entry_key(path, action, target))


def stats(project: str, root: str = "") -> dict:
    table = load(project, root)
    by_src: dict[str, int] = {}
    for e in table.values():
        s = str(e.get("source") or "?")
        by_src[s] = by_src.get(s, 0) + 1
    return {"entries": len(table), "by_source": by_src,
            "file": reg_file(project, root)}


def to_selector_table(project: str, root: str = "") -> dict:
    """注册表 → 侦察映射表同形状（给 selectors.use 合并，翻译器即查即用）。

    只转「有可定位属性」的条目；键用 target（侦察表按元素名查），source=registry。
    不带 context：注册表没有 tab 级上下文，留空（默认上下文）才不会被
    字段动作的 _ctx_ok 过滤掉。
    """
    out: dict[str, dict] = {}
    for key, e in (load(project, root) or {}).items():
        entry = {}
        for k in ("role", "id", "name", "placeholder", "cls"):
            if e.get(k):
                entry[k] = e[k]
        if not entry:
            continue
        entry["source"] = "registry"
        out.setdefault(str(e.get("target") or key), entry)
    return out
