# -*- coding: utf-8 -*-
"""需求正文的**章节切分**与**变更段作用域**（解析层的唯一实现）。

为什么单独一层（2026-11-04 定位到的总根因）：
确定性补全层（field_matrix / special_matrix / matrix_ext）都是「按章节取事实
→ 按本段原文推动作 → 展开用例」。但原来的切分只认两种写法
（`## 主需求章节 X` 与平台拼接的 `【5.1 X】`），真实 PRD 用的是
`### 3.1.1.1.1 某功能查询` —— 一个都不命中，整篇被当成 **1 段**。
后果不是「少切几段」，而是整条链路退化：

  1. 动作统一取到全文最先出现的强动词按钮（实测【开始查询】）→ 所有页签的
     用例都点同一个按钮，落在别的章节就是**跨章串台**；
  2. 字段规格在全文范围抽取 → 别章的同类字段出现在本章用例里；
  3. 模块只剩一个 → 覆盖只能按单模块算，页签少的地方永远 0 条。

所以切分必须是**结构驱动**的，且要覆盖真实文档的三种标题写法：
markdown 任意级标题、平台拼接的【编号 标题】、编号小标题（3.1.1.1.1 标题）。
不含任何业务词，换任何项目都按同一套结构规则切。

第二件事是 `change_scope`：双文档（基线 + 改动）输入里，基线只是背景，
不为它生成用例（batch_split 在模型层已经这么做了，补全层此前没有，等于
把基线又全量补了一遍）。这里给出与 batch_split 同口径的文本级作用域。
"""

from __future__ import annotations

import re

# 三种标题写法。编号小标题要求「编号 + 空白 + 短标题」且不含表格竖线，
# 避免把「1.5 倍」「3.2 秒」这类正文数值当成章节。
_MD = re.compile(r"^(#{2,6})[ \t]+(.+?)[ \t]*$", re.M)
_PLAT = re.compile(r"^【[ \t]*(\d+(?:\.\d+)*)[ \t]*([^】\n]{0,60})】[ \t]*$", re.M)
_NUM = re.compile(r"^(\d+(?:\.\d+)+)[ \t]+([^\n|]{1,40}?)[ \t]*$", re.M)

# 编号类标题的相对深度基准：让「3.1.1.1.1」这类层级仍能与 markdown 层级比较
# （markdown 一级=1，编号按小数点个数算），两者混排时按最细的一级切。
_NUM_BASE = 4


def _clean(title: str) -> str:
    s = re.sub(r"\s+", " ", str(title or "")).strip()
    return s.rstrip("：:、。")


def marks(text: str) -> list[tuple[int, int, str, int]]:
    """正文里所有章节标题：(行首偏移, 深度, 标题, 标题行结束偏移)。

    同一行同时满足 markdown 与编号写法时（`### 3.1.1.1.1 X`），只保留
    markdown 那条：它是排版意图，深度也更可信。
    """
    body = str(text or "")
    found: dict[int, tuple[int, str, int]] = {}
    for m in _MD.finditer(body):
        found[m.start()] = (len(m.group(1)), _clean(m.group(2)), m.end())
    for rx in (_PLAT, _NUM):
        for m in rx.finditer(body):
            if m.start() in found:
                continue
            depth = _NUM_BASE + m.group(1).count(".")
            found[m.start()] = (depth, _clean(m.group(2)), m.end())
    return sorted((pos, d, t, e) for pos, (d, t, e) in found.items())


def _split_at(body: str, cut: list[tuple[int, int, str, int]]) -> list[tuple[str, str]]:
    """按给定标题位置切段；首段前的内容作为前言并入第一段正文。"""
    out: list[tuple[str, str]] = []
    pre = body[:cut[0][0]].strip()
    for i, (_pos, _d, title, end) in enumerate(cut):
        stop = cut[i + 1][0] if i + 1 < len(cut) else len(body)
        chunk = body[end:stop].strip()
        if i == 0 and pre:
            chunk = (pre + "\n" + chunk).strip()
        out.append((title, chunk))
    return out


