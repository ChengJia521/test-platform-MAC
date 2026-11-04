"""断言证据推断：这条断言凭什么可以这么写。

为什么需要：`registry_schema.validate_assertions` 把「断言必须有页面证据」落成了
机械校验——`det`/`llm` 级条目必须带 `evidence` 字段。但 `Cache.put()` 从来没写
过它，于是历史缓存里一片空：断言能跑，却答不出「真值从哪来」。换项目时最致命的
不是断言写错，而是没人知道它当时凭什么算对。

四档证据（按强度降序，取 code 里**最强**的一项作代表）：

1. `snapshot#<文件名>#<字面量>`——文本字面量在侦察快照里命中（最强：页面确实有这行字）；
   `snapshot_after#…` 是同一档的另一种来源：探针点完查询之后存的 DOM
   （`state_snapshot`），结果区列名/统计只在这一份里出现；
2. `probe#<字面量>`——静态快照没有、只读探针采到过（动作后才渲染的文案）；
3. `field_map#<控件名>`——控件名在侦察映射表里（控件存在，值真值以用例为准）；
4. `field_map_miss#<控件名>`——控件名连映射表都没进，运行时靠语义降级链定位
   （降级链能成立，但这个名字没被侦察证实过——换项目时最该先复核的一档）；
5. `structural#<定位器>`——纯结构断言（URL/数量/可见性），本就没有文案真值。

全推不出才返回空串：宁可留空，也不编一个看起来像证据的字符串。
"""

from __future__ import annotations

import functools
import glob
import json
import os
import re

from core.ui import state_snapshot as _snap

# core/ui/assertion_evidence_infer.py → 上三级 = test-platform 根
_ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "data", "kb")

# 断言代码里「需要证据」的两类元素：控件名、文本字面量。裸 locator 只算结构。
_FIELD_RE = re.compile(r'_field\(page,\s*["\']([^"\']+)["\']')
_TEXT_RE = re.compile(r'(?:get_by_text|to_contain_text)\(\s*["\']([^"\']+)["\']')
_LOC_RE = re.compile(r'locator\(\s*["\']([^"\']+)["\']')


def _safe(name: str) -> str:
    return re.sub(r"[\\/:*?\"<>|]", "-", str(name or "").strip()) or "未命名"


