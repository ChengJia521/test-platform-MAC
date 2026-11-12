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
    from core.generator import control_ground, expect_ground

    cases, gstat = expect_ground.ground(cases or [], project)
    cases, items, cstat = control_ground.scan(cases, project, requirement)
    return cases, items, [expect_ground.summary(gstat), control_ground.notice(cstat)]
