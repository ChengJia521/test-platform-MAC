"""REQ → 用例双向溯源（功能用例生成）。

需求点从 PRD 文本确定性抽取，不依赖模型：
- 编号条目（1、/（1）/1.）→ `<prefix>-<n>`
- BDD 行（Given/When/Then/And/But）→ `BDD-<Keyword>-<n>`
- 表格行与非空正文行 → `<prefix>-<n>`

正向：需求点 → 覆盖用例数；反向：每条用例 req_id → 需求点原文；
缺口：有需求点无用例 → 【需求点未覆盖】；用例 req_id 不在清单 → 【用例未溯源】。
平台边界（canvas 渲染、前端呈现类等 UI 不可断言项）单独标 boundary：
不计入 covered、不算缺口，覆盖率分母排除（「结构断言+人工复核」口径）。
"""

from __future__ import annotations

import json
import os
import re
from collections import Counter

# 需求点上限：40 会让长文档只抽到前半段（本次改动常在后面），账本不全覆盖分就假。
MAX_POINTS = 120

# 平台边界特征词：只放**通用技术口径**——「什么样的东西 DOM 断言不到」，
# 与具体业务对象无关。哪个业务对象属于这一类是项目事实，写
# `data/projects/<项目>/config/trace_boundary.json`，代码里一个业务词都不留
# （否则换个项目就串味：别人项目里叫同样名字的东西可能是可断言的）。
_BOUNDARY_KWS = (
    "canvas", "overlay", "覆盖层", "动画", "悬浮", "拖拽",
    "视频流", "自动刷新", "实时刷新", "动态刷新", "定时刷新", "定时更新",
    "轮询更新",
)
# 多单元格行（表格行按「 / 」拼接）里，功能点标签是短单元格；
# 边界判定只看短单元格命中——特征词出现在长描述单元格里
# （混合行：呈现类描述+标题区字段捆绑）不算整行边界。
_BOUNDARY_SHORT_CELL = 12


def _row_is_boundary(text: str, kws: list[str]) -> bool:
    cells = [c for c in str(text or "").split(" / ") if c.strip()]
    if len(cells) <= 1:
        return is_boundary(text, kws)
    return any(is_boundary(c, kws) for c in cells
               if len(c.strip()) <= _BOUNDARY_SHORT_CELL)

_BDD_RE = re.compile(r"^(Given|When|Then|And|But)\b\s*[：:]?\s*(.+)$",
                     re.IGNORECASE)
_NUM_RE = re.compile(r"^\s*(?:[（(]?\d+[)）、.]|[-*•])\s*(.+)$")
_TABLE_SEP = re.compile(r"^\s*\|?[\s:|\-]+\|?\s*$")
_HEADING_RE = re.compile(r"^#{1,6}\s")
# 纯图表引用（「【表1】」「【图4】」）与图注（「图2 改版-…」）不是需求点。
_REF_RE = re.compile(r"^【?[表图]\d+】?(?:\s|$)")
# 表头行：所有单元格都是列名停用词（「字段/控件/必填/取值/示例/说明」…）。
_HEADER_WORDS = {"字段", "控件", "必填", "可选", "取值", "示例", "说明", "场景",
                 "描述", "功能点", "功能路径", "ui控件", "ui", "名称", "类型",
                 "单选", "多选", "文本", "文本框", "数字", "数字输入", "下拉",
                 "下拉选择", "上传", "输入框", "树形下拉", "富文本"}

# **不是需求点**的行（只做结构识别，不认业务词）：
#   来源/文档名/版本这类元信息；
#   整行加粗的使用说明（“**这一块只用来理解改动背景…**”）；
#   图注（“图2 改版-…”“上图为…样式”）；
#   分页/导出的模板字段清单（“模板字段：…”）虽然是需求，但已被表格行覆盖。
_META_RE = re.compile(r"^(?:来源|文档|版本|日期|作者|编制|审核|修订|关联需求)"
                      r"\s*[：:]")
_BOLD_ONLY_RE = re.compile(r"^\*\*[^*]{4,}\*\*$")
_CAPTION_RE = re.compile(r"^(?:图|表)\s*\d+|上图为|下图为|如下图所示")


def _is_header_row(cells: list[str]) -> bool:
    toks: list[str] = []
    for c in cells:
        for t in re.sub(r"\s+", "", c).lower().split("/"):
            if t and t not in _HEADER_WORDS:
                return False
            toks.append(t)
    return len(toks) >= 3


def _cell_text(line: str) -> str:
    cells = [c.strip() for c in line.strip().strip("|").split("|")]
    return " / ".join(c for c in cells if c and not _TABLE_SEP.match(c))


