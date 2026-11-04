"""通用性红线两类配置的 schema 校验（业务词基线 / 边界特征词）。

为什么单独一个文件：这两份配置判的是**平台有没有串味**（把某个项目的业务对象
写进通用层），与「某个 JSON 格式对不对」不是一回事，放一起读代码时能一眼分开。
同时它们把 registry_schema 顶到了 300 行上限外——拆开比硬塞合理。

口径：baseline（业务词账本）只许减不许增，所以 0 命中的记账行也算错（那是没清
干净的僵尸条目）；边界特征词只放通用技术口径，业务对象进项目配置。
"""

from __future__ import annotations

__all__ = ["validate_business_words", "validate_trace_boundary",
           "validate_recon_keywords"]


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def validate_business_words(data) -> list[str]:
    """业务词基线：{"words": [词], "scope": [目录], "baseline": {文件: 命中数}}。

    这份账本是通用性红线的唯一抓手，写坏了闸就形同虚设（比如 baseline 值写成
    字符串，比较时抛异常被 except 吞掉 → 永远绿）。所以三类都要管类型。
    """
    if not isinstance(data, dict):
        return ["业务词基线必须是对象"]
    errs: list[str] = []
    for k in ("words", "scope"):
        v = data.get(k)
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            errs.append("%s 必须是字符串数组" % k)
    base = data.get("baseline", {})
    if not isinstance(base, dict):
        errs.append("baseline 必须是 文件路径→命中数 的对象")
    else:
        for f, n in base.items():
            if not (_is_int(n) and n > 0):
                errs.append("baseline[%s] 必须是正整数（0 命中不该记账）" % f)
    return errs


def validate_trace_boundary(data) -> list[str]:
    """边界特征词：{"keywords": [词]}——命中即标 boundary，不计覆盖缺口。"""
    if not isinstance(data, dict):
        return ["边界特征词必须是对象"]
    kw = data.get("keywords")
    if not isinstance(kw, list) or not all(isinstance(x, str) for x in kw):
        return ["keywords 必须是字符串数组"]
    errs = ["keywords[%d] 是空串" % i for i, x in enumerate(kw) if not x.strip()]
    unknown = [k for k in data if k not in ("keywords", "_comment")
               and not k.startswith("_")]
    if unknown:
        errs.append("未知字段：%s（合法字段 keywords）" % "、".join(sorted(unknown)))
    return errs


def validate_recon_keywords(data) -> list[str]:
    """侦察收录优先词：{"keywords": [词]}——平台已有界面动作词，这里只补本项目名词。

    为什么要分开：收录超量时「先保哪些控件」的顺序会影响映射表内容，业务名词写在
    平台层等于默认所有项目都长这样，换个域就串味；放进项目配置才是「这个项目的事实」。
    """
    if not isinstance(data, dict):
        return ["收录优先词必须是对象"]
    kw = data.get("keywords")
    if not isinstance(kw, list) or not all(isinstance(x, str) for x in kw):
        return ["keywords 必须是字符串数组"]
    errs = ["keywords[%d] 是空串" % i for i, x in enumerate(kw) if not x.strip()]
    unknown = [k for k in data if k not in ("keywords", "_comment")
               and not k.startswith("_")]
    if unknown:
        errs.append("未知字段：%s（合法字段 keywords）" % "、".join(sorted(unknown)))
    return errs
