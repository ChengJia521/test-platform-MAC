"""运行时定位降级链（链尾）：L2 contains → L2.5 结构相似度 → L3S 唯一结构 → L4 坐标。

层级纪律（与 core/ui/locator_resolver.py 的链头拼成一条链）：
- L2：scope 内 name/placeholder/text 的 contains 推断；多个可见命中 → warning；
- L2.5：当前页与快照页的文本签名相似度过阈值（可配）才启用结构路径候选，
  命中**必须**打「建议人工复核」警告，不静默通过；
- L3S：结构唯一兜底（S=structural）——只在全部候选里**唯一**命中时才采用，
  结果必须标注 level=L3S；与「L3 AI」是两回事，互不借用；
- L4：坐标兜底，默认关闭（UI_L4=1 才试），低置信（conf<0.6 / 出视口）拒绝盲点。

生成期辅助：`load_page_sigs`（快照 html → 页面文本签名）、`load_reg_structs`
（注册表结构路径候选）——都是生成脚本时注入的常量，运行时只读。
"""

from __future__ import annotations

import os
import re

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def text_sig(raw: str) -> str:
    """HTML → 规整文本签名（截 1500 字符）。侦察门控与 L2.5 必须同一口径。"""
    return _WS.sub(" ", _TAG.sub(" ", str(raw or ""))).strip()[:1500]


def load_page_sigs(project: str, root: str = "") -> dict:
    """data/kb/selectors/<项目>/*.html 快照 → {页名: 规整文本签名}（L2.5 用）。"""
    base = root or os.getcwd()
    folder = os.path.join(base, "data", "kb", "selectors", project)
    sigs: dict[str, str] = {}
    if not os.path.isdir(folder):
        return sigs
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".html"):
            continue
        try:
            raw = open(os.path.join(folder, name), encoding="utf-8",
                       errors="ignore").read()
        except Exception:                          # noqa: BLE001
            continue
        text = text_sig(raw)
        if text:
            sigs[name[:-5]] = text
    return sigs


def load_reg_structs(project: str, root: str = "") -> dict:
    """注册表的结构路径候选：{“路径|动作|目标”: [css 结构路径]}（L2.5 用）。"""
    from core.ui.selector_registry import load
    out: dict[str, list] = {}
    for key, entry in (load(project, root) or {}).items():
        struct = str((entry or {}).get("struct") or "").strip()
        if struct:
            out.setdefault(key, []).append(struct)
    return out


