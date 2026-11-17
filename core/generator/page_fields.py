"""页面侦察结果 → 生成用例时可用的「字段事实清单」。

定位：生成侧的**可选增强**。侦察过的项目能拿到真实字段名 / 控件类型 / 必填 /
占位符里的规格提示；没侦察过的项目返回空，生成流程一步不改——通用性靠
「有则用、无则退」保证，不靠任何项目名或业务词。

只输出**表单字段类**元素（输入框 / 下拉 / 日期 / 勾选 / 文件）。按钮、页签、
菜单、分页、图标一律不输出：那些是步骤的操作对象，不是字段规格的来源，
混进来只会让模型把别的页面的按钮当字段写。

数据源：`data/kb/selectors/<项目>/<页面>.json`（`core/ui/selector_map` 的存储
格式）。体积约束是硬的：单页 ≤ `MAX_ROWS` 条、整段 ≤ `MAX_CHARS` 字符——
侦察表动辄 60+ 条目，不裁剪会挤占提示词预算。
"""

from __future__ import annotations

import re

from core.ui import selector_map as sm

# 表单类 role → 给人看的中文类型（recon 抓的是 ARIA role，模型读英文会当噪声）
FIELD_ROLES = {
    "textbox": "文本",
    "searchbox": "搜索框",
    "textarea": "多行文本",
    "combobox": "日期/下拉",
    "select": "下拉",
    "select-container": "下拉",
    "listbox": "下拉",
    "checkbox": "勾选",
    "radio": "单选",
    "spinbutton": "数字",
    "file": "文件",
}

# 分页控件被 recon 当成了下拉/文本抓进来（`20条/页`、`页`、`共 13 条`）。
# 这是通用分页结构不是字段，混进字段清单会让模型写出「对 20条/页 输入非法值」。
_PAGER = re.compile(r"^(?:\d+\s*条/页|[上下首末]?页|上一页|下一页|共\s*\d+\s*[条项]?)$")

# 占位符里的「请输入/请选择」是提示语不是字段名，剥掉才不至于把字段叫「请输入用户名」
_STRIP = ("请输入", "请选择", "请填写", "输入", "选择", "搜索", "查询")

# 弹窗规则表里的控件类型 → 给人看的中文（与 FIELD_ROLES 同一套说法）
KIND_CN = {
    "text": "文本", "textarea": "多行文本", "number": "数字",
    "select": "下拉", "picker": "弹层选值", "upload": "文件",
    "radio": "单选", "checkbox": "勾选", "switch": "开关",
    "tags": "标签", "unknown": "复合控件",
}

MAX_ROWS = 40          # 单页字段条数上限
MAX_CHARS = 1500       # 整段字符上限（≈900 token，占一次输入的 3% 以内）


def _strip(text: str) -> str:
    """「*请输入用户名」→「用户名」：去必填星号 + 剥提示语前缀。"""
    s = str(text or "").strip().lstrip("*＊").strip()
    for p in _STRIP:
        if s.startswith(p):
            s = s[len(p):].strip(" ：:，,。")
            break
    return s


def _required(*vals) -> bool:
    """必填信号来自界面：星号在 label/name/key 上，或者 recon 记了 required 属性。"""
    for v in vals:
        s = str(v or "").strip()
        if s.startswith(("*", "＊")) or s in ("1", "true", "True"):
            return True
    return False


def _num(v):
    """recon 存的约束是字符串；非数字（空/`any`）一律当没采到。"""
    try:
        return int(float(str(v).strip()))
    except (TypeError, ValueError):
        return None


def _spec(row: dict, entry: dict) -> None:
    """把侦察条目上采到的 `maxlength` / `min`+`max` 灌进字段行。

    这两条是生成侧最缺的规格：PRD 常只写「不超过 N 字」或干脆不写，而真机
    DOM 里有。不读它们，模型只能落「长度上限待真机确认」这类待确认占位符。
    只在两端都有时才记范围——单边 min 或 max 常见于分页/序号控件，写出去会
    让模型编「必须 ≥1」这种不存在的规则。
    """
    ml = _num(entry.get("maxlength"))
    if ml and ml > 0:
        row["maxlen"] = ml
    lo, hi = _num(entry.get("min")), _num(entry.get("max"))
    if lo is not None and hi is not None and lo < hi:
        row["range"] = (lo, hi)


