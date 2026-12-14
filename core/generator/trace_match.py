# -*- coding: utf-8 -*-
"""需求点与用例的相似度、平台边界项、边界词加载（从 traceability 拆出，2026-12-09）。

三块都是 traceability 判覆盖的**口径层**：怎么算像、哪些点算不可断言、边界词
从哪来。抽出来是为了让 traceability 只留「需求点怎么抽、覆盖怎么算」，
单文件 400 行红线不被新口径挤爆。

哪些词算边界属于**项目事实**（哪个业务对象 DOM 断言不到），平台级放 config、
项目级再增量合并；本文件只留「平台默认词 + 两级配置合并」的读取逻辑。
"""

from __future__ import annotations

import re

# 需求点上限相关常量不在这里：见 traceability.MAX_POINTS。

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


def _grams(text: str) -> set[str]:
    """中文按 2-gram、英文/数字按词，用于需求点与用例的相似度。"""
    s = re.sub(r"\s+", "", str(text or ""))
    out = {s[i:i + 2] for i in range(len(s) - 1)} if len(s) > 1 else {s}
    out.update(re.findall(r"[A-Za-z0-9_]+", str(text or "").lower()))
    return {g for g in out if g}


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
# 结构行：用「 / 」拼起来的表头、权限矩阵、复选框矩阵。这类行是表格骨架，
# 不是需求点——算进分母会虚高覆盖率分母（2026-12-01 实测未覆盖 160 条里
# 34 条是这种行：表头「场景 / 触发条件 / 系统处理 / 用户提示」、权限矩阵
# 「仓库解绑 / √ / — / —」）。判据只看形状：≥3 段、每段 ≤10 字、无句读。
_STRUCT_CELLS = {"√", "✓", "✔", "×", "✗", "—", "-", "－", "*", "是", "否",
                 "必填", "可选", "系统", "文本", "数值", "日期", "文件",
                 "图片", "枚举", "id", "无", "有"}
# 表头列名里常见的词根：整行 ≥2 段命中就当结构行（不按项目词表判）。
_HEADER_HINTS = ("场景", "触发", "预期", "步骤", "说明", "备注", "描述",
                 "字段", "必填", "取值", "操作")
_TABLE_SEP = re.compile(r"^\s*\|?[\s:|\-]+\|?\s*$")
_HEADING_RE = re.compile(r"^#{1,6}\s")
# 纯图表引用（「【表1】」「【图4】」）与图注（「图2 改版-…」）不是需求点。
# 图注/表注：`【表2】修订记录` 这种标题也一并拦（带尾注的旧写法会漏）。
_REF_RE = re.compile(r"^【[表图]\d+】|^[表图]\d+(?:\s|$)")
# 表头行：所有单元格都是列名停用词（「字段/控件/必填/取值/示例/说明」…）。
_HEADER_WORDS = {"字段", "控件", "必填", "可选", "取值", "示例", "说明", "场景",
                 "描述", "功能点", "功能路径", "ui控件", "ui", "名称", "类型",
                 "单选", "多选", "文本", "文本框", "数字", "数字输入", "下拉",
                 "下拉选择", "上传", "输入框", "树形下拉", "富文本"}

# **不是需求点**的行：元信息、整行加粗说明书、图注、模板字段清单
# （只做结构识别，不认业务词；整行短元信息标签另见 doc_meta.is_meta）。
_META_RE = re.compile(r"^(?:来源|文档|版本|日期|作者|编制|审核|修订|关联需求)"
                      r"\s*[：:]")
_BOLD_ONLY_RE = re.compile(r"^\*\*[^*]{4,}\*\*$")
_CAPTION_RE = re.compile(r"^(?:图|表)\s*\d+|上图为|下图为|如下图所示")
# 页面说明里的元字段行（「所属功能：部门管理」「前置条件：…」「触发方式（入口）：…」）
# 是章节骨架，不是可测需求；它们的内容由该章的功能用例整体覆盖。
_META_FIELD_RE = re.compile(r"^(?:所属功能|前置条件|触发方式|入口|操作者|涉及角色)"
                            r"\s*[（(]?[^：:]{0,12}[）)]?\s*[：:]")
