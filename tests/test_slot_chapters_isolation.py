# -*- coding: utf-8 -*-
"""回归：槽A 章节 / Agent 工具章节源，绝不泄漏上一个项目的全局存量。

这是 2026-11-07 暴露的项目隔离 bug 的锁闸：换项目时，上一个项目的基线章节
（车辆 / 轨迹 / 历史…）不能因为「回退全局存量」或「main 源直读全局单文件」而
混进新项目的需求与生成上下文（违反零编造 / 项目隔离红线）。
"""
import json
import sys

import pytest

sys.path.insert(0, ".")

from core import kb_store
import web.app2 as app
from core.agents.case_agent import tools


def test_slot_chapters_never_falls_back_to_global(monkeypatch, tmp_path):
    """`_slot_chapters` 对没有自己基线的新项目必须返回 {}，绝不读全局 prd_chapters.json。"""
    monkeypatch.setattr(kb_store, "KB_DIR", str(tmp_path))
    # 全局存量里是上一个项目的章节
    json.dump({"3.1": {"title": "上一个项目的章节", "text": "车辆实时位置查询…"}},
              open(tmp_path / "prd_chapters.json", "w", encoding="utf-8"))
    assert app._slot_chapters("全新项目") == {}


def test_read_chapter_default_source_is_baseline(monkeypatch, tmp_path):
    """read_chapter 默认 source 是 baseline（按项目分文件），不读别的项目的全局单文件。"""
    monkeypatch.setattr(kb_store, "KB_DIR", str(tmp_path))
    monkeypatch.setattr(tools, "_KB_DIR", str(tmp_path))
    # 全局存量：上一个项目的章节
    json.dump({"3.1": {"title": "上一个项目的章节", "text": "车辆实时位置查询…"}},
              open(tmp_path / "prd_chapters.json", "w", encoding="utf-8"))
    # 新项目自己的基线（按项目分文件）
    kb_store.save_kb("prd_baseline_chapters", "新项目",
                     {"2.1": {"title": "新项目的章节", "text": "读者证登录…"}})
    tools.set_context(project="新项目")
    try:
        out = json.loads(tools.read_chapter.func("2.1"))   # 不传 source → 默认 baseline
        assert out["ok"] and out["title"] == "新项目的章节"
        # 上一个项目的章节号在 baseline 里不存在 → 不会泄漏
        leak = json.loads(tools.read_chapter.func("3.1"))
        assert leak["ok"] is False
    finally:
        tools.set_context(project="")


def test_load_chapters_main_without_context_reads_global(monkeypatch, tmp_path):
    """无项目上下文（独立调试 / 旧 admin 入口）`main` 仍直读全局单文件，行为不退化为空。"""
    monkeypatch.setattr(kb_store, "KB_DIR", str(tmp_path))
    monkeypatch.setattr(tools, "_KB_DIR", str(tmp_path))
    json.dump({"3.1": {"title": "全局章节", "text": "x"}},
              open(tmp_path / "prd_chapters.json", "w", encoding="utf-8"))
    tools.set_context(project="")
    assert tools._load_chapters("main").get("3.1", {}).get("title") == "全局章节"