def extract_points(text: str, prefix: str = "REQ") -> list[dict]:
    """把 PRD 文本切成需求点；同一文本只保留一次，最多 MAX_POINTS 条。"""
    points: list[dict] = []
    seen: set[str] = set()
    seq = 0
    bdd_seq: Counter[str] = Counter()

    def add(pid: str, body: str) -> None:
        body = " ".join(str(body or "").split())[:160]
        if len(body) < 2 or body in seen:
            return
        seen.add(body)
        points.append({"id": pid, "text": body})

    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line or _HEADING_RE.match(line) or _REF_RE.match(line):
            continue
        # 元信息 / 整行加粗的使用说明 / 图注都不是需求点。前两者尤其致命：
        # 双文档头部的「**这一块只用来理解改动背景…**」会被当成一条需求，
        # 于是「覆盖了 78%」里有一部分在覆盖一句说明书（2026-11-04 实测）。
        if (_META_RE.match(line) or _BOLD_ONLY_RE.match(line)
                or _CAPTION_RE.match(line)):
            continue
        # 纯分隔线（「--」「||」）没有语义，不是需求点。
        if not re.search(r"[0-9A-Za-z\u4e00-\u9fff]", line):
            continue
        m = _BDD_RE.match(line)
        if m:
            kw = m.group(1).capitalize()
            bdd_seq[kw] += 1
            add(f"BDD-{kw}-{bdd_seq[kw]}", m.group(2))
            continue
        if line.startswith("|"):
            if _TABLE_SEP.match(line):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if _is_header_row(cells):
                continue
            body = _cell_text(line)
        else:
            # 短引导行（「查询条件字段：」「"×××"查询条件：」）后面
            # 跟的是表格/列表，本身不含可验证语义，不算需求点。
            core = _NUM_RE.match(line)
            core = core.group(1) if core else line
            if core.endswith("：") and len(core) <= 20:
                continue
            # 非 | 开头的表头行（md 转换后常见：「字段 / UI 控件 / 必填 / …」）。
            if _is_header_row(core.split("/")):
                continue
            body = core
        if len(body) < 2:
            continue
        seq += 1
        add(f"{prefix}-{seq}", body)
        if len(points) >= MAX_POINTS:
            break
    return points


def _grams(text: str) -> set[str]:
    """中文按 2-gram、英文/数字按词，用于需求点与用例的相似度。"""
    s = re.sub(r"\s+", "", str(text or ""))
    out = {s[i:i + 2] for i in range(len(s) - 1)} if len(s) > 1 else {s}
    out.update(re.findall(r"[A-Za-z0-9_]+", str(text or "").lower()))
    return {g for g in out if g}


def load_boundary_kws(project: str = "") -> list[str]:
    """内置通用词 + 平台级 config + 项目级 config 增量合并（不整表替换）。

    配置查找统一走 `project_config.path()`：写成裸相对路径会跟着进程 cwd
    漂移（从 scripts/ 里跑和从仓库根跑读到的是两个文件），这类 bug 只在对
    的环境下才不出现，最难查。
    """
    from core import project_config

    kws = list(_BOUNDARY_KWS)
    seen = {k.lower() for k in kws}
    for proj in dict.fromkeys(("", str(project or ""))):    # 平台级 → 项目级
        extra = project_config.load(proj, "trace_boundary.json") or {}
        for kw in (extra or {}).get("keywords") or []:
            kw = str(kw).strip()
            if kw and kw.lower() not in seen:
                kws.append(kw)
                seen.add(kw.lower())
    return kws


def is_boundary(text: str, kws: list[str] | None = None,
                project: str = "") -> bool:
    """需求点是否为「平台边界/不可断言」项（如前端渲染呈现类）。"""
    if kws is None:
        kws = load_boundary_kws(project)
    norm = re.sub(r"\s+", "", str(text or "")).lower()
    return any(kw.lower() in norm for kw in kws)


def _score(case_text: str, point_text: str) -> float:
    a, b = _grams(case_text), _grams(point_text)
    if not a or not b:
        return 0.0
    return len(a & b) / ((len(a) * len(b)) ** 0.5)


def ensure_req_ids(cases: list[dict], points: list[dict],
                   weak: float = 0.03) -> dict:
    """补齐/纠正 req_id：模型给的合法 id 保留，缺失或非法按文本相似度回填。

    相似度过低不硬配，标 REQ-0（逆向可查、正向不计覆盖）。
    """
    valid = {p["id"] for p in points}
    used: Counter[str] = Counter()
    stats = {"kept": 0, "filled": 0, "unmatched": 0}
    for case in cases:
        rid = str(case.get("req_id", "") or "").strip()
        if rid in valid:
            used[rid] += 1
            stats["kept"] += 1
            continue
        text = "\n".join(str(case.get(k, "")) for k in
                         ("用例标题", "测试步骤", "预期结果", "备注"))
        ranked = sorted(points, key=lambda p: (-_score(text, p["text"]),
                                               used[p["id"]], p["id"]))
        if ranked and _score(text, ranked[0]["text"]) >= weak:
            case["req_id"] = ranked[0]["id"]
            used[ranked[0]["id"]] += 1
            stats["filled"] += 1
        else:
            case["req_id"] = "REQ-0"
            stats["unmatched"] += 1
    return stats


