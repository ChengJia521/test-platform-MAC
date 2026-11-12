"""A~I 通用覆盖矩阵（查漏测真源）：触发器 → 必测项 → 缺口判定。

为什么单独做这一层（2026-11-12）：此前所有指标都停在「预期能不能翻成断言」
（可判定率），回答不了「这个模块该有的异常/边界/权限有没有写」。V3.2 的
`universal_coverage_matrix.md` 正是干这件事的——九个维度，每维先看**触发器**
是否出现，出现就必须有测试点，否则登记待澄清。

与 `dimensions.py` 的分工（两者不重叠、不可互替）：
- `dimensions`（N/B/T/E/A/D/I/S 八维）管**单条用例覆盖了什么缺陷类型**，
  服务于优先级门禁（P0 要八维齐）；
- 本模块（A~I 九维）管**模块该有的测试点有没有写**，服务于查漏测。
  同一条用例会同时命中两层，这是正常的：一层看个体、一层看群体。

判定口径（刻意保守，宁可漏报不误报）：
1. **触发器**只看模块内全部用例的文本（标题+步骤+预期）。命中任一词 = 该维
   在本模块激活。取不到 PRD 原文时，这是唯一可复核的依据——不猜需求。
2. **必测项**每项有一组信号词。模块内任意用例命中即算该项已覆盖。
3. **缺口 = 触发器激活 且 该项 0 命中**。缺口只说明「这批用例里找不到」，
   不等于「产品有缺陷」，也不自动变成用例——先登记，由人定。
4. H（接口契约）需 OpenAPI、I（非功能）默认不开，两者一律按「未触发」处理，
   不给假缺口。

零业务词：词表全是通用测试语汇，换项目不改一行。
"""

from __future__ import annotations

import re

__all__ = ["DIMS", "DIM_ORDER", "audit", "block", "summary"]

DIM_ORDER = ("A", "B", "C", "D", "E", "F", "G", "H", "I")


def _w(*words: str) -> tuple[str, ...]:
    return tuple(words)


# 每维：中文名 / 触发器词 / 必测项 [(项名, 信号词)]
DIMS: dict[str, dict] = {
    "A": {
        "name": "数据输入与校验",
        "trigger": _w("输入框", "文本框", "必填", "字段", "录入", "填写", "下拉",
                      "选择框", "参数", "表单"),
        "items": (
            ("必填为空被拦截", _w("必填", "为空", "不填", "未填", "必录")),
            ("边界值 trio", _w("边界", "最大", "最小", "上限", "下限", "临界")),
            ("格式非法", _w("格式", "非法", "不合法", "后缀", "扩展名", "校验")),
            ("超长/空串/纯空白", _w("超长", "超出", "空字符串", "纯空白", "空值",
                              "过长", "字符数")),
            ("唯一性", _w("重复", "已存在", "唯一", "不可重复")),
            ("枚举取值", _w("枚举", "选项", "字典", "取值范围")),
        ),
    },
    "B": {
        "name": "列表与查询",
        "trigger": _w("列表", "查询", "筛选", "搜索", "分页", "排序", "表格",
                      "展示", "检索"),
        "items": (
            ("有数据正常展示", _w("展示", "显示", "列表", "数据")),
            ("无数据空态", _w("空态", "暂无", "无数据", "没有数据", "空列表")),
            ("过滤条件生效", _w("筛选", "过滤", "条件", "仅")),
            ("分页", _w("分页", "下一页", "页码", "条/页", "共")),
            ("关键词搜索命中/不命中", _w("搜索", "查询", "关键词", "不命中")),
        ),
    },
    "C": {
        "name": "鉴权与角色",
        # 权限类需求不是每个模块都有；只在文本出现权限语汇时才算触发，
        # 否则会给每个页面都造一个「越权」缺口（实测会虚报一整轮）。
        "trigger": _w("权限", "角色", "登录", "未登录", "会话", "token", "授权",
                      "越权", "无权", "鉴权"),
        "items": (
            ("已登录可用/未登录被拦", _w("未登录", "登录", "跳转", "拦截", "401")),
            ("角色无权限被拒", _w("无权限", "403", "无权", "越权", "拒绝")),
            ("越权访问他人数据", _w("越权", "他人", "其他角色", "其他用户")),
        ),
    },
    "D": {
        "name": "资源标识",
        "trigger": _w("详情", "编辑", "修改", "删除", "按 ID", "主键", "编号"),
        "items": (
            ("不存在 ID 的处理", _w("不存在", "无此", "已删除", "404", "查无")),
            ("写后读一致", _w("一致", "回显", "再次查看", "查得", "详情")),
            ("删除后不可见", _w("删除后", "不可见", "不再展示", "已移除")),
        ),
    },
    "E": {
        "name": "时间与状态",
        "trigger": _w("时间", "状态", "启用", "停用", "开始", "结束", "生效",
                      "有效期", "定时"),
        "items": (
            ("状态合法迁移", _w("启用", "停用", "状态", "切换", "变更")),
            ("非法状态迁移被拒", _w("非法", "不允许", "拒绝", "不可", "禁止")),
            ("时间区间/边界", _w("开始时间", "结束时间", "起止", "早于", "区间")),
        ),
    },
    "F": {
        "name": "重复与一致性",
        "trigger": _w("提交", "保存", "新增", "创建", "导入", "上传", "点击"),
        "items": (
            ("重复提交幂等", _w("重复提交", "重复点击", "连点", "连续点击", "幂等",
                          "只新增", "仅新增", "只生成")),
            ("两次更新以最后一次为准", _w("修改", "更新", "最后一次", "覆盖")),
            ("并发", _w("并发", "同时", "多用户")),
        ),
    },
    "G": {
        "name": "错误与可用性",
        "trigger": _w("校验", "提示", "报错", "失败", "异常", "拦截"),
        "items": (
            ("错误信息指明字段", _w("提示", "文案", "指明", "字段", "错误信息")),
            ("无堆栈/敏感信息泄露", _w("堆栈", "异常信息", "泄露", "脱敏")),
            ("下游不可用时降级", _w("超时", "不可用", "降级", "失败", "无响应")),
        ),
    },
    # H / I 需要外部输入（OpenAPI、性能 SLA），默认不判定，避免造缺口。
    "H": {"name": "接口契约", "trigger": (), "items": ()},
    "I": {"name": "非功能", "trigger": (), "items": ()},
}


