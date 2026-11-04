# -*- coding: utf-8 -*-
"""需求表格里的「功能点」行 → 呈现核对用例（2026-11-04 重写）。

需求功能块常写成表格：每行一个功能点，说明列再用（1）（2）（3）列具体要求。
这类行没有字段规格，字段/阈值/状态机全都不管它——实测 9 个功能块 4 块 0 用例。
V3.2 要求「场景树末枝至少一条用例」，这层做同一件事。

初版把说明栏**原文**直接当预期，47/97 条被判伪用例：规则与机制（判断逻辑、
接口间隔、抽稀算法）页面上不会印出来，步骤「逐项核对呈现内容与需求原文」
没有动作，且出处自证、实体自证、条数对齐——所有维度全绿地放过假用例。

现在的口径是**先判形态再决定产不产**（默认不产，宁少不假；少一条是覆盖率
问题，多一条伪用例是整批可信度问题）：

| 形态 | 判据 | 产出 |
|---|---|---|
| 元素清单 | 冒号后是「甲、乙、丙」这类可见项 | 【正向】核对区域，预期列元素清单与项数 |
| 控件动作 | 含【控件】且含点击/选中/切换 | 不产——结果判据归字段/交互层 |
| 规则机制 | 判断逻辑/→/按 N 间隔/抽稀/调用接口 | 不产——归字段层与阈值层 |

其他口径：一条编号项 → 一条用例，标题取到「：」或「，」为止；冒号结尾的
片段是引导句，它下面才是要核的子项；「注意/注：」开头是约束，归阈值层；
功能点列是功能名不是页面名，页面由模块名承担；含拦截/禁用/提示 → P1，纯呈现 → P2。
"""

from __future__ import annotations

import re

from core.generator.case_skeleton import case as _case

__all__ = ["build", "summary"]

# 表格里能充当「用例标题主干」的列，按优先级：功能点比场景更细。
_TITLE_COLS = ("功能点", "功能模块", "功能", "子功能", "场景")
# 说明列：具体要求写在这里。
_NOTE_COLS = ("说明", "规则", "要求", "描述说明", "验收标准")
# 前置条件来源：这一行的适用场景。
_PRE_COLS = ("描述", "场景", "前置条件", "功能路径")
_MAX_PER_ROW = 5

# 引导句特征：整段以冒号收尾，说明「下面还有子项」，它本身不可核对。
_LEAD_TAIL = re.compile(r"[：:]\s*$")
# 含下列信号的末枝测的是「被拒绝/被禁用/有提示」，按异常口径给 P1。
_SEVERE = re.compile(r"提示|禁用|置灰|拦截|不可|不允许|不能|失败|错误|异常|校验不通过")

# ---------------------------------------------------------------- 形态判据
# 规则/机制信号：出现任意一个就不是「页面上能看见的东西」。
# 这些是**语言模式**（判断逻辑、推导关系、接口机制），与具体业务无关。
_RULE = re.compile(
    r"→|->|=>"
    r"|判断逻辑|校验逻辑|计算逻辑|判定逻辑"
    r"|按\s*\d+\s*(?:min|分钟|小时|秒)\s*(?:为)?\s*(?:间隔|周期)"
    r"|抽稀|拼接|逆地理编码|换算|四舍五入|取整"
    r"|调用(?:查询)?接口|接口返回|后端|服务端|前端组件"
    r"|数据来源|取数|默认值|优先级|缓存"
    # 「若…」本身就是条件规则：不带「则」也照样是「满足条件才怎样」，
    # 不是页面上能看一眼的东西（2026-11-04 实测：「若当前上传的文件中无数据填充」
    # 被漏判成元素清单，产出「区域可见：则无法字段校验」）。
    r"|若[^。；]{0,30}"
    r"|超出[^。；]{0,20}(?:则|需|自动)"
    r"|(?:根据|依据|基于|由)[^，。；]{0,20}(?:返回|数据|规则|结果)"
)
# 控件动作：带【】的控件 + 动词 → 这条测的是「点了会怎样」，需要结果判据，
# 不是「区域里有哪些项」。本层只做呈现核对，交给字段/交互层处理。
_ACTION = re.compile(r"点击|选中|双击|切换|拖拽|悬浮|勾选|滚动|打开|关闭|上传|下载")
_BTN = re.compile(r"【[^】]{1,20}】")
# 元素切分：顿号与逗号是清单分隔符。
_ELEM_SPLIT = re.compile(r"[、，,]")
# 元素名里不该出现的：示例值、长句、纯符号。
_EL_BAD = re.compile(r"示例|例如|如[:：]|^\d|^[^\u4e00-\u9fa5A-Za-z【]|[；;。]$")
# 元素名必须是**名词性短语**。含着这些词的是规则、状态或动作描述——
# 写进「区域可见：…」就变成「页面上能看到『不允许删除』这五个字」这种假断言。
# 动作动词尤其要拦：「触发检索请求」「退出当前页面」是点了会发生什么，
# 不是区域里有哪几项（2026-11-04 实测：这两类占了收紧后残留的一半）。
_EL_STOP = re.compile(
    r"^(?:则|不|可|需|应|若|当|按|由|根据|支持|允许|一行)"
    r"|不允许|不可|禁用|置灰|提示|根据|返回|显示|展示|默认"
    r"|自动|同步|间隔|抽稀|计算|统计并|刷新|跳转|弹出"
    r"|触发|请求|退出|进入|标记|渲染|回放|读取|写入|保存|提交|上传|下载"
    r"|^[a-hA-H][.、．]|^[（(]\s*\d"
)
# 动词前缀（「展示并统计甲」→「甲」）：只用于清洗元素名。
_EL_VERB = re.compile(r"^(?:可|支持|需|应|自动)?(?:展示|显示|统计并展示|统计|呈现|渲染|"
                      r"明确|标注|标出|配置|录入|填写|选择)+")


