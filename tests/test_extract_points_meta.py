# -*- coding: utf-8 -*-
"""元信息识别：用一份「没参与调参」的第三方 PRD 固化判据（2026-12-04）。

这份样本是构造的通用形态（封面表 + 修订记录 + 真实功能章节），与任何真实
项目都无关：以后改 doc_meta / extract_points 的判据都要先过它。
"""

from __future__ import annotations

import io
import os

from core.generator import traceability as tr

_FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures",
                        "prd_third_party_meta.md")


def _points() -> list[str]:
    return [p["text"] for p in tr.extract_points(
        io.open(_FIXTURE, encoding="utf-8").read())]


def test_cover_table_and_revision_log_excluded():
    texts = _points()
    joined = "\n".join(texts)
    for meta in ("产品 / 项目名称", "文档名称 /", "文档版本 / V2.1",
                 "文档状态 / 评审中", "创建日期 / 2025-03-11",
                 "关联需求单", "V2.1 / 2025-04-02", "【表2】修订记录"):
        assert meta not in joined, "元信息被当成需求点：%s" % meta


def test_real_requirements_survive():
    """10 条「看起来像元信息、实际是需求」的行必须全部保留。"""
    texts = "\n".join(_points())
    for req in ("仓库名称 / 长度不超过 128 字",
                "状态 / 审核中不可编辑",
                "派发规则 / 按巡检计划生成任务",
                "责任人 / 必须从当前部门用户中选择",
                "任务说明 / 最多 500 个字符",
                "拍照要求 / 至少上传 1 张现场照片",
                "提交限制 / 同一任务不可重复提交",
                "附件 / 不超过 10 个文件",
                "检测值 / 数值，保留 1 位小数",
                "后台任务每日 02:00 归档 90 天前的巡检记录。"):
        assert req in texts, "真实需求被误杀：%s" % req


def test_extract_points_is_stable():
    assert len(_points()) == len(_points())
