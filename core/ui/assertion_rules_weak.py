"""确定性断言的弱断言/数据依赖类分支（从 assertion_rules 拆出）。

只放「真值依赖数据或渲染过程」的一组规则；一个都没命中返回 None，由
assertion_rules 的主链继续（顺序即语义）。共同点：这些预期的字面量在页面上
要么不出现（过程态/画布内渲染/value），要么随数据变（条数）→ 一律弱断言，
真值留给人工按截图回填，绝不臆造选择器或文案。
"""

from __future__ import annotations

import re

from core.ui.assertion_tokens import _TIP_EXCLUDE, _TIP_RE, _VIEW_RE

# 「进入…详情页，展示X」：X 是结果区字段，有没有数据由环境决定 → 弱断言。
_DETAIL_DATA_RE = re.compile(r"进入[^，。；]{0,12}详情页[，,]?\s*(?:展示|显示)")

__all__ = ["weak_branch"]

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


def weak_branch(src: str, toks: list[str], neg: bool,
                step: str = "") -> tuple[str, str, str] | None:
    """弱断言/数据依赖类规则，命中返回 (断言, 类别, 说明)，未命中返回 None。"""
    # 条数统计类真值（校验/通过/未通过/查询 N 条）：弹窗文案带空格，且数字与用例
    # 预期常不一致（模板实际行数 ≠ 用例写死数）→ 数字断死必假失败。
    # 弱断言「弹窗出现」，条数真值留给人工按截图回填。
    if re.search(r"校验数据\s*\d+\s*条|共?\s*校验\s*\d+\s*条"
                 r"|(?:字段校验)?通过\s*\d+\s*条|未通过条数为\s*\d+|未通过\s*\d+\s*条", src):
        return ('expect(page.get_by_text("数据校验")).to_be_visible(timeout=15000)', "weak",
                "校验统计在「数据校验」弹窗（共校验N条，通过/未通过…）；"
                "数字与用例预期不一致，真值待人工确认")
    if re.search(r"(?:批量)?查询\s*\d+\s*条|统计批量查询", src):
        return ('expect(page.get_by_text("查询结果反馈")).to_be_visible(timeout=180000)', "weak",
                "查询统计在「查询结果反馈」弹窗（共查询N条，成功查询M条），异步查询完成才出现；"
                "实测串行查询 >30s，等待放宽到 180s；数字真值待人工确认")
    # 「先展示过渡提示，返回后进入详情页」：过渡态是过程动画，页面上没有这句文案。
    # 真实可验证点 = 查询确实出了结果 → 等结果区出现（跨度大时较慢，180s）。
    if re.search(r"过渡(?:提示|页面|状态)", src):
        # 批量场景的过渡不落结果统计区（结果在反馈弹窗里）→ 按上下文分两种真值。
        if re.search(r"批量|上传|开始查询", str(step or "")):
            return ('expect(page.get_by_text("查询结果反馈")).to_be_visible(timeout=180000)',
                    "weak", "「过渡提示」是过程态（页面无此文案）→ 弱断言：等批量查询结果反馈")
        return ('expect(page.locator("body")).to_contain_text("总里程", timeout=180000)',
                "weak", "「过渡提示」是过程态（页面无此文案）→ 弱断言：结果区出轨迹统计")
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
        return (f'_expect_any_text(page, "{tok}"{extra}, "暂无")', "weak",
                f"数据依赖：结果区需给出反馈（「{tok}」或空态「暂无…」）")
    hit = _track_canvas(src)
    if hit:
        return hit
    # 「展示/显示 X」而 X 在页面查无此词：X 是需求文档的说法（「最新定位数据」），
    # 页面用的是别的词。断 X 必假失败，又不能就这么丢掉——取 X 里**页面真有的片段**
    # 来断（弱断言，注明是片段），一个片段都取不到才留 TODO。绝不臆造页面文案。
    if _VIEW_RE.search(src):
        from core.ui import page_evidence as _ev
        from core.ui import text_fragment as _tf
        if _ev.check(toks[0]) == "miss":
            frag = _tf.best(toks[0], min_len=3)
            if frag and frag != toks[0]:
                return (f'expect(page.locator("body")).to_contain_text("{frag}")',
                        "weak",
                        f"「{toks[0]}」页面查无此词 → 弱断言：断页面实有片段「{frag}」")
            return (f"# TODO: 需人工补断言（「{toks[0]}」页面查无此词，也无可用片段）",
                    "todo", "文案无页面证据且取不到片段")
    # 「提示「X」」类：真值是「出现了错误反馈」，不是那句文档措辞。有证据就断文案
    # （精确、能抓文案回归）；无证据说明页面根本没这么写 → 断结构（错误区域可见）。
    # 只认「有快照但查无此词」（miss）：没侦察的项目（none）不动，免得不自信地降级。
    if _TIP_RE.search(src) and not _TIP_EXCLUDE.search(src):
        from core.ui import page_evidence as _ev
        if _ev.check(toks[0]) == "miss":
            return ("_expect_error_region(page)", "weak",
                    f"提示类文案「{toks[0]}」页面查无此词 → 断结构：错误提示区域可见")
    return None