def split(text: str) -> list[tuple[str, str]]:
    """需求正文 → [(章节标题, 章节正文)]；没有标题就整段当一节。

    只按**最细一级**标题切：粗标题（篇/章）保留为上下文并入第一段，
    这样一段就对应 PRD 里一个最小功能块——补全层要的粒度正是这个。
    最细一级只出现一次时（全文只有一个子标题）退回按全部标题切，
    否则会切出「1 段」，又回到老问题。
    """
    body = str(text or "")
    if not body.strip():
        return []
    found = marks(body)
    if not found:
        return [("", body.strip())]
    deepest = max(d for _p, d, _t, _e in found)
    cut = [m for m in found if m[1] == deepest]
    if len(cut) < 2:
        cut = found
    return _split_at(body, cut)


def change_scope(text: str) -> str:
    """双文档输入 → 只保留「本次变更」段；单文档原样返回。

    与 batch_split.split_for_generation 同口径（同一份标记来源），但这里是
    文本级而非切块级：补全层要按章节取事实，不能拿到切块。
    """
    from core.agents.case_agent.prompt_order import DUAL_DOC_TRIGGERS

    body = str(text or "")
    mark = DUAL_DOC_TRIGGERS[0]
    idx = body.find(mark)
    if idx < 0:
        return body
    line_start = body.rfind("\n", 0, idx) + 1
    tail = body[line_start:].strip()
    return tail if len(tail) >= 20 else body


_LEAD_NUM = re.compile(r"^\s*(?:\d+(?:\.\d+)*|[一二三四五六七八九十]+\s*[、.．])\s*")

# 括号编号前缀：「（6）字段与业务规则」「(3) 主流程」「【2】埋点」。
# 真机实测（2026-11-11 冷链窄范围）：PRD 子章节都长这样，_LEAD_NUM 只认裸数字，
# 于是整串「（6）字段与业务规则」被模型当成模块名，交付稿的「页面菜单」列就出现
# 了「产品 > （6）字段与业务规则」，评审根本找不到这个页面。
_BRACKET_NUM = re.compile(r"^\s*[（(【\[]\s*\d+\s*[)）】\]]\s*")

# 需求模板的**结构节**：这些标题描述文档骨架，不是功能，更不是页面。
# 只认精确同名（「主流程配置」这种真页面不算），避免误伤。
_STRUCT_SECTIONS = {
    "功能描述", "功能概述", "前置条件", "前置条件与触发方式", "主流程", "业务流程",
    "分支与异常流程", "异常流程", "页面与交互说明", "字段与业务规则", "权限矩阵",
    "埋点", "埋点与统计", "验收标准", "非功能需求", "数据说明", "界面说明",
    "状态机", "角色权限", "流程说明", "操作说明",
}

# 标题末尾的括号补语：「状态机（如涉及）」「权限矩阵（可选）」——同一个结构节，
# 只是模板作者加了适用条件。不剥掉就漏判（真机实测：冷链 43 个功能组里每组都
# 有这两节，被当成功能名进了生成单元）。
_TAIL_PAREN = re.compile(r"[（(][^（()）]{0,12}[)）]\s*$")


# 文档级标题（「本次发版改动 · 本次测试重点」这类）描述的是**文档结构**，不是
# 页面。拿它当模块名会凭空多出一个 sheet，评审问「这个模块在哪进」当场答不出。
# 判据：带元信息词且不带页面词——「优化任务配置」含「配置」，仍是页面。
_META_TITLE = re.compile(r"改动|变更|更新|优化|重点|说明|背景|概述|范围|版本|发布|测试点")
_PAGE_WORD = re.compile(r"查询|管理|列表|详情|配置|导出|导入|看板|首页|页面|审核|统计|报表")


def is_section_title(title: str) -> bool:
    """这个标题是不是需求模板里的**结构节**（主流程/字段与业务规则/埋点…）。

    结构节不是功能也不是页面：拿它当模块名，交付稿里就多出一个评审找不到入口的
    「页面」。只认精确同名，带编号前缀的先把前缀摘掉再判；末尾括号补语
    （「如涉及」「可选」）也先剥掉——模板作者用它标注适用条件，不改变节的种类。
    """
    s = _BRACKET_NUM.sub("", _LEAD_NUM.sub("", str(title or ""))).strip(" ·-—、.．:：")
    if s in _STRUCT_SECTIONS:
        return True
    return _TAIL_PAREN.sub("", s).strip(" ·-—、.．:：") in _STRUCT_SECTIONS


