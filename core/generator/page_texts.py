"""生成侧的「页面实测文案」清单（2026-11-03）。

为什么要有它：用例里最贵的一类预期是「提示什么话」——空值拦截、非法输入、
超长、区间越界、有效查询后的结果区字段名。需求文档基本不写这些，于是模型
一律标【待确认】，用可判定率换来的是一半用例落不了地。

但这些话**平台早就采到了**：`state_probe` 的只读试探在页面上依次做「空提交 /
非法输入 / 超长 / 有效取值」，前后 diff 出新增文案，落在
`data/kb/states/<项目>/<页面>.json`（`core/ui/state_facts.py`）。此前这份事实库
只接进了断言层（生成 UI 脚本时用），**用例生成侧拿不到**，所以只能写【待确认】。
本模块把事实库按关键词整理成模型能直接照抄的短清单。

三条纪律（与 `page_fields` 同）：

1. **没有数据不是错误**——没探过就 `ok=false`，让模型走「按文档写、缺的标待确认」；
2. **体积是硬的**——探针一次能采几十条，整段必须裁到 `MAX_ROWS` / `MAX_CHARS`；
3. **只回答「见过」**——没命中不等于页面上没有这句话（三态），不许据此断言「无提示」。
"""

from __future__ import annotations

from core.ui import state_facts as sf

MAX_ROWS = 12          # 提示条数上限（一轮最多给 12 个触发场景）
MAX_CHARS = 900        # 整段字符上限（≈550 token）
MAX_TEXT = 60          # 单条文案截断，防整段 DOM 转储挤爆预算


def _clip(text: str) -> str:
    s = str(text or "").strip()
    return s if len(s) <= MAX_TEXT else s[:MAX_TEXT] + "…"


def _hit(entry: dict, keyword: str) -> bool:
    """关键词命中：动作、任一文案、页面路径，任一处出现即可。"""
    key = str(keyword or "").strip()
    if not key:
        return True
    if key in str(entry.get("action") or "") or key in str(entry.get("page") or ""):
        return True
    return any(key in t for t in entry.get("added") or [])


def _noise_by_repeat(project: str) -> set[str]:
    """在**多数试探里都出现**的文案 = 页面背景，不是某次动作的反馈。

    真机 2026-11-03：页签里每次提交都「新增」了一整块上传区文案（下载模板/导入规则/
    拖拽上传），因为它们是在第一次 diff 之后才渲染的，之后每轮都算「新出现」。
    真正的校验文案是**绑定在某一次触发**上的（「单次查询时段不能超过7天」只跟越界那次走），
    所以按「出现频次」区分：同一页里出现 ≥2 次且占该页试探半数以上 → 判为背景，剔掉。
    """
    pages: dict[str, list[dict]] = {}
    for e in sf.catalog(project):
        pages.setdefault(e.get("page") or "", []).append(e)
    noise: set[str] = set()
    for entries in pages.values():
        if len(entries) < 2:
            continue                       # 只有一条试探时无从比较，全部保留
        cnt: dict[str, int] = {}
        for e in entries:
            for t in set(e.get("added") or []):
                cnt[t] = cnt.get(t, 0) + 1
        noise |= {t for t, n in cnt.items() if n >= 2 and n * 2 >= len(entries)}
    return noise


def _rows(project: str, keyword: str) -> list[dict]:
    """事实库 → 候选行，命中的关键词越靠前越优先（同分保持原顺序）。"""
    noise = _noise_by_repeat(project)
    out: list[dict] = []
    for e in sf.catalog(project):
        if not _hit(e, keyword):
            continue
        # `msgs` = 探针在「校验反馈载体」（toast/字段红字）里定向采到的文案，
        # 优先于整页 diff 的 `added`（噪声大）。旧证据库没有 msgs 键 → 照旧用 added。
        src = [t for t in (e.get("msgs") or []) if sf.keep(t)]
        if not src:
            src = [t for t in (e.get("added") or []) if sf.keep(t) and t not in noise]
        texts = [_clip(t) for t in src]
        if not texts:
            continue
        out.append({"page": e.get("page") or "", "action": e.get("action") or "",
                    "probe": e.get("probe") or "", "texts": texts,
                    "shot": e.get("shot") or "",
                    "score": 1 if keyword and keyword in " ".join(texts) else 0})
    out.sort(key=lambda r: -r["score"])
    return out


def _dedupe(rows: list[dict]) -> list[dict]:
    """同一句文案在多个探针里各记一次时，**呈现层**只留第一次（首条胜出）。

    背景文案（导入规则/下载模板）会在多个试探里被记成「新出现」，`_noise_by_repeat`
    按「出现次数 ≥ 探针数半数」判背景；证据库补料后探针变多，这条判据会失效，
    同一句就被当成多条不同反馈塞进清单、挤掉真正的校验提示（实测 833 字里
    36 条引号文案只有 9 条是不同的）。

    只在 `summary()` 的呈现层去重：`rows()`（`fact_fill` 用）、`known_texts()`
    与 `_index` 里的事实一条不删，`drop_ungrounded` 的出处判定完全不变。
    """
    seen: set[str] = set()
    out: list[dict] = []
    for r in rows:
        texts = []
        for t in r.get("texts") or []:
            if t in seen:
                continue
            seen.add(t)
            texts.append(t)
        if texts:
            out.append(dict(r, texts=texts))
    return out