def _row_key(text: str) -> str:
    """表格行需求点的**字段名**（首格），非表格行返回空串。

    为什么单列：表格行是「字段 / 控件 / 必填 / 取值」拼的一整串，字粒度相似度对
    「只写了该字段空值校验」的用例偏低——实测某字段行明明有用例却判未覆盖。
    """
    body = str(text or "")
    if " / " not in body:
        return ""
    first = body.split(" / ", 1)[0].strip()
    if len(first) < 2 or len(first) > 20 or first.lower() in _HEADER_WORDS:
        return ""
    return first


def check(points: list[dict], cases: list[dict], soft: float = 0.10,
          boundary_kws: list[str] | None = None, project: str = "") -> dict:
    """双向溯源：需求点覆盖率 + 未覆盖点 + 未溯源用例。

    soft 软覆盖：需求点没被任何用例的 req_id 指到时，再对**全部用例**的
    标题/步骤/预期做一次语义匹配，只要有任一用例相似度 ≥ soft 就不算缺口
    （2026-10-30 实证：53 条「未覆盖」里 53 条都有相似度 ≥0.10 的对应用例，
    假缺口全部来自 req_id 一对一指派的保守性）。软覆盖点进 soft_covered
    留证据，uncovered 只剩真缺口。

    boundary（2026-10-30 二次修正）：canvas 渲染、前端呈现类等「平台测不到、
    不可断言」项不再被 soft_covered 吞掉虚增覆盖率——先按特征词分类，
    命中即标 boundary（保留证据相似度供人工复核），不计 covered、
    不算缺口，覆盖率分母排除。soft_covered 只保留「语义沾边且可断言」的。
    """
    counts: Counter[str] = Counter(
        str(c.get("req_id", "") or "").strip() for c in cases)
    texts = ["\n".join(str(c.get(k, "")) for k in
                       ("用例标题", "测试步骤", "预期结果", "备注"))
             for c in cases]
    boundary: list[dict] = []
    scoreable: list[dict] = []
    kws = boundary_kws if boundary_kws is not None else load_boundary_kws(project)
    for p in points:
        if _row_is_boundary(p["text"], kws):
            best = max((_score(t, p["text"]) for t in texts), default=0.0)
            boundary.append({"id": p["id"], "text": p["text"],
                             "evidence": round(best, 3)})
        else:
            scoreable.append(p)
    covered = [p for p in scoreable if counts.get(p["id"])]  # 显式 req_id 指派
    uncovered: list[dict] = []
    soft_covered: list[dict] = []
    for p in scoreable:
        if counts.get(p["id"]):
            continue
        key = _row_key(p["text"])
        if key and any(key in t for t in texts):
            # 字段级覆盖：表格行按首格字段名判定（说明见 _row_key）。
            soft_covered.append({"id": p["id"], "text": p["text"],
                                 "evidence": 1.0, "by": "字段名"})
            continue
        best = max((_score(t, p["text"]) for t in texts), default=0.0)
        # soft=0 时不能「best>=0 恒真」——那会把每个点都判成覆盖（实测 soft=0
        # 给出 100% 覆盖，纯属判据写错）。要严格就传 soft=None 只认 req_id。
        if soft and best >= soft:
            soft_covered.append({"id": p["id"], "text": p["text"],
                                 "evidence": round(best, 3)})
        else:
            uncovered.append({"id": p["id"], "text": p["text"]})
    total = len(points)
    denom = len(scoreable)                      # 分母排除平台边界项
    valid = {p["id"] for p in points}
    orphan = [str(c.get("用例标题", ""))[:40] for c in cases
              if str(c.get("req_id", "") or "").strip() not in valid]
    return {
        "total_points": total,
        "boundary_count": len(boundary),
        "boundary": boundary,
        "covered_points": len(covered) + len(soft_covered),
        "coverage": round((len(covered) + len(soft_covered)) / denom, 3)
                    if denom else 1.0,
        "point_case_counts": {p["id"]: counts.get(p["id"], 0) for p in points},
        "uncovered": uncovered,
        "soft_covered": soft_covered,
        "orphan_cases": orphan,
    }