def short_title(title: str) -> str:
    r"""章节标题 → 可当模块名的短名（只去掉编号前缀与分隔符）。

    **不清洗 Excel 非法字符**（2026-11-06 修正）：模块名会被写进
    「前置条件 → 入口路径 → 经菜单「X」」和「进入「X」页」，而菜单是屏幕上
    的一行字面标签——把需求原文的 `A/B` 改成 `A-B` 就点不到（实测 11 条用例
    的入口因此作废，判据把这 11 处记成「菜单名编造」，其实是我这里改坏了一个
    字符）。sheet 名该走的清洗在 `spec_normalize.sheet_name()`，那里是删字符
    不是换字符，也不会回灌到正文。**这里不重复做那件事。**

    只做结构处理，不改写标题内容；**文档级标题返回空**，由调用方换用页面名。
    """
    s = _LEAD_NUM.sub("", str(title or "")).strip(" ·-—、.．")
    s = _BRACKET_NUM.sub("", s).strip(" ·-—、.．")
    if is_section_title(s):
        return ""
    if _META_TITLE.search(s) and not _PAGE_WORD.search(s):
        return ""
    return s[:24].strip()


def titles(text: str) -> list[str]:
    """所有章节标题（供覆盖核对「PRD 有哪几个功能块」）。"""
    return [t for t, _b in split(text) if t]


# 变更段里用引号/方括号标注的功能名。双文档的改动说明天然这么写
# （「"X"查询条件：默认…」「[Y]菜单页面」）——引号本身就是「这是一个名字」
# 的结构标记，比分词可靠，也不依赖任何业务词。
_NAMED = re.compile(r"[“\"「『\[【]([^”\"」』\]】\n]{2,14})[”\"」』\]】]")
_GENERIC = {"查看", "列表", "页面", "条件", "数据", "结果", "详情", "展示",
            "功能", "操作", "配置", "设置", "输入", "选择", "切换", "点击",
            "菜单", "默认", "查询", "搜索", "筛选", "导出", "导入", "上传",
            "下载", "保存", "新增", "提示", "校验", "返回", "取消", "确定", "重置"}
_IMPACT_MAX = 8


def named_terms(text: str) -> list[str]:
    """变更段点名的功能名（去重、去通用词、去括号补充说明）。"""
    out: list[str] = []
    for m in _NAMED.finditer(str(text or "")):
        w = re.sub(r"[（(].*?[）)]", "", m.group(1))
        w = re.sub(r"\s+", "", w).strip("：:、。")
        if 2 <= len(w) <= 12 and w not in _GENERIC and w not in out:
            out.append(w)
    return out


def impact_sections(text: str, limit: int = _IMPACT_MAX
                    ) -> list[tuple[str, str]]:
    """本次改动的**作用域章节**：变更段本身 + 基线里被变更点名的功能章节。

    为什么不能只用变更段：改动说明写的是「改了什么」（默认值、交互顺序），
    而**约束**（阈值、字段校验、必填）往往仍写在基线章节的表格里。实测本次
    改动段 938 字里 0 个阈值，而同一功能的基线章节有 7 个——只吃变更段，
    阈值边界一条都不会生成。
    为什么也不能用全文：基线大部分功能本次没动，全量补一遍就是覆盖虚高。

    作用域取两者之交的**最小可辩护集合**：变更段点名的功能名（引号/[ ]里的
    名字）在基线章节里能查到的那些。查不到就只留变更段，不扩大范围。
    """
    body = str(text or "")
    head = split(change_scope(body))
    if change_scope(body) == body:
        return head
    keys = named_terms(change_scope(body))
    if not keys:
        return head
    seen = {t for t, _c in head}
    scored: list[tuple[int, str, str]] = []
    for title, chunk in split(body):
        if title in seen:
            continue
        hit = sum(1 for k in keys if k in title or k in chunk[:400])
        if hit:
            scored.append((hit, title, chunk))
    scored.sort(key=lambda x: -x[0])
    return head + [(t, c) for _h, t, c in scored[:limit]]


def locate(text: str, needle: str) -> str:
    """某个控件/字段名第一次出现在哪个章节标题下（评审追问「这是哪一页的」）。"""
    key = str(needle or "").strip()
    if not key:
        return ""
    for title, body in split(text):
        if key in body or key in title:
            return title
    return ""


__all__ = ["change_scope", "impact_sections", "locate", "marks",
           "named_terms", "split", "titles"]