@functools.lru_cache(maxsize=64)
def _map_names(project: str) -> frozenset:
    """该项目所有侦察映射表的元素名（键即控件 label/tab/按钮名）。"""
    out: set[str] = set()
    for p in glob.glob(os.path.join(_ROOT, "selectors", _safe(project), "*.json")):
        try:
            with open(p, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception:                   # noqa: BLE001  坏文件跳过，不炸回填
            continue
        if isinstance(data, dict):
            out |= {str(k) for k in data if not str(k).startswith("_")}
    return frozenset(out)


def _norm(name: str) -> str:
    """控件名归一化：全半角括号/冒号统一、空白去掉。

    真机存量里同一个控件在用例侧写「阈值（分钟）」、侦察侧存「阈值(分钟)」，
    精确比对会判成「控件名未进映射表」——实际是同一个控件，只是括号全半角不同。
    """
    s = str(name or "")
    for a, b in (("（", "("), ("）", ")"), ("：", ":"), ("　", " ")):
        s = s.replace(a, b)
    return re.sub(r"\s+", "", s)


@functools.lru_cache(maxsize=64)
def _map_norm(project: str) -> dict:
    """归一化名 → 原始键（映射表元素的另一种索引）。"""
    return {_norm(k): str(k) for k in _map_names(project)}


def match_field(name: str, project: str = "") -> tuple[str, str]:
    """控件名 → (档位, 证据串)。档位：exact / partial / miss。

    近似匹配只看「互相包含」（拼合名/带限定的同名控件），不做编辑距离——
    距离匹配会把「开始时间」和「结束时间」这种一字之差的**不同**控件认成同一个，
    那等于给错断言盖合格章。短于 3 字的名字不参与包含匹配，否则「时间」会命中一片。
    """
    if not str(name or "").strip():
        return "miss", ""
    if name in _map_names(project):
        return "exact", "field_map#%s" % name
    norm = _norm(name)
    for nk, raw in _map_norm(project).items():
        if nk == norm:
            return "exact", "field_map#%s" % raw
    if len(norm) >= 3:
        for nk, raw in _map_norm(project).items():
            if norm in nk or (len(nk) >= 3 and nk in norm):
                return "partial", "field_map_partial#%s→%s" % (name, raw)
    return "miss", ""


@functools.lru_cache(maxsize=64)
def _snap_files(project: str) -> tuple:
    """该项目全部快照的 (文件名, 文本)，读一次缓存住。

    不缓存的话，一条断言每遇到一个字面量就要把十几个快照文件重读一遍——
    98 条用例几百条断言，光这一步就能把生成拖慢几分钟。
    """
    out = []
    pat = os.path.join(_ROOT, "selectors", _safe(project), "*.html")
    for p in sorted(glob.glob(pat)):
        try:
            with open(p, encoding="utf-8", errors="ignore") as fh:
                out.append((os.path.basename(p), fh.read()))
        except OSError:
            continue
    return tuple(out)


def _snap_owner(lit: str, project: str) -> str:
    """字面量命中的是哪个快照文件（可追溯到具体页面，而不是「某处有」）。"""
    if not str(project or "").strip():
        return ""
    want = str(lit or "").strip()
    if not want:
        return ""
    for name, text in _snap_files(project):
        if want in text:
            return name
    return ""


def _probe_has(lit: str, project: str) -> bool:
    try:
        from core.ui import state_facts as _sf
        return bool(_sf.has(lit, project))
    except Exception:                       # noqa: BLE001  没有探针数据就当没采到
        return False


def infer(code: str, project: str = "") -> str:
    """给一条断言代码推证据串；推不出返回空串（调用方保留空，别填占位文案）。"""
    src = str(code or "")
    if not src.strip():
        return ""
    fields = [f for f in _FIELD_RE.findall(src) if f.strip()]
    texts = [t for t in _TEXT_RE.findall(src) if t.strip()]

    for lit in texts:
        owner = _snap_owner(lit, project)
        if owner:
            # 动作后快照要标出来：结果区文案与静态页文案的可信度不等价，
            # 复核时得知道「这句字是查询之后才在页面上的」。
            kind = "snapshot_after" if _snap.is_after(owner) else "snapshot"
            return "%s#%s#%s" % (kind, owner, lit)
    for lit in texts:
        if _probe_has(lit, project):
            return "probe#%s" % lit

    names = [(f, match_field(f, project)) for f in fields]
    for _f, (tier, ev) in names:
        if tier == "exact":
            return ev
    for _f, (tier, ev) in names:
        if tier == "partial":
            return ev
    if texts:
        # 断的是页面文案，却连快照和探针都没见过这个字——最该人工复核的一档，
        # 不能记成 structural（那会让人以为是「本来就没有文案真值」的结构断言）。
        return "text_unverified#%s" % texts[0]
    if fields:
        return "field_map_miss#%s" % fields[0]

    locs = _LOC_RE.findall(src)
    rest = re.sub(r'(?:get_by_text|to_contain_text)\(\s*["\'][^"\']*["\']', "", src)
    tail = locs[0] if locs else re.sub(r"\s+", " ", rest.strip())[:48]
    return "structural#%s" % (tail or "expect")


def fill_row(row: dict, project: str = "") -> str:
    """给缓存条目补 evidence（已有就不动）；返回补上的值，补不出返回空串。"""
    if not isinstance(row, dict):
        return ""
    if str(row.get("evidence") or "").strip():
        return ""
    got = infer(str(row.get("code") or ""), project)
    if got:
        row["evidence"] = got
    return got


def grade(evidence: str) -> str:
    """证据分档：strong / medium / partial / weak / note / none。

    兼容历史格式（`probe_stage7.json#validation.empty_plate.body`）：老条目按「探针
    文件名 + #定位串」写的，本质是探针证据，不能因为前缀不同就判成「无证据」。

    另外老条目里混着一整段**人工说明**（「run 1029 快照：点按钮后弹窗标题是 X，
    不是 Y，收窄到容器」）——那是留给人看的判断依据，诚实但机器核不了，单列
    一档 note，不能算进 medium 充数。
    """
    ev = str(evidence or "").strip()
    if not ev:
        return "none"
    if ev.startswith(("snapshot#", "snapshot_after#", "probe#")) or "probe" in ev.lower() \
            or ".html" in ev or ".png" in ev.lower() \
            or ev.startswith(("data/", "runs/", "./data/")):
        return "strong"
    if ev.startswith("field_map#"):
        return "medium"
    if ev.startswith("field_map_partial#"):
        return "partial"
    if ev.startswith(("field_map_miss#", "structural#", "text_unverified#")):
        return "weak"
    return "note"
