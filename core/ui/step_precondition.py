"""前置句与下载句（从 `step_patterns.py` 拆出，单文件 ≤300 行约定）。

两类句子在这里，都是「跑子集时暴露出来的真机坑」：

**前置句（0.1 / 0.2 / 0.3）** —— 用例只写「已经有一个导出任务」，却不写怎么造，
平台 0 造数能力造不出来。这里不装作点了导出，而是明确复用环境已有任务 / 真重进：
- 0.1 `发起…导出后退出平台/等待后台执行` → 打开「下载中心」核对已有任务（#95/96/98）
- 0.2 `重新登录进入平台…` → 真 `_goto` 重进（沿用登录态），再翻剩下半句（#98）
- 0.3 `下载该已完成文件/点击该文件的下载操作` → 面板没开先开 + `expect_download`
  + 行内图标精确 CSS（#94）

**下载句（3）** —— `下载模板/文件` → `expect_download` 骨架；按钮名取不到就落 TODO，
绝不拿整句当按钮名去点（会白等 4 个 role 的超时）。

依赖只出不进：续翻剩余片段走调用方的 `ctx` 回调（step_patterns._ChainCtx）。
"""

from __future__ import annotations

import re

from core.ui import selectors as _sel
from core.ui.data_files import _quote
from core.ui.step_click import click_line as _click_line
from core.ui.step_lexicon import _DOWNLOAD_RE, _L, _R
from core.ui.syntax_guard import cmt
from core.ui.value_extract import is_noisy as _noisy


def pre_sentences(s: str, ctx) -> bool:
    """前置句三条规则：命中返回 True（已往 ctx.out 里写好语句）。"""
    # 0.1) 「发起实时定位信息导出后退出平台」「发起导出任务后等待后台执行」：
    #      用例的前置条件是「已经有一个导出任务」，但「前置条件」列是空的，页面动作
    #      又落在单卡详情页（0 造数能力造不出来）。这里不能装作点了导出——改为
    #      **复用环境里已有的导出任务**：打开「下载中心」核对任务存在，注释写清楚。
    #      （#95/#96/#98 三条同源，2026-10-29 收官统一口径）
    if re.search(r"发起.{0,12}(?:导出|下载)(?:任务)?", s) and re.search(
            r"退出|停留|等待|后台|不关闭", s):
        ctx.out.append(cmt("前置数据：复用环境中已有的导出任务（本平台 0 造数，"
                           "用例前置条件列未给出造数步骤）——改为打开「下载中心」核对"))
        ctx.out.append("    _open_download_center(page)")
        return True
    # 0.2) 「重新登录进入平台并打开「下载中心」」：要真离开再进来，否则「离开平台后
    #      重新进入」这个验证点等于没测。_goto 沿用登录态重进，再翻剩下半句。
    if re.search(r"重新(?:登录|进入)", s):
        ctx.out.append("    _goto(page)  # 重新进入平台（沿用登录态，等价于离开后再进）")
        ctx.chain(re.sub(r"重新(?:登录|进入)(?:平台|系统|网站)?", "", s))
        return True
    # 0.3) 「下载该已完成文件」「点击该文件的下载操作」：下载中心每行是**无字图标**
    #      按钮（button.download-item__action--download）。不能用 _click_named("下载")：
    #      语义链会先命中浮动按钮 fab（aria-label=打开下载中心，含「下载」二字），
    #      点下去只是把面板**关掉**，download 事件永远不来（run 20261029-181225
    #      test_10/test_14 实测 30s 超时）。改为精确 CSS + 面板未开才点 fab。
    #      probe_stage8_download 实证：直点该 CSS → download 事件立刻触发。
    if (re.search(r"下载(?:该|此|这个|这条|已)", s)
            or re.search(r"点击.{0,10}下载操作", s)):
        ctx.out.append("    _open_download_center(page)  # 面板没开才点（fab 是开关）")
        # 「间隔后再次点击」：第一次下载刚结束就点，行内按钮还处在收尾态，点了
        # 不会触发 download 事件 → 30s 超时（run 20261029-190539 test_94 实测；
        # probe_stage8_download 里两次点击之间隔了 1.5s 就正常）。按语义补等待。
        if re.search(r"再次|第二次|重复|间隔|多次", s):
            ctx.out.append("    page.wait_for_timeout(2000)"
                           "  # 等上一次下载收尾（「间隔后再次点击」）")
        ctx.out.append("    with page.expect_download() as _dl:")
        ctx.out.append('        _ready(page.locator('
                       '"button.download-item__action--download").first).click()'
                       "  # 行内下载图标（无文本）")
        ctx.out.append('    _dl.value.save_as("下载结果.xlsx")  # 保存路径按需调整')
        return True
    # 0.4) 造数/准备句：「准备一个导入文件，将该列填为X」——不是页面动作。
    #      曾被字段分支误译成 _fill(page, "将该列", "PRD")：字段名是从句式
    #      碎片里抠的，绝不能当真。统一转数据准备注释，随数据文件一并准备。
    #      含「上传/点击/选择」的模板句是**真上传动作**（「上传模板后填写数据」），
    #      必须让给后面的上传分支，这里不拦。
    if (re.search(r"模板", s) and re.search(r"填写|留空", s)
            and not re.search(r"上传|点击|选择", s)
            or re.match(r"(?:准备|构造|制作|新建)(?:一个)?(?:导入|数据|测试|上传|模板)", s)):
        ctx.out.append(cmt(f"数据准备（写入上传数据文件，随数据文件一并准备）: {s}"))
        return True
    # 0.5) 「保持「X」未选择」：明确声明**不操作**该字段，注释保留语义。
    m = re.match(rf"保持\s*[{_L}]([^{_L}{_R}]{{1,20}})[{_R}]\s*(?:为)?"
                 r"(?:未选择|未填写|未勾选|空|不变|默认值?)", s)
    if m:
        ctx.out.append(cmt(f"保持「{m.group(1)}」不操作（条件步骤，由断言侧核对状态）"))
        return True
    # 0.6) 「尝试对其执行删除操作」：动作是「删除」，剥掉「尝试/对其/操作」包装，
    #      失败语义（被拦截/不允许）由预期句的断言侧承载。
    m = re.match(r"(?:尝试|试着)(?:对其)?执行\s*(.{1,12}?)\s*操作$", s)
    if m and m.group(1).strip() and not _noisy(m.group(1)):
        ctx.out.append(_click_line(m.group(1).strip(), step=s))
        ctx.chain(s[m.end():])
        return True
    # 0.7) 「在「下载中心」找到状态为「数据处理中」的文件」：先打开区域（点击 X，
    #      下载中心等场所名由 step_click 特判走安全入口），「找到Y」的定位条件
    #      不是控件动作，禁止拿 Y 去猜控件名——留给后续步骤/断言核对。
    m = re.match(rf"在\s*[{_L}]([^{_L}{_R}]{{1,20}})[{_R}]\s*(?:中|里)?\s*找到(.+)", s)
    if m and not _noisy(m.group(1)):
        ctx.out.append(_click_line(m.group(1), step=s))
        ctx.out.append(cmt(f"定位条件：{m.group(2)[:36]}"
                           "（找到即视为前置达成，由后续步骤核对）"))
        return True
    return False