def _cells(line: str) -> list[str]:
    raw = str(line or "").strip()
    if not raw.startswith("|"):
        return []
    return [c.strip() for c in raw.strip("|").split("|")]


def _header_index(cells: list[str]) -> dict[str, int]:
    """表头行 → {列名: 下标}；不是功能点表就返回空。"""
    idx: dict[str, int] = {}
    for i, cell in enumerate(cells):
        name = re.sub(r"\s+", "", cell)
        for key in _TITLE_COLS + _NOTE_COLS + _PRE_COLS + ("取值/示例", "取值", "示例"):
            if name == key or (len(name) <= 6 and key in name):
                idx.setdefault(key, i)
    has_title = any(k in idx for k in _TITLE_COLS)
    return idx if has_title and any(k in idx for k in _NOTE_COLS) else {}


def _items(note: str) -> list[str]:
    """说明列 → 编号项列表（（1）(1) 1. 1、 a. 都认）。"""
    raw = re.sub(r"\s+", " ", str(note or "")).strip()
    if not raw:
        return []
    parts = re.split(
        r"[（(]\s*\d{1,2}\s*[）)]|\s\d{1,2}[、.．]\s"
        r"|(?<=[；;])\s*[a-hA-H][.、]\s"
        # 「注意：」常在句中（「…≤100行； 注意：超100行…」），不在前面切开就会
        # 和上半句粘成一条，阈值内容被呈现层再抄一遍。
        r"|(?<=[；;。])\s*(?=注意[：:]|注[：:])",
        raw)
    out = [p.strip(" ；;，,、") for p in parts]
    keep: list[str] = []
    for p in out:
        if len(p) < 4 or _LEAD_TAIL.search(p):
            continue
        keep.append(p)
    return keep


def _head(item: str, limit: int = 26) -> str:
    """编号项 → 标题主干：取到第一个冒号/逗号之前。

    最短 2 字：「标题区：甲、乙」的主干就是「标题区」，按 4 字起会让这类
    短区域名整段漏进标题（「标题区：甲、乙、丙」）。
    """
    s = str(item or "").strip()
    m = re.match(r"([^：:，,；;。（(]{2,})", s)
    head = (m.group(1) if m else s).strip()
    if len(head) <= limit:
        return head.rstrip(" ：:，,、")
    # 第一个分句太长：在断点处收，中文硬截会切出「…展示的查」这种半截词。
    cut = head[:limit]
    for sep in ("、", "，", "。", " ", "/", "&", "】"):
        i = cut.rfind(sep)
        if i >= 6:
            return (cut[:i + 1] if sep == "】" else cut[:i]).strip()
    return cut.strip()


def _skip(item: str) -> bool:
    """约束类条目归阈值/字段层，这一层不重复产（避免同一件事测两遍）。"""
    return bool(re.match(r"^(?:注意|注|备注|说明)[：: ]", str(item or "").strip()))


def _clean_el(txt: str) -> str:
    """清单片段 → 元素名（去动词前缀、去括注里的示例值、截断长句）。"""
    s = re.sub(r"[（(][^）)]{0,40}[）)]", "", str(txt or "")).strip(" ：:；;，,、")
    s = _EL_VERB.sub("", s).strip()
    return s


def _elements(item: str) -> list[str]:
    """说明项 → 页面可见的元素名清单。

    只认**冒号之后**的部分：「标题区：甲、乙」→ [甲, 乙]；冒号前是区域名。
    同一句里常有多段冒号（「模板字段：甲、乙 上传控制：单次≤100行」），
    所以先在**每个**冒号与分号处切断，只取第一段清单——后面的段落是另一件事，
    混进同一份清单会数错项数。

    元素名必须是名词性短语：动词短语与规则描述（「不允许删除」「一行显示」）
    写进「区域可见：…」就是假断言——页面上不会印出这几个字。
    """
    s = str(item or "").strip()
    m = re.search(r"[：:]", s)
    tail = s[m.end():] if m else s
    tail = re.split(r"[：:；;]", tail)[0]
    out: list[str] = []
    for seg in _ELEM_SPLIT.split(tail):
        el = _clean_el(seg)
        if not (2 <= len(el) <= 14) or _EL_BAD.search(el) or _EL_STOP.search(el):
            continue
        if el in out:
            continue
        out.append(el)
    return out[:8]


