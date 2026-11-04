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
  2. 字段规格在全文范围抽取 → 别章的车牌/时段字段出现在本章用例里；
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


# 文档级标题（「本次发版改动 · 本次测试重点」这类）描述的是**文档结构**，不是
# 页面。拿它当模块名会凭空多出一个 sheet，评审问「这个模块在哪进」当场答不出。
# 判据：带元信息词且不带页面词——「优化任务配置」含「配置」，仍是页面。
_META_TITLE = re.compile(r"改动|变更|更新|优化|重点|说明|背景|概述|范围|版本|发布|测试点")
_PAGE_WORD = re.compile(r"查询|管理|列表|详情|配置|导出|导入|看板|首页|页面|审核|统计|报表")


def short_title(title: str) -> str:
    r"""章节标题 → 可当模块名的短名（去掉编号前缀与分隔符）。

    模块名要进 sheet 名（≤31 字符、禁 \ / ? * [ ] :），所以不能带「3.1.1.1.2」。
    只做结构处理，不改写标题内容；**文档级标题返回空**，由调用方换用页面名。
    """
    s = _LEAD_NUM.sub("", str(title or "")).strip(" ·-—、.．")
    if _META_TITLE.search(s) and not _PAGE_WORD.search(s):
        return ""
    return re.sub(r"[\\/?*\[\]:]", "-", s)[:24].strip()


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