def _text(case: dict) -> str:
    """判定用全文：标题 + 步骤 + 预期 + 备注。"""
    return "\n".join(str(case.get(k) or "") for k in
                     ("用例标题", "测试步骤", "预期结果", "备注")).lower()


def _hit(text: str, words: tuple[str, ...]) -> bool:
    return any(w in text for w in words)


def audit(cases: list[dict]) -> list[dict]:
    """逐模块查漏测，返回每模块一行的结果。

    模块 = 交付稿的一个 sheet。行结构：
    `{module, count, dims: {A: {on, hit: [...], miss: [...], rate}}, ...}`
    `on` 是触发器是否激活；`miss` 是激活但 0 命中的必测项。
    """
    groups: dict[str, list[dict]] = {}
    for c in cases or []:
        mod = str(c.get("模块") or c.get("_module") or "").strip() or "(未分模块)"
        groups.setdefault(mod, []).append(c)
    out: list[dict] = []
    for mod, rows in groups.items():
        blob = "\n".join(_text(c) for c in rows)
        row = {"module": mod, "count": len(rows), "dims": {}}
        for code in DIM_ORDER:
            spec = DIMS[code]
            on = bool(spec["trigger"]) and _hit(blob, spec["trigger"])
            hit, miss = [], []
            for item, words in spec["items"]:
                (hit if _hit(blob, words) else miss).append(item)
            if not on:
                hit, miss = [], []
            row["dims"][code] = {"on": on, "hit": hit, "miss": miss,
                                 "rate": (len(hit) / len(spec["items"])) if on else 0.0}
        out.append(row)
    return out


def summary(rows: list[dict]) -> dict:
    """汇总：触发维度数、缺口项总数、按维度分组的缺口计数。"""
    per_dim = {c: {"on": 0, "miss": 0, "items": 0} for c in DIM_ORDER}
    total_miss = 0
    for r in rows:
        for code, d in r["dims"].items():
            if not d["on"]:
                continue
            per_dim[code]["on"] += 1
            per_dim[code]["miss"] += len(d["miss"])
            per_dim[code]["items"] += len(d["hit"]) + len(d["miss"])
            total_miss += len(d["miss"])
    return {"modules": len(rows), "miss_total": total_miss, "per_dim": per_dim}


def block(rows: list[dict], limit: int = 30) -> str:
    """Markdown 打勾表（贴交付文档末尾用，对齐 V3.2 Step 6 格式）。"""
    lines = ["## 通用覆盖矩阵自检（A~I）", "",
             "| 模块 | " + " | ".join(f"{c} {DIMS[c]['name']}" for c in DIM_ORDER) + " |",
             "|---|" + "---|" * len(DIM_ORDER)]
    for r in rows[:limit]:
        cells = []
        for code in DIM_ORDER:
            d = r["dims"][code]
            if not d["on"]:
                cells.append("未触发")
            elif d["miss"]:
                cells.append("缺 %d 项" % len(d["miss"]))
            else:
                cells.append("已覆盖")
        lines.append("| %s | %s |" % (r["module"], " | ".join(cells)))
    if len(rows) > limit:
        lines.append("| …（共 %d 个模块） |" % len(rows) + " |" * len(DIM_ORDER))
    return "\n".join(lines)


def gaps(rows: list[dict]) -> list[tuple[str, str, list[str]]]:
    """缺口清单：[(模块, 维度, 缺的必测项)]，按缺项数降序。"""
    out = []
    for r in rows:
        for code in DIM_ORDER:
            d = r["dims"][code]
            if d["on"] and d["miss"]:
                out.append((r["module"], code, d["miss"]))
    out.sort(key=lambda x: -len(x[2]))
    return out