def _hint(name: str, placeholder) -> str:
    """占位符只有在**说了名字以外的信息**时才算规格提示。

    「请输入用户名」→ 与字段名重复，丢掉；
    「请输入5-10000内的正整数」→ 给了区间，留下（这是 PRD 常漏、页面写了的边界）。
    """
    ph = str(placeholder or "").strip()
    if not ph:
        return ""
    body = ph
    for p in _STRIP:
        if body.startswith(p):
            body = body[len(p):].strip(" ：:，,。")
            break
    if not body or body == name or body in name:
        return ""
    return ph


def _fields_of(table: dict) -> list[dict]:
    """一张侦察表 → 字段行（按 DOM 顺序，同名同上下文只留一条）。"""
    rows: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for key, entry in (table or {}).items():
        if not isinstance(entry, dict):
            continue
        role = str(entry.get("role") or "").strip().lower()
        kind = FIELD_ROLES.get(role)
        if not kind:
            continue          # 按钮/页签/菜单/分页：不是字段
        raw_name = str(entry.get("name") or "") or sm.base_key(key)
        label = str(entry.get("label") or "")
        # 有真 label 就只去星号——「查询时段」的「查询」是字段名的一部分，不是提示语；
        # 没 label 时 name 多半是 recon 拿 placeholder 兜的（「请输入用户名」），才剥前缀。
        name = label.strip().lstrip("*＊").strip() or _strip(raw_name)
        if not name or _PAGER.match(name):
            continue
        ctx = str(entry.get("context") or "").strip()
        sig = (name, ctx)
        if sig in seen:
            continue
        seen.add(sig)
        row = {"name": name, "kind": kind,
               "required": _required(label, raw_name, key, entry.get("required"))}
        _spec(row, entry)
        hint = _hint(name, entry.get("placeholder"))
        if hint:
            row["hint"] = hint
        if ctx:
            row["context"] = ctx
        rows.append(row)
    return rows


def _fill_spec(row: dict, f: dict) -> None:
    """把一条弹窗字段规则灌进行（控件类型/必填/长度/选项/上传）。"""
    if f.get("type") in KIND_CN:
        row["kind"] = KIND_CN[f["type"]]           # 以弹窗实际控件为准
    if f.get("required"):
        row["required"] = True
    if f.get("maxlength"):
        row["maxlen"] = int(f["maxlength"])
    if f.get("options"):
        row["options"] = [str(o) for o in f["options"][:6]]
    up = f.get("upload") or {}
    if up.get("size_mb") or up.get("formats"):
        row["upload"] = up


def _merge(fields: list[dict], rules: list[dict]) -> None:
    """把弹窗字段并进字段清单（就地改）。

    为什么必须「并进来」而不只是补规格：侦察元素表只抓列表页上**常驻**的
    查询条件，弹窗字段是按需渲染的（v-if），元素表里根本没有——清单里少了
    一半字段，模型就只能照需求文档猜长度、猜选项。弹窗规则表正好补这一半，
    并用弹窗标题当上下文，避免模型把弹窗字段当查询条件写进步骤。
    """
    have = {str(r.get("name") or ""): r for r in fields}
    for d in rules or []:
        title = str(d.get("title") or "").strip()
        for f in d.get("fields") or []:
            name = str(f.get("name") or "").strip()
            if not name:
                continue
            row = have.get(name)
            if row is None:                        # 清单里没有 → 新增一行
                row = {"name": name, "kind": KIND_CN.get(str(f.get("type")), "文本")}
                fields.append(row)
                have[name] = row
            _fill_spec(row, f)
            if title and not row.get("context"):
                row["context"] = title[:12]        # 弹窗标题即字段归属，别只给个名字


