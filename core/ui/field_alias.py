"""字段别名表：同一个数据字段在页面上叫什么，是**项目事实**，不进通用代码。

来源：config/vocab_alias.json 的 `field_alias` 节（与 row_alias 同文件）。
    {"field_alias": {"文档写的字段名": ["页面真实叫法A", "页面真实叫法B"]}}

消费场景（都走 `aliases()`）：
- 断言生成：预期写「字段甲更新为…」而页面字段另有叫法——直接断文档措辞
  100% 假失败，改断「任一别名可见」（_expect_any_text，弱断言）；
- 详情数据分支：进入详情页展示X → X 及其别名都算「结果区有反馈」。

纪律：`use("")`（或项目无配置）= 空表，生成产物与历史版本逐字节一致；
别名是「同一字段两种叫法」的真值映射，同名键项目侧声明即权威。
"""

from __future__ import annotations

__all__ = ["use", "aliases", "current"]

_TABLE: dict[str, list[str]] = {}


def use(project: str = "") -> None:
    """重载字段别名表（项目无配置 = 空表，零变化）。"""
    global _TABLE
    try:
        from core import project_config as _pc
        from core import registry_schema as _rs
        ov = _pc.load(project, "vocab_alias.json", None, cache=False) or {}
        errs = _rs.validate_vocab("alias", ov)
        if errs:
            raise ValueError("vocab_alias.json 不合规：%s" % ";".join(errs))
        raw = ov.get("field_alias") or {}
    except Exception:                        # noqa: BLE001  坏配置按空表，不炸生成
        raw = {}
    _TABLE = {str(k): [str(a) for a in (v or []) if str(a).strip()]
              for k, v in raw.items() if str(k).strip()}


def aliases(name: str) -> list[str]:
    """一个字段名的页面别名（可能为空）。"""
    return list(_TABLE.get(str(name or "").strip()) or [])


def current() -> dict[str, list[str]]:
    """当前表（只读快照，给诊断/测试用）。"""
    return {k: list(v) for k, v in _TABLE.items()}
