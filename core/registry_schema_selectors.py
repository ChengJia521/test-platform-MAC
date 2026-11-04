"""选择器侦察表/注册表的 schema 校验（从 registry_schema 拆出）。

拆出来的原因不是「代码烂」，而是**单文件 300 行上限**：这个文件要新增
业务词基线 / 边界特征词两类配置的校验，不腾地方就只能不校验（现状正是如此——
config/business_words.json 与 config/trace_boundary.json 一直没进 validate_file）。
选择器两表共用同一套条目锚点判据，天然是一组，先搬这一组最省事。

调用方仍然 `from core import registry_schema as rs`，门面在那边重新导出。
"""

from __future__ import annotations

import re

__all__ = ["validate_selector_entry", "validate_selector_page",
           "validate_selector_registry"]

_LOCATOR_KEYS = ("css", "role", "id", "placeholder", "cls", "text")

_KINDS = ("det", "llm", "weak", "todo")


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)



def _bad_entry(name: str, e) -> list[str]:
    """一个选择器条目的公共校验（侦察表与注册表共用）。"""
    errs: list[str] = []
    where = "条目「%s」" % name
    if not isinstance(e, dict):
        return ["%s必须是对象，实际 %s" % (where, type(e).__name__)]
    if not any(e.get(k) for k in _LOCATOR_KEYS):
        errs.append("%s没有任何定位锚点（需 %s 之一）"
                    % (where, "/".join(_LOCATOR_KEYS)))
    if "count" in e and not (_is_int(e["count"]) and e["count"] >= 0):
        errs.append("%s count 必须是非负整数" % where)
    if e.get("role") and not isinstance(e["role"], str):
        errs.append("%s role 必须是字符串" % where)
    return errs


def validate_selector_entry(name: str, e) -> list[str]:
    return _bad_entry(name, e)


def validate_selector_page(data) -> list[str]:
    """侦察表（一页一文件）：{元素名: {role/name/css/…}}，`_meta` 豁免。"""
    if not isinstance(data, dict):
        return ["侦察表必须是对象，实际 %s" % type(data).__name__]
    errs: list[str] = []
    for k, v in data.items():
        if k.startswith("_"):
            continue
        errs.extend(_bad_entry(str(k), v))
    return errs


def validate_selector_registry(data) -> list[str]:
    """选择器注册表：键 `路径::动作:目标`，值同侦察表条目（多一个 target）。"""
    if not isinstance(data, dict):
        return ["注册表必须是对象，实际 %s" % type(data).__name__]
    errs: list[str] = []
    key_re = re.compile(r"^.+::.+:.+$")
    for k, v in data.items():
        if not key_re.match(str(k)):
            errs.append("注册表键「%s」不符合 `路径::动作:目标` 格式" % k)
            continue
        errs.extend(_bad_entry(str(k), v))
    return errs

