"""确定性断言的弱断言/数据依赖类分支（从 assertion_rules 拆出）。

只放「真值依赖数据或渲染过程」的一组规则；一个都没命中返回 None，由
assertion_rules 的主链继续（顺序即语义）。共同点：这些预期的字面量在页面上
要么不出现（过程态/画布内渲染/value），要么随数据变（条数）→ 一律弱断言，
真值留给人工按截图回填，绝不臆造选择器或文案。
"""

from __future__ import annotations

import re

from core.ui.assertion_tokens import _TIP_EXCLUDE, _TIP_RE, _VIEW_RE
from core.ui.assertion_tokens import _lit

# 「进入…详情页，展示X」：X 是结果区字段，有没有数据由环境决定 → 弱断言。
_DETAIL_DATA_RE = re.compile(r"进入[^，。；]{0,12}详情页[，,]?\s*(?:展示|显示)")

__all__ = ["weak_branch"]

# 中文月份数：用例稿里「近三个月」「超过三个月」与「近 3 个月」同义，都要认。
_CN_MONTH = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6,
             "七": 7, "八": 8, "九": 9, "十": 10}

# 渲染条数类句式（画布内部渲染，页面上没有「N条」文案）：命中 → 只断结构，
# 条数真值留给人工按截图确认，不臆造选择器。放在模块级是因为「无字面量可抽」与
# 「有字面量」两条路径都要用（守卫范围与拆分前一致）。
# 句式刻意收窄到「带数字的条数」：裸「恢复…显示」太宽，会抢走联动类用例本来
# 能通过的断言（2026-11-02 真机 test_60 回归教训）。
_TRACK_RE = re.compile(r"(?:显示|上图|绘制)\s*\d+\s*条?\s*轨迹|至多\s*\d+\s*条.*上图"
                       r"|[（(]\s*\d+\s*条\s*轨迹\s*[）)]")

# 断「任一可见结构」：结果卡片 / 渲染画布 / 容器，谁在页面上都算数。
# 不锁 result-item 可见——它在部分页面 DOM 里存在但整体 hidden（真机 test_60/61
# 实测 33 次解析到 hidden），单断它就是把渲染类用例全打成假失败。
_TRACK_ASSERT = ("expect(page.locator(\"canvas:visible, div.result-item:visible,"
                 " [class*='map']:visible\").first).to_be_visible(timeout=15000)",
                 "weak",
                 "渲染条数是画布内部结果，页面无「N条」文案 → 弱断言：结果区任一"
                 "可见结构（卡片/画布/容器）；条数真值待人工确认")


def _track_canvas(src: str):
    if not _TRACK_RE.search(src):
        return None
    return _TRACK_ASSERT


def _tip_literal(src: str) -> str:
    """提示关键词后紧邻的引号字面量（tokens 对带标点的 Toast 文案会抽空）。"""
    m = re.search(r"(?:提示|报错)[^「『]{0,6}[「『]([^」』]{2,40})[」』]", src)
    return m.group(1).strip() if m else ""


