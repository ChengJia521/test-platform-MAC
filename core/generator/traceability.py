"""REQ → 用例双向溯源（功能用例生成）。

需求点从 PRD 文本确定性抽取，不依赖模型：
- 编号条目（1、/（1）/1.）→ `<prefix>-<n>`
- BDD 行（Given/When/Then/And/But）→ `BDD-<Keyword>-<n>`
- 表格行与非空正文行 → `<prefix>-<n>`

正向：需求点 → 覆盖用例数；反向：每条用例 req_id → 需求点原文；
缺口：有需求点无用例 → 【需求点未覆盖】；用例 req_id 不在清单 → 【用例未溯源】。
平台边界（canvas 渲染、前端呈现类等 UI 不可断言项）单独标 boundary：
不计入 covered、不算缺口，覆盖率分母排除（「结构断言+人工复核」口径）。

2026-12-09 拆出三块（单文件 400 行红线）：边界词/相似度/表格行字段名判据 →
`trace_match` / `trace_row`，字段表整页判定 → `trace_page`；本文件保留
需求点抽取与覆盖计算，老名字都转发导入。
"""

from __future__ import annotations

import re
from collections import Counter

# 需求点上限：40 会让长文档只抽到前半段（本次改动常在后面），账本不全覆盖分就假。
# 120 仍不够：封面/修订记录/术语表先吃掉几十条，正文需求点被挤出账本。
MAX_POINTS = 600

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
# 模板里偶有叠括号的【【…】】：允许内层出现「【」，避免整行说明被漏过。
_STRUCT_RE = re.compile(r"^【[^\n]{1,200}】$")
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


def _is_method_req(line: str) -> bool:
    """是不是「对测试方法的要求」（不是被测功能点）。

    两种形态：显式标签开头（「补充要求：…」）；或一句里点了 ≥2 种用例类型
    （正向/异常/边界…）且出现「覆盖/包含/考虑」——它要求的是写哪几类用例，
    没有任何页面行为可映射，留在分母里永远是「未覆盖」。
    """
    text = str(line or "")
    if _METHOD_REQ_RE.match(text):
        return True
    kinds = sum(1 for k in _METHOD_KINDS if k in text)
    return kinds >= 2 and any(w in text for w in ("覆盖", "包含", "考虑")) \
        and len(text) <= 60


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


def extract_points(text: str, prefix: str = "REQ", tag_chapters: bool = False) -> list[dict]:
    """把 PRD 文本切成需求点；同一文本只保留一次，最多 MAX_POINTS 条。

    tag_chapters=True：记录每条需求点所属的【k 标题】子节标题，并标 `page_ok`
    （页面级用例能不能验证它）。缺省 False 保持老调用点返回结构不变。
    """
    points: list[dict] = []
    seen: set[str] = set()
    seq = 0
    bdd_seq: Counter[str] = Counter()

    from core.generator.doc_meta import is_meta

    cur_ch = [""]

    def add(pid: str, body: str) -> None:
        body = " ".join(str(body or "").split())[:160]
        if len(body) < 2 or body in seen or is_meta(body):
            return
        seen.add(body)
        p = {"id": pid, "text": body}
        if tag_chapters:
            p["chapter"] = cur_ch[0]
        points.append(p)

    # 元信息判据统一放 doc_meta（结构判据，不认业务词），这里只做表格状态机。
    from core.generator.doc_meta import is_meta_header, is_meta_row

    meta_table = False  # 进了「项目/内容」这类元信息表就整表跳过，直到表格结束
    meta_rows = 0
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if line and not line.startswith("|"):
            meta_table, meta_rows = False, 0
        if line.startswith("【"):
            m_ch = re.match(r"^【(\d+(?:\.\d+)*)\s*([^】]*)】", line)
            if m_ch and tag_chapters:
                cur_ch[0] = m_ch.group(2).strip()
        if not line or _HEADING_RE.match(line) or _REF_RE.match(line):
            continue
        if line.startswith("|") and not _TABLE_SEP.match(line):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if is_meta_header(cells):
                meta_table, meta_rows = True, 0
                continue
            if meta_table:
                if is_meta_row(cells):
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
    if tag_chapters:
        from core.generator import page_unverifiable
        page_unverifiable.mark(points)
    return points


