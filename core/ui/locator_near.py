"""同名按钮「就近点击」helper（从 locator_click.py 拆出，单文件 ≤300 行）。

生成的脚本里与其余 locator 块共用同一命名空间：`_ready` / `_settle_click` /
`_loc_left_ms` 都由 locator_blocks 拼在同一个文件里，函数间直接调用。
"""

NEAR_HELPERS = '''

def _click_near(page, label, name) -> None:
    """同名按钮多处时按「就近」点：轨迹概要区「查看明细」在轨迹点数量/停车次数后各一个。

    真机 2026-10-29（test_22）：`get_by_role("button", name="查看明细")` 命中 2 个，
    strict 模式直接报错、一步也没走。这里按锚点（「停车次数」等统计标签）定位，不猜 nth。

    绝不静默：同名 >1 时一定发一条 warning（pytest 汇总里能看到），锚点取不到就退
    第一个并写明原因——「点了但可能点错」必须留痕，不能当成正常通过。
    """
    btns = page.get_by_role("button", name=name)
    try:
        total = btns.count()
    except Exception:                              # noqa: BLE001
        total = 0
    # ① 结构就近（优先）：锚点文本之后**文档顺序**的第一个同名按钮 = 该统计行自己的按钮。
    #    比包围盒稳——结果区是异步分块渲染的，两个「查看明细」不是同时出现，
    #    按 count 取 nth 会在「只渲染到第一个」时点错行（2026-10-29 真机 test_22
    #    点到了「轨迹点明细」而不是「停留明细」）。XPath 定位会跟着 DOM 变化重试。
    xp_list = (
        # 精确文本节点：`<span>轨迹点数量</span>` 这种自己就带文本
        "xpath=//*[normalize-space(text())='%s']"
        "/following::button[normalize-space(.)='%s'][1]" % (label, name),
        # 整段文本等于锚点：`<div class="stat"><span>轨迹点数量</span></div>` 这种
        # 外层容器没直接文本、text() 取不到，但 normalize-space(.) 正好等于锚点。
        # 真机 2026-10-29 test_84 就是栽在这（锚点被包了一层，XPath 全灭）。
        "xpath=//*[normalize-space(.)='%s']"
        "/following::button[normalize-space(.)='%s'][1]" % (label, name),
    )
    try:
        # 必须**等**锚点那一行出现再点：两个「查看明细」不是同时渲染的，
        # 真机 2026-10-29 复跑仍是刚点完【查询】就点，锚点行还没出来 →
        # 退化成「只有一个按钮」点到了轨迹点数量那个（弹窗是「轨迹点明细」）。
        near = None
        for xp in xp_list:
            cand = page.locator(xp).first
            try:
                cand.wait_for(state="visible", timeout=_loc_left_ms(8000))
                near = cand
                break
            except Exception:                      # noqa: BLE001  换下一种写法
                continue
        if near is None:                           # 两种写法都没等到 → 进降级
            raise LookupError("锚点两种写法均未命中")
        _ready(near).click()
        _settle_click(page)
        if total > 1:
            warnings.warn("「%s」共 %d 个同名按钮：按「%s」之后最近的按钮点"
                          % (name, total, label), UserWarning, stacklevel=2)
        return
    except AssertionError:
        warnings.warn("「%s」点击失败（按「%s」就近定位）：见上一条错误"
                      % (name, label), UserWarning, stacklevel=2)
        raise
    except Exception:                              # noqa: BLE001  退几何就近
        pass
    if total <= 1:
        warnings.warn("「%s」没有找到「%s」之后的同名按钮，退点唯一的一个"
                      % (name, label), UserWarning, stacklevel=2)
        _ready(btns.first).click()
        _settle_click(page)
        return
    idx, why = 0, "锚点未取到，退第一个"
    try:
        # 短超时：锚点不存在时默认等 30s，会把本步定位预算烧光，
        # 后面的 `_ready` 只拿到 1ms（run 182256 test_05 实测）。
        box = page.get_by_text(str(label), exact=False).first.bounding_box(
            timeout=3000)
        if box:
            best = None
            for i in range(min(total, 6)):
                bb = btns.nth(i).bounding_box()
                if not bb:
                    continue
                dist = abs(bb["y"] - box["y"]) + abs(bb["x"] - box["x"]) / 8
                if best is None or dist < best[0]:
                    best = (dist, i)
            if best:
                idx, why = best[1], "按包围盒取与「%s」最近的一个" % label
    except Exception as e:                         # noqa: BLE001  锚点不阻断动作
        why = "锚点定位失败（%s），退第一个" % str(e)[:60]
    warnings.warn("「%s」共 %d 个同名按钮：%s（点第 %d 个）"
                  % (name, total, why, idx + 1), UserWarning, stacklevel=2)
    _ready(btns.nth(idx)).click()
    _settle_click(page)
'''