def weak_branch(src: str, toks: list[str], neg: bool,
                step: str = "") -> tuple[str, str, str] | None:
    """弱断言/数据依赖类规则，命中返回 (断言, 类别, 说明)，未命中返回 None。"""
    # 补全器产出的两类标准表述（2026-11-06）。它们是**平台自己写的模板句**，
    # 每个补全器都产一遍，实测各占 3 条用例：
    # ① 「结果区出现本次操作的结果：有数据行或空态提示」——先于「渲染条数」规则
    #    判，否则会被断成「结果区非空」，无数据的合法场景直接假红；
    # ② 「出现校验反馈 / 该取值被拒绝」——句子是真的但没给落点，交给
    #    `_expect_validation_tip` 找页面上的校验类反馈。
    if re.search(r"有数据行或空态提示|出现数据行或空态|区有反馈|查询仍被放行", src):
        return ("_expect_query_ok(page, timeout=180000)", "weak",
                "结果区有反馈：数据行或空态提示任一出现，且无失败类文案（异步查询放宽 180s）")
    if re.search(r"出现校验反馈|出现校验提示|该取值被拒绝|取值范围提示", src):
        return ("_expect_validation_tip(page)", "weak",
                "取值不被接受 → 页面上出现校验类反馈（error/invalid/alert 节点或通用校验措辞）")
    if re.search(r"页面(?:重新)?加载完成|页面已(?:重新)?加载", src):
        return ("_expect_page_ready(page)", "weak",
                "页面加载完成 → 等网络空闲 + 正文可见 + 无错误类文案（不白屏、不报错）")
    # 补全器模板句（2026-11-17 样例稿实测 11 条零断言）：句子的真值都落在
    # 「页面有没有反馈」上，没有可断字面量，按四种通用落点接住。
    if re.search(r"被全部接受|截断或丢数"
                 r"|处理结果数与提交的\s*\d+\s*(?:行|个|条)\s*一致", src):
        return ("_expect_query_ok(page, timeout=180000)", "weak",
                "对象被全部接受/结果数与提交数一致 → 结果区有反馈且无失败类文案；"
                "条数真值（分页、截断口径）待人工按截图核对")
    if re.search(r"校验拦截", src):
        return ("_expect_validation_tip(page)", "weak",
                "取值被校验拦截 → 页面出现校验类反馈（不发起查询由该反馈本身证明）")
    if re.search(r"上限提示", src):
        return ("_expect_validation_tip(page)", "weak",
                "超出上限 → 页面出现校验/上限类反馈节点（具体文案以实测为准）")
    if re.search(r"查询(?:请求)?(?:正常|被)(?:发起|触发|执行)", src):
        return ("_expect_query_ok(page, timeout=180000)", "weak",
                "查询正常发起/执行 → 结果区有反馈且无失败类文案")
    # 「近 N 个月内的记录」/「超过 N 个月的存量记录不再展示」：真值就是日期比较，
    # 表里每行日期都不早于「今天 − N 个月」，窗口外的行只要还在就失败。列名
    # （生成日期/更新时间）是项目叫法 → 按行扫日期，不锁列名（2026-11-17 UI-100）。
    m_win = re.search(r"近\s*([0-9一二三四五六七八九十]+)\s*个?月"
                      r"|超过\s*([0-9一二三四五六七八九十]+)\s*个?月", src)
    if m_win:
        raw = m_win.group(1) or m_win.group(2)
        n = int(raw) if raw.isdigit() else _CN_MONTH.get(raw, 3)
        return (f"_expect_recent_rows(page, {n})", "det",
                f"近 {n} 个月窗口：表内每行日期都不早于今天−{n} 个月，窗口外的行存在即失败")
    # 只写了「失败/错误提示」没写文案（产品没给，探针也没采到）：
    # 真值 = 页面上出现了错误类反馈，不是那句具体措辞。断「有反馈」而不是留 TODO。
    if not toks and re.search(r"(?:失败|错误|异常|报错)\s*(?:提示|提示语|弹窗)", src):
        return ("_expect_validation_tip(page)", "weak",
                "失败/错误类提示 → 页面出现错误反馈节点或错误措辞（具体文案以实测为准）")
    # 条数统计类真值（校验/通过/未通过/查询 N 条）：弹窗文案带空格，且数字与用例
    # 预期常不一致（模板实际行数 ≠ 用例写死数）→ 数字断死必假失败。
    # 弱断言「弹窗出现」，条数真值留给人工按截图回填。
    if re.search(r"校验数据\s*\d+\s*条|共?\s*校验\s*\d+\s*条"
                 r"|(?:字段校验)?通过\s*\d+\s*条|未通过条数为\s*\d+|未通过\s*\d+\s*条", src):
        # 原先断 `get_by_text("<某项目文案>")`——那句话是**需求里的原话**，换个项目
        # 就找不到（正是通用性红线要禁的写法）。统计区/弹层的出现本身就是反馈，
        # 用同一套结构判据；数字真值仍留给人工按截图回填。
        return ("_expect_query_ok(page, timeout=180000)", "weak",
                "校验统计区出现即为反馈（数字与用例预期常不一致，真值待人工确认）")
    if re.search(r"(?:批量)?查询\s*\d+\s*条|统计批量查询"
                 r"|统计当前[^。；]{0,14}条数为\s*\d+|总条数为\s*\d+\s*条", src):
        return ("_expect_query_ok(page, timeout=180000)", "weak",
                "查询统计区出现即为反馈；异步查询完成才出现，实测串行 >30s，等待放宽 180s")
    # 「先展示过渡提示，返回后进入详情页」：过渡态是过程动画，页面上没有这句文案。
    # 真实可验证点 = 查询确实出了结果 → 等结果区出现（跨度大时较慢，180s）。
    if re.search(r"过渡(?:提示|页面|状态)", src):
        # 批量场景的过渡不落结果统计区（结果在反馈弹窗里）→ 按上下文分两种真值。
        if re.search(r"批量|上传|开始查询", str(step or "")):
            return ('expect(page.get_by_text("查询结果反馈")).to_be_visible(timeout=180000)',
                    "weak", "「过渡提示」是过程态（页面无此文案）→ 弱断言：等批量查询结果反馈")
        return ('expect(page.locator("body")).to_contain_text("总里程", timeout=180000)',
                "weak", "「过渡提示」是过程态（页面无此文案）→ 弱断言：结果区出轨迹统计")
    # 「提示「X」」但 tokens 抽空（Toast 文案常带标点被 tokens 拒收）：从句子
    # 直接取提示字面量，走同一条降级通道，不落无字面量 TODO。
    if not toks and not neg and _TIP_RE.search(src) and not _TIP_EXCLUDE.search(src):
        from core.ui import page_evidence as _ev
        tok = _tip_literal(src)
        if tok and _ev.check(tok) == "miss":
            return ("_expect_error_region(page)", "weak",
                    f"提示类文案「{tok}」页面查无此词 → 断结构：错误提示区域可见")
    if not (toks and not neg):
        # 例外：「N条轨迹」分支不依赖字面量抽取（渲染类预期常常没有引号段），
        # 与拆分前主链的守卫范围逐字一致，不能收窄。
        return _track_canvas(src)
    # 「进入…详情页，展示X」：X 只在**查到数据**时才渲染，测试环境常查无数据
    # （「暂无××数据」空态），硬断 X 就是 100% 假失败。这类只验证查询确实发起了、
    # 结果区给出明确反馈（详情字段 或 空态），把「必须有数据」交给造数。
    if _DETAIL_DATA_RE.search(src):
        tok = toks[0]
        # 同一语义的详情字段在不同页面叫法可能不同 → 都算反馈。别名是**项目事实**
        # （config/vocab_alias.json 的 field_alias），不进通用代码。
        from core.ui import field_alias as _fa
        extra = "".join(', "%s"' % a for a in _fa.aliases(tok))
        return (f'_expect_any_text(page, "{_lit(tok)}"{extra}, "暂无")', "weak",
                f"数据依赖：结果区需给出反馈（「{tok}」或空态「暂无…」）")
    hit = _track_canvas(src)
    if hit:
        return hit
    # 「提示「X」」类：真值是「出现了错误反馈」，不是那句文档措辞。有证据就断文案
    # （精确、能抓文案回归）；无证据说明页面根本没这么写 → 断结构（错误区域可见）。
    # 只认「有快照但查无此词」（miss）：没侦察的项目（none）不动，免得不自信地降级。
    # 排在「展示 X 片段」规则之前：提示句常带「显示」字样，被 view 规则抢走会落
    # 「查无此词」TODO，降级断言才是它该有的归宿（2026-11-12 实测 7 条）。
    if _TIP_RE.search(src) and not _TIP_EXCLUDE.search(src):
        from core.ui import page_evidence as _ev
        if _ev.check(toks[0]) == "miss":
            return ("_expect_error_region(page)", "weak",
                    f"提示类文案「{toks[0]}」页面查无此词 → 断结构：错误提示区域可见")
    # 「展示/显示 X」而 X 在页面查无此词：X 是需求文档的说法（「最新定位数据」），
    # 页面用的是别的词。断 X 必假失败，又不能就这么丢掉——取 X 里**页面真有的片段**
    # 来断（弱断言，注明是片段），一个片段都取不到才留 TODO。绝不臆造页面文案。
    if _VIEW_RE.search(src):
        from core.ui import page_evidence as _ev
        from core.ui import text_fragment as _tf
        if _ev.check(toks[0]) == "miss":
            frag = _tf.best(toks[0], min_len=3)
            if frag and frag != toks[0]:
                return (f'expect(page.locator("body")).to_contain_text("{_lit(frag)}")',
                        "weak",
                        f"「{toks[0]}」页面查无此词 → 弱断言：断页面实有片段「{frag}」")
            return (f"# TODO: 需人工补断言（「{toks[0]}」页面查无此词，也无可用片段）",
                    "todo", "文案无页面证据且取不到片段")
    return None
