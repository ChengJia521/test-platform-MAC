"""导航落地与查询反馈两类通用断言分支（从 assertion_rules 拆出）。

只认**语言句式**，不认业务对象：
- 「打开/进入/跳转到 X 页面」→ 目标页特征词可见；无证据时按目标名里的
  通用结构词（列表/上传/校验…）断结构，仍不命中就返回 None 留给 TODO。
- 「查询成功/返回结果/无…提示」→ 结果区或明确空态有反馈，且无失败类文案。

绝不返回 `body` 可见这种恒真断言：宁可留 TODO，也不造假绿。
"""

from __future__ import annotations

import re
from core.ui.assertion_tokens import _lit

# 导航动词；「不进入/停留在/无需打开」是否定句，直接不认领。
# 目标名后面常跟一段限定语（「X」文件上传页面）：带引号和无引号分开认，
# 避免限定语把引号前的名字一起吞掉。
_VERB = r"(?:打开|进入|跳转到|跳转至|切换到|返回)"
_PAGE = r"(?:页面|页|界面|弹窗|面板)"
# 引号名可以不带「页面」后缀（跳转到「X」）；无引号时必须有页面类后缀，
# 否则「查询成功返回结果」会被当成导航句抢走。
_TAIL = r"([^，。；]{0,10}?" + _PAGE + r")"
_NAV_RE = re.compile(_VERB + r"\s*[「『\"']([^」』\"']{1,24})[」』\"']"
                     + _TAIL + r"?\s*(?:[，,。；].*)?$")
_BARE_NAV_RE = re.compile(_VERB + r"\s*([^，。；「『\"']{1,24})"
                          + _TAIL + r"\s*(?:[，,。；].*)?$")
_NEG_NAV_RE = re.compile(r"不(?:进入|打开|跳转)|无需(?:打开|进入)|停留在")
_SUFFIX_RE = re.compile(r"(?:页面|页|界面|弹窗|面板)$")
_SPLIT_RE = re.compile(r"[-—/、]")

# 「只发起1次查询请求…无重复请求错误提示」这类预期讲的是**调用次数**，断成
# 「结果区有内容」就是假绿（重复请求三次照样绿）。所以这里只认正向成功谓词，
# 「无…提示」单独出现一律不认领，留给人工——宁可留 TODO 也不造假绿。
_QUERY_OK_RE = re.compile(
    r"查询成功|查询完成|查询无异常|返回(?:查询)?结果|成功返回")
_QUERY_NEG_RE = re.compile(r"不出现|不应出现|不展示|不得|不要")

_RESULT_SEL = "table:visible, tbody tr:visible, [class*='result']:visible"
_FILE_SEL = ("input[type=file], button:has-text('选择文件'), "
             "button:has-text('上传')")
_CHECK_SEL = ("table:visible, [class*='statistic']:visible, "
              "[class*='summary']:visible")


def _fragments(name: str) -> list[str]:
    name = _SUFFIX_RE.sub("", str(name or "").strip()).strip()
    return [x.strip() for x in _SPLIT_RE.split(name) if len(x.strip()) >= 2]


def _nav(src: str):
    if _NEG_NAV_RE.search(src):
        return None
    m = _NAV_RE.search(src) or _BARE_NAV_RE.search(src)
    if not m:
        return None
    target = m.group(1).strip()
    if not target:
        return None
    # 引号后面的限定语（「X」文件上传页面）也要参与结构分型，否则看不出是文件页。
    head = target + (m.group(2) or "")
    from core.ui import page_evidence as ev

    for frag in _fragments(target):
        if ev.has(frag):
            return (f'expect(page.locator("body")).to_contain_text("{_lit(frag)}")',
                    "visible_text",
                    f"进入「{target}」→ 目标页特征词「{frag}」可见")
    if re.search(r"列表|结果|详情|表格|数据", head):
        return (f'expect(page.locator("{_RESULT_SEL}").first)'
                ".to_be_visible(timeout=30000)",
                "visible_text", f"进入「{target}」→ 结果容器可见")
    if re.search(r"上传|导入|文件|模板", head):
        return (f'expect(page.locator("{_FILE_SEL}").first)'
                ".to_be_attached(timeout=15000)",
                "visible_text", f"进入「{target}」→ 文件入口可用")
    if re.search(r"校验|核对|预览|统计", head):
        return (f'expect(page.locator("{_CHECK_SEL}").first)'
                ".to_be_visible(timeout=30000)",
                "visible_text", f"进入「{target}」→ 校验/统计区可见")
    return None


def _query(src: str, has_toks: bool, step: str = ""):
    # 带引号真值的详情类预期交给后面的字面量分支：这里只认「查询有反馈」本身。
    if has_toks or _QUERY_NEG_RE.search(src) or not _QUERY_OK_RE.search(src):
        return None
    # 异步任务型查询（批量提交后后端排队）出结果要几分钟，用 60s 等必假失败；
    # 判据只看步骤里的通用动作词（批量/开始查询/异步/后台），不看业务对象。
    if re.search(r"批量|开始查询|异步|后台", str(step or "")):
        return ("_expect_query_ok(page, timeout=180000)", "weak",
                "查询类预期（异步批量）→ 结果区/反馈弹层/空态任一出现，等待放宽至 180s")
    return ("_expect_query_ok(page)", "weak",
            "查询类预期 → 结果区/反馈弹层/或明确空态有反馈，且无失败类文案")


def nav_branch(src: str, toks: list[str], neg: bool,
               module: str = "", step: str = "") -> tuple[str, str, str] | None:
    """导航/查询句式 → 可判定断言；未命中返回 None（主链继续）。

    只认整句：多行预期往往还带具体数据/字段，抢走会把强字面量降成结构断言。
    `step` 是这一步的原文：查询类要按它区分同步/异步（异步等更久）。
    """
    src = str(src or "").strip()
    if not src or neg or "\n" in src:
        return None
    return _nav(src) or _query(src, bool(toks), step)
