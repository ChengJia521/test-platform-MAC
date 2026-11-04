"""「尝试点击」辅助：边界用例里**预期就该点不到**的动作要容忍失败。

病史（2026-10-29 收官，run 20261029-202019 test_05 步骤03）：
用例「尝试勾选第6辆车的显隐开关」，预期是「第6辆无法勾选，地图仍显示5条」。
产品上限「至多 5 条轨迹同时上图」→ 第 6 个开关根本不可点，
`_ready(...).click()` 干等 15 秒抛 AssertionError，整条用例挂在一个
**预期就该失败**的动作上。动作层必须容错，判定交给断言（或【待确认】留人工）。

只放这一个函数：不要拿它包所有点击——「点了没反应」在正常步骤里就是缺陷，
必须让 `_ready()` 炸出来，不能被 `_try_click` 静默吞掉。
"""

TRY_HELPERS = '''
def _try_click(loc, timeout_ms: int = 6000) -> bool:
    """点得到就点、点不到返回 False（**不抛**）。仅用于「尝试/试勾选」这类边界步骤。"""
    try:
        loc.wait_for(state="visible", timeout=timeout_ms)
        loc.click(timeout=timeout_ms)
        return True
    except Exception:                          # noqa: BLE001  边界尝试，失败即结论
        return False


def _skip_if_done(page, name) -> bool:
    """【查看结果】专用闸门：等异步查询结束（或已经不需要点），返回 True = 别点了。

    两件事，缺一件就会误判：
    ① **目的已达成**就别再点。反馈弹窗关闭后按钮随之消失，而结果列表已经在了。
       真机 run 20261029-210009 / 221005 / 223013 test_52 —— 步骤 05 刚断言
       「查看结果」可见，步骤 06 真正点的时候弹窗已被自动关闭，`_click_named`
       走完整条降级链报「找不到可点击的查看结果」，可页面早就进了结果列表。
       判据是结果列表标题文本（真机「实时位置结果列表 / 历史轨迹结果列表」）。
    ② **查询还在跑**就先等。反馈弹窗里「数据结果查询中，请稍后...」时按钮是
       disabled，`_ready()` 判禁用态直接抛、降级链也点不动 ——
       run 20261029-224405 test_54 截图就是这个态（批量实时位置 20 辆车要点时间），
       报「找不到可点击的查看结果」，其实只是等得不够久。最多等 120 秒。
    """
    if str(name) != "查看结果":
        return False
    for _ in range(120):            # 1 秒一格，最多 120 秒；用 wait_for_timeout 计时，
        try:                        # 生成脚本里不需要 import time
            if _result_list_up(page):
                print("[locator] 查看结果：结果列表已出现，跳过点击"
                      "（反馈弹窗已自动关闭）")
                return True
            btn = page.get_by_role("button", name="查看结果")
            for i in range(min(btn.count(), 3)):
                one = btn.nth(i)
                if one.is_visible() and one.is_enabled():
                    return False        # 可以点了：交给降级链
        except Exception:               # noqa: BLE001
            return False
        page.wait_for_timeout(1000)
    return False


def _result_list_up(page) -> bool:
    """结果列表页是否已经在了（只有这时的【查看结果】才是多余的）。"""
    lst = page.get_by_text("结果列表")
    for i in range(min(lst.count(), 4)):
        if lst.nth(i).is_visible():
            return True
    return False


'''

__all__ = ["TRY_HELPERS"]