def _classify(item: str) -> tuple[str, list[str]]:
    """说明项 → (形态, 元素清单)。

    - ``rule``：判断逻辑 / 推导关系 / 接口机制 / 控件动作，UI 上核不了或需要
      另一套判据，本层不产；
    - ``element``：能列成可见清单，预期就是「可见哪些项、共几项」，可判定。
    """
    s = str(item or "").strip()
    if _RULE.search(s):
        return "rule", []
    if _BTN.search(s) and _ACTION.search(s):
        return "rule", []
    els = _elements(s)
    return ("element", els) if els else ("rule", [])


def build(body: str, module: str = "", menu: str = "",
          existing: list[dict] | None = None,
          limit: int = _MAX_PER_ROW, max_total: int = 40
          ) -> tuple[list[dict], dict]:
    """本段功能点表格 → 呈现核对 / 操作验证用例；返回 (新增用例, 统计)。

    limit 限每行条数（一条长说明可能有十几个末枝，全出会把批次撑爆）；
    max_total 限本段总数（多张表叠加时的兜底）。
    """
    titles = {str(c.get("用例标题") or "").strip() for c in (existing or [])}
    out: list[dict] = []
    stat = {"rows": 0, "items": 0, "added": 0, "skipped": 0, "rule": 0}
    idx: dict[str, int] = {}
    for line in str(body or "").splitlines():
        cells = _cells(line)
        if not cells:
            idx = {}                       # 表格结束，重新等下一个表头
            continue
        head = _header_index(cells)
        if head:
            idx = head
            continue
        if not idx or len(cells) <= max(idx.values()):
            continue
        stat["rows"] += 1
        # 功能点列按优先级取，取不到就退到功能模块/功能/子功能/场景：同一份需求
        # 里表头写法不统一，只认「功能点」会让一半的表格行丢掉标题主干。
        name = next((cells[idx[k]] for k in _TITLE_COLS
                     if k in idx and cells[idx[k]] not in ("", "--", "-")), "")
        note = next((cells[idx[k]] for k in _NOTE_COLS if k in idx
                     and cells[idx[k]] not in ("", "--", "-")), "")
        pre = next((cells[idx[k]] for k in _PRE_COLS if k in idx
                    and cells[idx[k]] not in ("", "--", "-")), "")
        row_n = 0
        for item in _items(note):
            stat["items"] += 1
            if _skip(item):
                stat["skipped"] += 1
                continue
            kind, els = _classify(item)
            # 规则与机制不产用例：写出来必定是「对着原文核一遍」，那不是测试。
            if kind == "rule":
                stat["rule"] += 1
                continue
            if row_n >= limit or stat["added"] >= max_total:
                stat["skipped"] += 1
                continue
            head_txt = _head(item)
            title = (f"【正向】{name}-{head_txt}" if name
                     else f"【正向】{head_txt}")[:60]
            if title in titles:
                continue
            titles.add(title)
            # 页面写在**前置条件**里（模块名就是页签名），步骤只说进页面看哪一块：
            # 功能点列是功能名不是页面名，写成「进入「模板字段校验」所在页面」
            # 等于让执行人去找一个不存在的入口。
            page = f"「{module}」" if module else "目标页面"
            area = f"「{name}-{head_txt}」" if name else f"「{head_txt}」"
            list_txt = "、".join(els)
            steps = [f"进入{page}后，打开{area}所在的页面或页签。",
                     f"查看{area}区域内实际呈现的信息项。"]
            expects = [
                f"页面进入{page}，{area}可见。",
                (f"{area}区域可见「{list_txt}」这一项。" if len(els) == 1
                 else f"{area}区域可见以下 {len(els)} 项：{list_txt}。"),
            ]
            note_txt = f"呈现核对：需求原文「{item[:40]}」"
            if pre:
                note_txt += f"；适用场景：{pre[:40]}"
            out.append(_case(title, module, menu, steps, expects,
                             "P1" if _SEVERE.search(item) else "P2",
                             note=note_txt))
            stat["added"] += 1
            row_n += 1
    return out, stat


def summary(stat: dict) -> str:
    if not stat or not stat.get("rows"):
        return "功能点呈现：本段未识别到功能点表格"
    tail = f"；规则/机制类 {stat['rule']} 项不产呈现用例（归字段/阈值层）" \
        if stat.get("rule") else ""
    return (f"功能点呈现：{stat['rows']} 行功能点、{stat['items']} 个末枝，"
            f"补用例 {stat['added']} 条"
            + (f"（约束类 {stat['skipped']} 项归阈值/字段层）" if stat.get("skipped") else "")
            + tail)