# 边界词/相似度/表格行字段名/字段表整页判定已拆到 trace_match / trace_row /
# trace_page：这里转发导入，老调用点（`traceability.is_boundary` 等）与测试照旧可用。
from core.generator.trace_page import field_point_ids, page_written  # noqa: E402,F401
from core.generator.trace_match import (  # noqa: E402,F401
    _grams, _row_is_boundary, _score, is_boundary, load_boundary_kws)
from core.generator.trace_row import _field_base, _row_key, field_hit  # noqa: E402,F401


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


def _is_struct_row(text: str) -> bool:
    """表头/权限矩阵的行骨架：不是一条可测需求（只看形状，不认业务词）。"""
    body = str(text or "")
    segs = [x.strip() for x in body.split(" / ")]
    if len(segs) < 3 or any(len(x) > 10 for x in segs):
        return False
    if re.search(r"[。；：？,，]", body) or re.search(r"\d", body):
        return False
    if any(x.lower() in _STRUCT_CELLS for x in segs):
        return True                      # 权限矩阵 / 复选框矩阵
    hits = sum(1 for x in segs if any(w in x for w in _HEADER_HINTS))
    return hits >= 2                     # 纯列名表头（「场景 / 触发条件 / …」）



def _field_base(name: str) -> str:
    """字段名去掉括注：「库容（自有）」「电话（选填）」→「库容」「电话」。

    用例正文写的是字段本身，很少连括注一起抄；带括注去比对等于要求逐字相同，
    真实覆盖会被判成缺口（实测字段规格表整表都是这个形状）。
    """
    base = re.sub(r"[（(][^）)]{0,30}[）)]", "", str(name or "")).strip()
    return base or str(name or "").strip()


def _row_key(text: str) -> str:
    """表格行需求点的**字段名**（首格），非表格行返回空串。

    为什么单列：表格行是「字段 / 控件 / 必填 / 取值」拼的一整串，字粒度相似度对
    「只写了该字段空值校验」的用例偏低——实测某字段行明明有用例却判未覆盖。
    """
    body = str(text or "")
    if " / " not in body:
        return ""
    first = body.split(" / ", 1)[0].strip()
    if len(first) > 20:
        # 一个单元格里塞了多个字段名（「库容（自有）/租赁库容/运营库容」）：取第一个
        # 子字段名即可判「字段级是否被覆盖」，否则这类行永远无法匹配（2026-12-01）。
        first = re.split(r"[/｜]", first)[0].strip()
    if len(first) < 2 or len(first) > 20 or first.lower() in _HEADER_WORDS:
        return ""
    return first