def _cap(rows: list[dict]) -> tuple[list[dict], int]:
    """按行数与字符数裁剪；返回（保留行, 丢弃行数）。"""
    kept: list[dict] = []
    used = 0
    for r in rows:
        cost = len(r["action"]) + sum(len(t) for t in r["texts"]) + 12
        if len(kept) >= MAX_ROWS or used + cost > MAX_CHARS:
            return kept, len(rows) - len(kept)
        kept.append(r)
        used += cost
    return kept, 0


def _render(rows: list[dict]) -> str:
    """多页面带页头分组，单页面平铺——与 `page_fields` 保持同一种读法。"""
    pages = {r["page"] for r in rows}
    lines: list[str] = []
    current = None
    for r in rows:
        if len(pages) > 1 and r["page"] != current:
            current = r["page"]
            lines.append(f"【{current}】")
        quoted = "".join(f"「{t}」" for t in r["texts"])
        lines.append(f"- {r['action'] or r['probe']}：{quoted}")
    return "\n".join(lines)


def placeholders(project: str) -> dict[str, str]:
    """页面上**只作为输入框占位提示**出现的文案 → 它所属控件的名字。

    为什么单列（2026-11-06）：`known_texts` 是探针 diff 到的字符串一锅端，里面
    混着 placeholder。于是模型写「页面提示「请输入××」」时，证据库说"有出处"
    就放行了——可页面上永远不会**提示**这句话，它只是输入框空着时显示的那行灰字。
    真机跑 `to_contain_text` 必假失败，而用例看着还挺合理。

    判据：文案在映射表里当过 `placeholder`，且没在任何**非输入类**控件上当过
    name（那就是真文本了）。只认项目事实，不认业务词。
    """
    proj = sf.safe_project(project)
    if not proj:
        return {}
    try:
        from core.ui import selector_map as sm
        table, _metas = sm.load_project(proj)
    except Exception:                        # noqa: BLE001  无映射表不影响主流程
        return {}
    ph: dict[str, str] = {}
    real_text: set[str] = set()
    for key, raw in sm.entries_of(table).items():
        ent = sm.clean_entry(raw) if isinstance(raw, dict) else {}
        tag = str(ent.get("tag") or "").lower()
        box = str(ent.get("placeholder") or "").strip()
        if box:
            ph.setdefault(box, str(key))
        # 「真文本」按条目的 name 判（key 是去重后的键名，可能被加了后缀），
        # 非输入类控件说明这串字在页面上是**显示出来的**，不只是灰字提示。
        nm = str(ent.get("name") or key or "").strip()
        if nm and tag not in ("input", "textarea", "select"):
            real_text.add(nm)
    return {k: v for k, v in ph.items() if k not in real_text}


def known_texts(project: str) -> list[str]:
    """探针实测过的文案全集（已去背景噪声）。

    用途：`pending_confirm.scan` 判「引号里这句提示语是不是编的」时，先看它
    有没有在页面上真的出现过。真机 2026-11-04 实证：UI-008 预期里的
    「请输入5-10000内的正整数」**就是探针采到的原文**，却因为 PRD 没写而被报成
    「缺文案」，澄清清单里多出一条「文案：请输入5-10000内的正整数」——产品看了
    只会反问「这不是已经有了吗」。证据在库里，就不该再问一遍。
    """
    proj = sf.safe_project(project)
    if not proj:
        return []
    noise = _noise_by_repeat(proj)
    out: list[str] = []
    for e in sf.catalog(proj):
        for t in e.get("added") or []:
            if sf.keep(t) and t not in noise and t not in out:
                out.append(t)
    return out


def rows(project: str, keyword: str = "") -> list[dict]:
    """同层收尾（`fact_fill`）用的原始行：动作 + 文案，不做体积裁剪。"""
    proj = sf.safe_project(project)
    return _rows(proj, keyword) if proj else []


def summary(project: str, keyword: str = "") -> dict:
    """给工具层用的完整结果：清单文本 + 统计 + 降级说明。"""
    proj = sf.safe_project(project)
    base = {"ok": False, "project": proj, "keyword": str(keyword or ""),
            "count": 0, "chars": 0, "text": "", "items": [], "dropped": 0}
    if not proj:
        base["hint"] = "未登记项目，无法查页面文案；按需求文档原文写。"
        return base

    rows = _dedupe(_rows(proj, keyword))
    if not rows:
        stat = sf.summary(proj)
        base["hint"] = (
            f"本项目已采 {stat['texts']} 条页面文案，但没有与「{keyword}」相关的一条。"
            "**没采到不等于页面没有这句话**——按需求原文写；页面是否拦截需实机确认的，"
            "仍按【待确认】占位。" if stat["texts"] else
            "本项目还没做过页面状态试探；按需求文档原文写，文档没写的文案标【待确认】。")
        return base

    kept, dropped = _cap(rows)
    text = _render(kept)
    note = ""
    if dropped:
        note = f"（另有 {dropped} 条同类文案超出体积上限未列出，可加关键词缩小范围）"
    base.update({
        "ok": True, "count": len(kept), "chars": len(text),
        "text": text, "items": kept, "dropped": dropped, "note": note,
        "hint": ("以上是页面**实测出现过**的文案（触发条件写在冒号前）。"
                 "写预期时直接照抄引号里的原文，**不要再标【待确认】**；"
                 "引号里没有、需求也没写的，才用【待确认】占位。"),
    })
    return base
