# -*- coding: utf-8 -*-
"""P0 占比体检：占比过高时给警示 + 列清单（2026-10-31）。

为什么要这层：P0 是「核心主流程/阻塞级」，一个模块里标一堆 P0 等于没有优先级——
执行侧无法判断先测哪条，排期也没法按风险取舍。但这属于**质量提示**而非硬门槛
（有的批次全是关键写路径，硬打回会逼模型乱降档），所以只统计 + 警示 + 列清单，
不拦截。

口径：
- 占比 = P0 条数 / 总条数，阈值默认 **30%**（`DEFAULT_LIMIT`），可按项目配置；
- 优先级归一沿用平台旧口径（高/中/低 → P0/P1/P2），脏数据不计入 P0；
- 清单只列标题（最多 30 条），供人工快速判断哪些该降档。

**阈值为什么从 20% 调到 30%**（2026-11-01）：人工金标准样本
（`data/eval/acceptance_cases/`，10 个场景 459 条）自身 P0 占 37.5%——真人写
用例时也把大量核心流程标 P0。20% 会让几乎每一批都报警示，警示一多就没人看，
反而失去提示作用。项目要更严就在自己的 `config/case_quality.json` 里写
`{"p0_ratio_limit": 0.2}`，改配置不改代码。
"""

from __future__ import annotations

# 项目级配置文件名与字段：{<项目>/config/case_quality.json: {"p0_ratio_limit": 0.3}}
CONFIG_NAME = "case_quality.json"
CONFIG_KEY = "p0_ratio_limit"

# 超过这个占比就警示（30%）。
DEFAULT_LIMIT = 0.30
# 兼容旧名：历史代码/测试按 P0_RATIO_LIMIT 取值，等价于默认阈值。
P0_RATIO_LIMIT = DEFAULT_LIMIT
_LIST_CAP = 30

_ALIAS = {"高": "P0", "中": "P1", "低": "P2"}


def limit_of(project: str = "") -> float:
    """该项目的 P0 阈值：读 `config/case_quality.json`，没配/坏配置用默认 30%。

    配置写错（>1 或 ≤0，例如把 30 写成了 30 而不是 0.3）时退回默认——
    这时宁可漏报也不要把整批都判成超标，否则用户只会以为平台坏了。
    """
    try:
        from core import project_config
        cfg = project_config.load(project, CONFIG_NAME, default=None) or {}
        raw = cfg.get(CONFIG_KEY)
        if raw is None:
            return DEFAULT_LIMIT
        val = float(raw)
    except Exception:                      # noqa: BLE001
        return DEFAULT_LIMIT
    return val if 0.0 < val <= 1.0 else DEFAULT_LIMIT


def tier(case: dict) -> str:
    """优先级归一：高/中/低 → P0/P1/P2；识别不了原样返回。"""
    raw = str(case.get("优先级", "") or "").strip()
    return _ALIAS.get(raw, raw)


def analyze(cases: list[dict], limit: float | None = None,
            project: str = "") -> dict:
    """统计 P0 占比并给出结论。

    阈值优先级：显式 `limit` > 项目配置 > 默认 30%。
    返回 {total, p0, ratio, limit, over, titles, summary}：
    over=True 表示超阈值（调用方据此在自检 sheet / 报告里出警示）。
    """
    lim = float(limit) if limit is not None else limit_of(project)
    rows = [c for c in (cases or []) if isinstance(c, dict)]
    total = len(rows)
    p0_rows = [c for c in rows if tier(c).upper() == "P0"]
    p0 = len(p0_rows)
    ratio = (p0 / total) if total else 0.0
    over = bool(total) and ratio > lim
    titles = [str(c.get("用例标题", "") or "").strip()[:60] for c in p0_rows][:_LIST_CAP]
    summary = (f"P0 {p0}/{total} 条，占比 {ratio * 100:.1f}%"
               f"（阈值 {lim * 100:.0f}%）"
               + ("——占比偏高，请复核是否把常规功能也标成了 P0" if over
                  else "——占比正常"))
    return {"total": total, "p0": p0, "ratio": round(ratio, 4),
            "limit": lim, "over": over, "titles": titles,
            "summary": summary}


def warning_lines(res: dict) -> list[str]:
    """给「说明与覆盖自检」/报告用的警示文案行（未超阈值返回空列表）。"""
    if not res.get("over"):
        return []
    lines = ["【警示】P0 用例占比超过 %.0f%%，请复核优先级分布：%s"
             % (float(res.get("limit") or DEFAULT_LIMIT) * 100,
                res.get("summary") or "")]
    titles = res.get("titles") or []
    if titles:
        lines.append("P0 清单（共 %d 条，最多列 %d 条）：%s"
                     % (res.get("p0", 0), _LIST_CAP, "；".join(titles)))
    return lines
