"""测试数据守卫：识别「测试人员录入的测试值」，使其不被误判为「页面文案缺失」而落 TODO。

为什么需要（2026-11-12）：断言翻译层把引号里的字面量当作「页面上应出现的文案/控件名」，
过证据闸时发现页面静态快照里没有，就判 TODO。但「测试目录A」「测试按钮B」
「沪BD17935-测试勿动」这类是**测试人员按格式规则合成的录入值**（零编造，符合平台造数口径），
正确断言是「页面显示该录入值」，而非「页面查无此词」。

判据只认形态（零项目词）：
① 默认形态：字面量含「测试」（测试按钮A / 测试外链 / 沪BD17935-测试勿动 都算录入值）；
② 常见合成标识：车牌 / 手机号 / 邮箱 / 编号流水（这些在 value 规则未必收口，这里兜底）；
③ 项目可在 config/test_data_patterns.json 追加本项目专属形态（适配层，零核心项目词）。
"""
from __future__ import annotations

import json
import os
import re

# 默认形态：零项目词，任何项目都适用的「测试数据」识别习惯。
# 用 list[Pattern]，项目追加的也并入，顺序无所谓（任一命中即认领）。
_DEFAULT: list[re.Pattern] = [
    re.compile(r"测试"),                       # 任何含「测试」的录入值
    re.compile(r"^[\u4e00-\u9fff][A-Z][A-Z0-9]{4,6}$"),  # 车牌：省份+字母+4~6位
    re.compile(r"^1[3-9]\d{9}$"),             # 手机号
    re.compile(r"@"),                          # 邮箱
    re.compile(r"[A-Za-z]{2,}\d{4,}"),         # 字母编号/流水号
]

_cache: dict[str, list[re.Pattern]] = {}


def _cur_project() -> str:
    try:
        from core.ui import assertion_cache as _c
        cur = _c.current()
        return getattr(cur, "project", "") if cur is not None else ""
    except Exception:                          # noqa: BLE001
        return ""


def _patterns(project: str) -> list[re.Pattern]:
    proj = project or _cur_project()
    if proj in _cache:
        return _cache[proj]
    pats = list(_DEFAULT)
    try:
        from core.ui import selector_map
        safe = selector_map.safe_project(proj)
        from core import project_config
        p = os.path.join(project_config.project_dir(safe),
                         "config", "test_data_patterns.json")
        if os.path.isfile(p):
            d = json.load(open(p, encoding="utf-8"))
            for pat in (d.get("patterns") or []):
                try:
                    pats.append(re.compile(pat))
                except re.error:
                    pass
    except Exception:                          # noqa: BLE001  无配置不报错
        pass
    _cache[proj] = pats
    return pats


def match(literal: str, project: str = "") -> bool:
    """这个引号字面量是不是「测试人员录入的测试值」。

    是 → 断言层应断「页面显示该值」，不该因静态快照查无此词落 TODO。
    否 → 交给上游正常证据闸处理。
    """
    lit = str(literal or "").strip()
    if not lit or len(lit) > 60:
        return False
    for pat in _patterns(project):
        if pat.search(lit):
            return True
    return False