def check(points: list[dict], cases: list[dict], soft: float = 0.10,
          boundary_kws: list[str] | None = None, project: str = "",
          weak: float | None = None) -> dict:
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
    # 页面级用例验证不了的（后端实现/埋点类）：单列一档，不计入覆盖分子分母，
    # 也不算缺口、不进补录清单——否则平台会照着它们去补「触发请求」这种用例。
    no_page: list[dict] = []
    kws = boundary_kws if boundary_kws is not None else load_boundary_kws(project)
    for p in points:
        if p.get("page_ok") is False:
            no_page.append({"id": p["id"], "text": p["text"]})
            continue
        if _row_is_boundary(p["text"], kws):
            best = max((_score(t, p["text"]) for t in texts), default=0.0)
            boundary.append({"id": p["id"], "text": p["text"],
                             "evidence": round(best, 3)})
        else:
            scoreable.append(p)
    covered = [p for p in scoreable if counts.get(p["id"])]  # 显式 req_id 指派
    uncovered: list[dict] = []
    soft_covered: list[dict] = []
    weak_covered: list[dict] = []
    # 字段表型的页面：需求点按行抽出来（每行一条），用例一条就覆盖多个字段行。
    # 这类页面按「**整页被写过**」判：有定义型用例、且有异常型用例，该页的字段行
    # 即算覆盖——否则按行逐条相似度，一个 24 行字段表永远凑不齐（2026-12-09 实测：
    # 一页 18 条用例写全了字段，账本仍报该页字段点未覆盖，可交付判定据此降档）。
    page_fields = field_point_ids(points)
    page_ok = page_written(cases) if page_fields else False
    # 弱匹配带（2026-12-01 用户口径「真缺口才报」）：2-gram 对表格行/长段落天然
    # 低估，实测 147 条「未覆盖」里 134 条最佳相似度落在 0.08~0.15——语义沾边但
    # 够不到 soft。这些既不报真缺口（冤枉生成）也不计入覆盖（虚增覆盖率），单列
    # 一档交人工确认。默认取 soft 的 70%，可用 weak 显式指定。
    weak_th = weak if weak is not None else (round(soft * 0.7, 3) if soft else 0.0)
    for p in scoreable:
        if counts.get(p["id"]):
            continue
        if page_ok and p["id"] in page_fields:
            soft_covered.append({"id": p["id"], "text": p["text"],
                                 "evidence": 1.0, "by": "字段表整页已写"})
            continue
        hit = field_hit(p["text"], texts)
        if hit:
            soft_covered.append({"id": p["id"], "text": p["text"],
                                 "evidence": 1.0, "by": hit})
            continue
        best = max((_score(t, p["text"]) for t in texts), default=0.0)
        # soft=0 时不能「best>=0 恒真」——那会把每个点都判成覆盖（实测 soft=0
        # 给出 100% 覆盖，纯属判据写错）。要严格就传 soft=None 只认 req_id。
        if soft and best >= soft:
            soft_covered.append({"id": p["id"], "text": p["text"],
                                 "evidence": round(best, 3)})
        elif weak_th and best >= weak_th:
            weak_covered.append({"id": p["id"], "text": p["text"],
                                 "evidence": round(best, 3), "by": "弱语义"})
        else:
            uncovered.append({"id": p["id"], "text": p["text"]})
    _cov_ids = {str(p["id"]) for p in covered} | {str(p["id"]) for p in soft_covered}
    total = len(points)
    denom = len(scoreable)                      # 分母排除平台边界项与不可页面验证项
    valid = {p["id"] for p in points}
    orphan = [str(c.get("用例标题", ""))[:40] for c in cases
              if str(c.get("req_id", "") or "").strip() not in valid]
    return {
        "total_points": total,
        "boundary_count": len(boundary) + len(no_page),
        "no_page_points": no_page,
        "boundary": boundary,
        "covered_points": len(covered) + len(soft_covered),
        "coverage": round((len(covered) + len(soft_covered)) / denom, 3)
                    if denom else 1.0,
        # point_case_counts 是「覆盖判定的逐点投影」，台账靠它出状态行。
        # 以前只回显显式 req_id 指派，soft（相似度/字段表整页）覆盖的点一律算 0，
        # 于是自检页一边写「50/75 有用例」，规则台账一边写「uncovered 90」——
        # 同页两个矛盾结论（2026-12-14 评审指出）。这里把 covered+soft 记为 >0。
        "point_case_counts": {
            p["id"]: (int(counts.get(p["id"], 0)
                          or (1 if p["id"] in _cov_ids else 0)))
            for p in points},
        "uncovered": uncovered,
        "soft_covered": soft_covered,
        "weak_covered": weak_covered,
        "weak_threshold": weak_th,
        "orphan_cases": orphan,
    }


# 规则级台账已拆到 rule_ledger（本文件 400 行红线）：老名字继续可用。
from core.generator.rule_ledger import ledger, rows_for, uncovered_names  # noqa: E402,F401