# 「补充要求：正向/异常/边界三类都要覆盖」这类是**对测试方法的要求**，不是被测
# 功能点：它要求的是「三类都要写」，没有任何页面行为可映射，留在分母里就永远是
# 「未覆盖」——实测按整章生成时，可交付判定因它一条被判成「有条件交付」。
_METHOD_REQ_RE = re.compile(r"^(?:补充要求|测试要求|覆盖要求|编写要求)\s*[：:]")
# 三类都点到的要求（句里 ≥2 种用例类型 + 「覆盖/包含/考虑」），见 _is_method_req
_METHOD_KINDS = ("正向", "正常", "异常", "边界", "逆向")
# 字段表行的类型列：某格以这些词开头，这一行就是「字段 / 类型 / 必填 / …」


def _is_header_row(cells: list[str]) -> bool:
    toks: list[str] = []
    for c in cells:
        for t in re.sub(r"\s+", "", c).lower().split("/"):
            if t and t not in _HEADER_WORDS:
                return False
            toks.append(t)
    return len(toks) >= 3


def extract_points(text: str, prefix: str = "REQ") -> list[dict]:
    """把 PRD 文本切成需求点；同一文本只保留一次，最多 MAX_POINTS 条。"""
    points: list[dict] = []
    seen: set[str] = set()
    seq = 0
    bdd_seq: Counter[str] = Counter()

    from core.generator.doc_meta import is_meta

    def add(pid: str, body: str) -> None:
        body = " ".join(str(body or "").split())[:160]
        if len(body) < 2 or body in seen or is_meta(body):
            return
        seen.add(body)
        points.append({"id": pid, "text": body})

    # 元信息判据统一放 doc_meta（结构判据，不认业务词），这里只做表格状态机。
    from core.generator.doc_meta import _FR_NO, is_meta_header, is_meta_row

    meta_table = False  # 进了「项目/内容」这类元信息表就整表跳过，直到表格结束
    fr_head = False     # 本表已确认为 FR 头表（表头两列 + 有「功能编号」行）
    meta_rows = 0
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if line and not line.startswith("|"):
            meta_table, meta_rows = False, 0
        if not line or _HEADING_RE.match(line) or _REF_RE.match(line):
            continue
        if line.startswith("|") and not _TABLE_SEP.match(line):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if is_meta_header(cells):
                meta_table, meta_rows, fr_head = True, 0, False
                continue
            if meta_table:
                first = str(cells[0] if cells else "").strip().replace(" ", "")
                if not fr_head and _FR_NO.match(first):
                    # 结构判据：这是那份功能头表（项目|内容 + 功能编号行），
                    # 之后整表都是元信息——不再逐行比对字段名词表，
                    # 否则「优先级/所属模块」要靠词表兜，「功能类型」这类真字段反被误吞。
                    fr_head, meta_rows = True, meta_rows + 1
                    continue
                if fr_head or is_meta_row(cells):
                    meta_rows += 1
                    continue
                # 表头像元信息但出现真实内容行：这张表不是元信息表，按普通表处理
                meta_table = False
        # 元信息 / 整行加粗的使用说明 / 图注都不是需求点。前两者尤其致命：
        # 双文档头部的「**这一块只用来理解改动背景…**」会被当成一条需求，
        # 于是「覆盖了 78%」里有一部分在覆盖一句说明书（2026-11-04 实测）。
        if (_META_FIELD_RE.match(line) or _META_RE.match(line)
                or _BOLD_ONLY_RE.match(line) or _is_method_req(line)
                or _CAPTION_RE.match(line) or is_meta(line)):
            continue
        # 整行就是【…】的：PRD 里嵌在正文中的章节标题/标签（如【4.1.1 ·（1）
        # 功能描述】），它下面是正文；把它当需求点会让分母凭空多一条永远不可能
        # 被用例「相似命中」的条目（实测 160 条未覆盖里有 2 条是这种）。
        if _STRUCT_RE.match(line):
            continue
        if _is_struct_row(line):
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
        if len(body) < 2 or _is_struct_row(body):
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


def load_boundary_kws(project: str = "", builtin=None) -> list[str]:
    builtin = list(_BOUNDARY_KWS if builtin is None else builtin)
    """内置通用词 + 平台级 config + 项目级 config 增量合并（不整表替换）。

    配置查找统一走 `project_config.path()`：写成裸相对路径会跟着进程 cwd
    漂移（从 scripts/ 里跑和从仓库根跑读到的是两个文件），这类 bug 只在对
    的环境下才不出现，最难查。
    """
    from core import project_config

    kws = list(builtin)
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


_STRUCT_RE = re.compile(r"^【[^【】]{1,40}】$")


__all__ = ["_grams", "_row_is_boundary", "_score", "is_boundary", "load_boundary_kws"]
