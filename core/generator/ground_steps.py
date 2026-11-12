"""交付链的「事实落地」两步：预期具体化 + 控件名出处校验。

抽成独立模块的两个原因：`delivery_pipeline.py` 已贴着 300 行预算；这两步
将来也会被别的交付形态（接口稿、精简稿）复用，不该埋在一条链路里。
"""

from __future__ import annotations

__all__ = ["apply"]


def apply(cases: list[dict], project: str,
          requirement: str = "") -> tuple[list[dict], list[dict], list[str]]:
    """返回 (用例, 待澄清条目, 留痕文本)。

    - 预期具体化：只在原句尾部追加有出处的判据；追加后仍不可判定的不落地。
    - 控件名出处：只查**操作入口名**，查不到就标缺口并登记，不删用例。
    """
    from core.generator import control_ground, data_recovery, expect_ground, expect_vague

    cases, gstat = expect_ground.ground(cases or [], project)
    # 空话预期（「页面元素正常」这类没有可核对对象）→ 澄清清单；不改用例内容、
    # 不动步骤↔预期对应，只把「哪几句判不了」如实登记出来。
    v_items, vstat = expect_vague.scan(cases)
    # 写类用例补「数据恢复」备注：验证完要还原，不留脏数据（不改步骤/预期）。
    cases, rstat = data_recovery.apply(cases)
    cases, items, cstat = control_ground.scan(cases, project, requirement)
    items = list(v_items) + list(items)
    return cases, items, [expect_ground.summary(gstat),
                          expect_vague.summary(vstat),
                          data_recovery.summary(rstat),
                          control_ground.notice(cstat)]