def _rules_of(project: str, path: str) -> list[dict]:
    from core.ui import dialog_fields
    try:
        return dialog_fields.load_rules(project, path)
    except Exception:                          # noqa: BLE001  没采过就是空，不打断生成
        return []


def _aliases(item: dict) -> list[str]:
    """这一页在界面上叫什么：侦察表里 href 指回本页的菜单名（含自指）。

    名字与路径的对应关系是**页面自己写的**，不靠任何项目词表：菜单项
    `{name: 社会主体管理, href: /system/socialSubject}` 直接把两者绑在一起。
    模型问的是「社会主体管理」，用户从 PRD 抄的也是这个名字，路径只是实现细节。
    """
    from core.ui.recon_entries import href_path

    path = str((item.get("meta") or {}).get("page") or item.get("page") or "")
    out: list[str] = []
    for name, entry in (item.get("table") or {}).items():
        href = str(entry.get("href") or "") if isinstance(entry, dict) else ""
        if not href or href_path(href).rstrip("/") != path.rstrip("/"):
            continue
        label = str(name).split("@")[0].strip()   # 「个人中心@面板」只取菜单名
        if label and label not in out:
            out.append(label)
    return out


def _page_rows(project: str) -> list[dict]:
    """本项目所有**有表单字段**的已侦察页面。"""
    out: list[dict] = []
    for item in sm.pages(str(project or "")):
        meta = item.get("meta") or {}
        fields = _fields_of(item.get("table") or {})
        if not fields:
            continue
        _merge(fields, _rules_of(str(project or ""), str(item.get("page") or "")))
        out.append({
            "page": str(item.get("page") or ""),
            "names": _aliases(item),
            "fields": fields,
            "contexts": [str(g.get("label") or "") for g in (meta.get("groups") or [])
                         if isinstance(g, dict) and g.get("label")],
            "recon_at": str(meta.get("recon_at") or ""),
            "expired": sm.is_expired(meta) if meta else False,
            "age_days": round(sm.age_days(meta), 1) if meta else None,
        })
    return out


def _match(pages: list[dict], page: str) -> list[tuple[dict, set[str] | None]]:
    """→ [(页面, 上下文过滤 | None)]；None 表示整页都要。

    先按页面路径匹配，再退到页签/面板名：命中页签时只给该页签下的字段
    （含不带上下文的公共字段），否则模型会把别的 tab 的字段写进当前用例。
    """
    want = str(page or "").strip().lower()
    if not want:
        return [(p, None) for p in pages]
    out: list[tuple[dict, set[str] | None]] = [
        (p, None) for p in pages if want in p["page"].lower()]
    if out:                                      # 路径直接命中就不再往下猜
        return out
    # 中文页名/菜单名命中整页：模型和 PRD 用的都是这个名字，路径是侦察的内部表示。
    out = [(p, None) for p in pages
           if any(want in str(n).lower() for n in p.get("names") or ())]
    if out:
        return out
    for p in pages:
        exact = {c for c in p["contexts"] if c.lower() == want}
        if exact:
            out.append((p, exact))
            continue
        hit = {c for c in p["contexts"] if want in c.lower()}
        if hit:
            out.append((p, hit))
    return out


def render(rows: list[dict]) -> str:
    """字段行 → 单行文本：`名称 | 类型 | 必填 | 提示:规格 | @上下文`。"""
    lines = []
    for r in rows:
        parts = [str(r.get("name") or ""), str(r.get("kind") or "")]
        if r.get("required"):
            parts.append("必填")
        if r.get("maxlen"):
            parts.append("长度≤%d" % r["maxlen"])
        if r.get("range"):
            parts.append("取值范围%d~%d" % tuple(r["range"]))
        if r.get("options"):
            parts.append("可选:" + "/".join(str(o) for o in r["options"]))
        up = r.get("upload") or {}
        if up:
            bits = []
            if up.get("size_mb"):
                bits.append("≤%sMB" % up["size_mb"])
            if up.get("formats"):
                bits.append("/".join(str(x) for x in up["formats"]))
            if bits:
                parts.append("上传" + " ".join(bits))
        if r.get("hint"):
            parts.append("提示:" + str(r["hint"]))
        if r.get("context"):
            parts.append("@" + str(r["context"]))
        lines.append(" | ".join(p for p in parts if p))
    return "\n".join(lines)


