"""薄输入体检：缺什么如实列什么，不崩、不编、不假装能跑。

为什么单独成模块（2026-11-12）：换项目验收时，薄输入项目（只有一句需求）会在
生成入口直接退出码 2，报「请先上传需求」——这既没告诉人到底缺几样，也没给
可执行的下一步。缺输入是常态（分模块提测、需求只给一段），入口该做的是把缺口
一次列清，而不是让人反复试错。
"""

from __future__ import annotations

import json
import os

__all__ = ["scan", "report"]


def _project_dir(project: str) -> str:
    root = os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    return os.path.join(root, "data", "projects", project)


def scan(project: str) -> list[str]:
    """返回缺口清单（空列表=四要素齐）。只读，不改任何数据。"""
    gaps: list[str] = []
    # 1) 需求：已解析章节是 --from-plan / --units 的前提
    try:
        from core.generator import chapter_scope
        if not chapter_scope.load_chapters(project):
            gaps.append("需求原文未解析（生成会缺章节；可先 --prd <整份需求> 走整份生成）")
    except Exception:                          # noqa: BLE001  读不到就按缺处理
        gaps.append("需求原文未解析（章节缓存不可读）")
    # 2) 环境侦察：没有页面事实，枚举/列头/约束一律退回 PRD 口径
    try:
        from core.ui import selector_map
        pages = selector_map.pages(project)
        if not pages:
            gaps.append("环境侦察无页面事实（枚举/列头/输入约束都用不上，先跑 recon）")
    except Exception:                          # noqa: BLE001
        gaps.append("环境侦察不可读（selector_map 读取失败）")
    # 3) 环境档案：真实地址/账号/数据池，前置条件与数据构造都依赖它
    env = os.path.join(_project_dir(project), "config", "env_profile.json")
    if not os.path.isfile(env):
        gaps.append("环境档案缺失（data_sets 真实数据没有，前置只能写通用口径）")
    else:
        try:
            with open(env, encoding="utf-8") as fh:
                data = json.load(fh)
            if not (data.get("data_sets") or {}):
                gaps.append("环境档案没有 data_sets（真实测试数据未登记）")
        except (OSError, ValueError):
            gaps.append("环境档案不可读（JSON 损坏）")
    # 4) 待澄清台账：不是前置条件，但缺了会丢掉上一轮的答复
    ledger = os.path.join(_project_dir(project), "pending_questions.json")
    if not os.path.isfile(ledger):
        gaps.append("待澄清台账不存在（历史答复无法复用，首次运行可忽略）")
    return gaps


def report(project: str, gaps: list[str] | None = None) -> str:
    """人读的体检报告。"""
    items = scan(project) if gaps is None else gaps
    if not items:
        return f"输入体检：项目「{project}」四要素齐全（需求/侦察/环境档案/台账）"
    body = "\n".join(f"  - {g}" for g in items)
    return f"输入体检：项目「{project}」缺 {len(items)} 项：\n{body}"