# ---------------------------------------------------------------- 运行时块
RESOLVER_HEAL = '''
# --------------------------------------------------------------- 降级链后半段
import difflib as _difflib

_L2_FIELD_SELS = ('[placeholder*="%s"]', '[aria-label*="%s"]', '[name*="%s"]',
                  '[title*="%s"]')
_L2_CLICK_SELS = ('button:has-text("%s")', 'a:has-text("%s")',
                  '[role="button"]:has-text("%s")', '[role="menuitem"]:has-text("%s")',
                  '[role="tab"]:has-text("%s")', '[role="link"]:has-text("%s")')
_L3S_FIELD_JS = ("() => Array.from(document.querySelectorAll("
                 "'input,textarea,[role=textbox],[role=searchbox]'))"
                 ".map(e=>({tag:e.tagName.toLowerCase(),id:e.id,"
                 "type:e.getAttribute('type')||'',name:e.getAttribute('name')||'',"
                 "ph:e.getAttribute('placeholder')||'',"
                 "aria:e.getAttribute('aria-label')||'',"
                 "vis:!!(e.offsetWidth||e.offsetHeight)})).filter(x=>x.vis)")
_L3S_CLICK_JS = ("() => Array.from(document.querySelectorAll("
                 "'button,a,[role=button],[role=menuitem],[role=tab],[role=link]'))"
                 ".map(e=>({tag:e.tagName.toLowerCase(),id:e.id,"
                 "t:(e.innerText||'').trim().slice(0,40),"
                 "aria:e.getAttribute('aria-label')||'',"
                 "vis:!!(e.offsetWidth||e.offsetHeight)})).filter(x=>x.t&&x.vis)")


def _l2_contains(page, action, target, kind):
    """L2：contains 推断。多个可见命中 → 仍取第一个但带复核警告。"""
    want = _sel_norm(target)
    if not want:
        return None, "", "", None
    tokens = [target] + list(_loc_names(target) or [])
    seen, sels = set(), []
    for t in tokens:
        safe = _css_text(t)
        pool = _L2_CLICK_SELS if kind == "click" else _L2_FIELD_SELS
        for tpl in pool:
            sel = tpl % safe
            if sel not in seen:
                seen.add(sel)
                sels.append(sel)
    root = page
    for sel in sels:
        try:
            loc = root.locator(sel)
            n = loc.count()
        except Exception:                          # noqa: BLE001
            continue
        if not n:
            continue
        got = _vis_first(loc, strict=True)
        if got is None:
            continue
        vis = sum(1 for i in range(min(n, 5))
                  if _visible_nth(loc, i))
        note = "contains 推断（%d 个候选）" % n
        if vis > 1:
            note += "，非唯一命中，建议人工复核"
        return got, "L2", note, (lambda s: (lambda p: p.locator(s)))(sel)
    return None, "", "", None


def _visible_nth(loc, i) -> bool:
    try:
        return bool(loc.nth(i).is_visible())
    except Exception:                              # noqa: BLE001
        return False


def _l25_structure(page, action, target, kind):
    """L2.5：页面签名相似度过阈值才试结构路径候选；命中必带复核警告。"""
    sigs = globals().get("PAGE_SIGS") or {}
    structs = globals().get("REG_STRUCTS") or {}
    if not sigs or not structs:
        return None, "", "", None
    try:
        cur = " ".join(page.locator("body").inner_text(timeout=3000).split())[:1500]
    except Exception:                              # noqa: BLE001
        return None, "", "", None
    best_key, best = "", 0.0
    for pk, sig in sigs.items():
        r = _difflib.SequenceMatcher(None, cur, str(sig)[:1500]).ratio()
        if r > best:
            best_key, best = pk, r
    if best < UI_L25_THRESHOLD:
        return None, "", "", None
    key = _loc_key(page, action, target)
    for cand in structs.get(key) or []:
        try:
            loc = page.locator(cand)
            if loc.count() != 1 or not _visible_nth(loc, 0):
                continue
        except Exception:                          # noqa: BLE001
            continue
        return (loc.first, "L2.5",
                "结构相似度 %.2f（页面 %s），建议人工复核" % (best, best_key),
                (lambda s: (lambda p: p.locator(s)))(cand))
    return None, "", "", None


def _l3s_unique(page, action, target, kind):
    """L3S：结构唯一兜底 —— 全部候选里唯一命中才采用，level 必须标 L3S。"""
    want = _sel_norm(target)
    if not want:
        return None, "", "", None
    js = _L3S_CLICK_JS if kind == "click" else _L3S_FIELD_JS
    try:
        rows = page.eval_on_selector_all(js) or []
    except Exception:                              # noqa: BLE001
        return None, "", "", None
    hits = []
    for r in rows:
        blob = _sel_norm(" ".join(str(v) for k, v in r.items() if k != "vis"))
        if want and want in blob:
            hits.append(r)
    if len(hits) != 1:
        return None, "", "", None                  # 非唯一 → 拒绝，不静默
    r = hits[0]
    rid, name, ph = str(r.get("id") or ""), str(r.get("name") or ""), \
        str(r.get("ph") or "")
    text = str(r.get("t") or "")
    if rid:
        sel, how = '[id="%s"]' % _css_text(rid), "id"
    elif kind == "click" and text:
        return (page.get_by_text(text, exact=True).first, "L3S",
                "唯一结构命中（text=%s）" % text[:20],
                lambda p: p.get_by_text(text, exact=True).first)
    elif ph:
        sel, how = '[placeholder="%s"]' % _css_text(ph), "placeholder"
    elif name:
        sel, how = '[name="%s"]' % _css_text(name), "name"
    else:
        return None, "", "", None
    try:
        loc = page.locator(sel)
        if loc.count() != 1:
            return None, "", "", None
    except Exception:                              # noqa: BLE001
        return None, "", "", None
    return loc.first, "L3S", "唯一结构命中（%s）" % how, \
        (lambda s: (lambda p: p.locator(s)))(sel)


def _l4_point(page, action, target, kind):
    """L4：坐标兜底。默认关闭；补丁带 conf 且 >=0.6、在视口内才执行，拒绝盲点。"""
    if not UI_L4 or action != "click":
        return None, "", "", None
    patch = (globals().get("KB_PATCHES") or {}).get(_loc_key(page, action, target))
    if not isinstance(patch, dict):
        return None, "", "", None
    pt = patch.get("point")
    if not (isinstance(pt, (list, tuple)) and len(pt) == 2):
        return None, "", "", None
    conf = float(patch.get("conf") or 0.0)
    if conf < 0.6:
        return None, "", "", None                  # 低置信拒绝盲点
    x, y = float(pt[0]), float(pt[1])
    vw = page.viewport_size or {}
    if vw and not (0 <= x <= vw.get("width", 0) and 0 <= y <= vw.get("height", 0)):
        return None, "", "", None                  # 出视口 → 拒绝
    page.mouse.click(x, y)
    _settle_click(page)
    return None, "L4", "坐标点击 (%s,%s)，conf=%.2f" % (int(x), int(y), conf), None


def _heal_chain(page, action, target, kind):
    """按链序试 L2 → L2.5 → L3S → L4；返回 (loc, level, note, build)。"""
    for fn in (_l2_contains, _l25_structure, _l3s_unique, _l4_point):
        try:
            got, level, note, build = fn(page, action, target, kind)
        except Exception:                          # noqa: BLE001  单层坏了不拖垮整链
            continue
        if level or got is not None:
            return got, level, note, build
    return None, "", "", None
'''