def _cap(rows: list[dict]) -> tuple[list[dict], int]:
    """按条数与字符双预算截断，返回 (保留行, 丢弃条数)。"""
    kept: list[dict] = []
    used = 0
    for r in rows:
        cost = len(render([r])) + 1
        if len(kept) >= MAX_ROWS or used + cost > MAX_CHARS:
            return kept, len(rows) - len(kept)
        kept.append(r)
        used += cost
    return kept, 0


def summary(project: str, page: str = "") -> dict:
    """给工具层用的完整结果：文本清单 + 统计 + 降级说明。

    没数据不是错误，是「这个项目还没侦察过」——返回 ok=false 让模型走原路径，
    绝不抛异常打断生成。
    """
    proj = str(project or "").strip()
    if not proj:
        return {"ok": False, "project": "", "pages": [], "count": 0,
                "text": "", "chars": 0, "hint": "未指定项目名，按需求文档原文写字段名。"}
    all_pages = _page_rows(proj)
    if not all_pages:
        return {"ok": False, "project": proj, "pages": [], "count": 0,
                "text": "", "chars": 0,
                "hint": "本项目没有页面侦察数据：按需求文档原文写字段名，"
                        "文档没写的规格标【待确认】，不要编造。"}
    hits = _match(all_pages, page)
    if not hits:
        return {"ok": False, "project": proj, "pages": [],
                "available": [p["page"] for p in all_pages],
                "count": 0, "text": "", "chars": 0,
                "hint": f"没有匹配「{page}」的已侦察页面，"
                        f"可用页面：{'、'.join(p['page'] for p in all_pages)}"}
    # 多页面时**必须带页头分组**：平铺出去，模型分不清哪条属于哪个页面，
    # 会把这个页面的字段写进另一个模块的用例（实测风险，不是理论问题）。
    tagged: list[dict] = []
    for p, ctxs in hits:
        rows = (p["fields"] if ctxs is None else
                [f for f in p["fields"]
                 if not f.get("context") or f["context"] in ctxs])
        tagged.extend(dict(r, _page=p["page"]) for r in rows)
    kept, dropped = _cap(tagged)
    order = list(dict.fromkeys(r["_page"] for r in kept))
    if len(order) > 1:
        text = "\n".join(f"【{pg}】\n" + render([r for r in kept if r["_page"] == pg])
                         for pg in order)
    else:
        text = render(kept)
    picked = [p for p, _ in hits]
    expired = [p for p in picked if p.get("expired")]
    note = ""
    if expired:
        days = max((p.get("age_days") or 0) for p in expired)
        note = f"侦察数据已过期（约 {days} 天前采集），字段可能已改版，仅作参考。"
    out = {"ok": True, "project": proj, "page": str(page or ""),
           "pages": [p["page"] for p in picked],
           "contexts": sorted({c for p, ctxs in hits
                               for c in p["contexts"]
                               if ctxs is None or c in ctxs}),
           "count": len(kept), "chars": len(text), "text": text,
           "note": note,
           "hint": "字段名、必填、规格照此写；与需求文档冲突时以文档为准并在备注"
                   "标【待确认】；这里没有的字段按文档写，缺规格标【待确认】。"}
    if len(order) > 1:
        out["hint"] += ("以上含多个页面，**只用与本模块页面名一致的那段**，"
                        "其余页面不要混用；传 page 参数可以只要其中一页。")
    if dropped:
        out["dropped"] = dropped
        out["hint"] += f"（另有 {dropped} 条超出体积上限未列出）"
    return out