def download_sentences(s: str, ctx) -> bool:
    """3) 下载模板/文件 → expect_download 骨架；裸「下载…」落 TODO。"""
    m = _DOWNLOAD_RE.search(s)
    if m:
        # 按钮名优先取含「下载/模板/文件」的引号段（页面名引号段不抢）。
        segs = [x for x in re.findall(rf"[{_L}]([^{_L}{_R}]{{1,20}})[{_R}]", s)
                if not _noisy(x)]
        hits = [x for x in segs if any(w in x for w in ("下载", "模板", "文件"))]
        # 「下载完成后打开csv文件核对表头」「用Excel打开下载的模板」是数据核对，
        # 不是页面按钮：别拿整句当按钮名去点（会白等 4 个 role 的超时）。
        raw = m.group(0).strip()
        if not hits and (len(raw) > 8
                         or re.search(r"完成|后|打开|核对|查看|该|的", raw)):
            ctx.chain_prefix(s[:m.start()])
            ctx.out.append(cmt(f"TODO 手工补充: 下载步骤未写明按钮名，需人工补 "
                               f"expect_download 与真实按钮（原步骤：{s}）"))
            return True
        name = (hits[-1] if hits else (segs[-1] if segs else m.group(0))).strip()
        todo = "" if segs else "  # TODO: 请确认按钮名与保存路径"
        ctx.chain_prefix(s[:m.start()], strip_bracketed=True)
        # 有映射表就与点击同一套分层：不猜 button，未命中的走多 role 兜底并标 low-conf。
        # 没表也不再用 `get_by_role('button', …)` 裸猜——统一语义链 + 等待。
        hit = _sel.take(name, "click") is not None
        if not hit and _sel.current() is not None:
            _sel.classify("low-conf", "下载按钮未在映射表命中，已按多 role 兜底",
                          name, "click")
        click = (f"        _click_named(page, {_quote(name)})"
                 f"{'' if hit else '  # low-conf: 下载按钮未在映射表命中'}\n")
        ctx.out.append("    with page.expect_download() as download_info:\n" + click +
                       f"    download_info.value.save_as({_quote(name)}){todo}")
        ctx.chain(s[m.end():])
        return True
    if re.match(r"下载", s):
        ctx.out.append(cmt(f"TODO: 下载需 expect_download，建议人工补（原步骤：{s}）"))
        return True
    return False


__all__ = ["pre_sentences", "download_sentences"]
