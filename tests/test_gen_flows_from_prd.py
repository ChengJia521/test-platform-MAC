# -*- coding: utf-8 -*-
"""PRD 主流程表 → flows.json 抽取器的契约。共享机制，不含项目业务词。

抽取逻辑已收进 core.generator.flow_matrix.extract()；这里测它本身，以及脚本
薄封装调用同一份逻辑。端到端自动产出（无静态 flows.json）在 test_flow_matrix。
"""

from __future__ import annotations

import json

from core.generator import flow_matrix as fx


def _chapters(table: str, label: str = "主数据维护流程：") -> dict:
    return {"9.5.3": {"number": "9.5.3", "title": "（3）主流程",
                      "path": "需求 > FR-X-001 示例模块",
                      "text": label + "\n【表1】\n" + table}}


TABLE = ("| 步骤 | 操作者 | 操作 | 系统响应 |\n"
         "|---|---|---|---|\n"
         "| 1 | 运营 | 进入示例模块 | 加载列表 |\n"
         "| 2 | 运营 | 点击新增 | 打开弹窗 |")


def test_extract_builds_one_flow_from_table():
    mods = fx.extract(_chapters(TABLE))["modules"]
    assert len(mods) == 1
    m = mods[0]
    assert m["module"] == "示例模块"
    assert m["match"] == ["9.5", "示例模块"]
    f = m["flows"][0]
    assert f["title"] == "【正向】示例模块-主数据维护流程"
    assert f["priority"] == "P0"
    assert [s["do"] for s in f["steps"]] == ["进入示例模块", "点击新增"]
    assert [s["expect"] for s in f["steps"]] == ["加载列表", "打开弹窗"]


def test_chapter_without_recognized_columns_is_skipped():
    bad = "| 步骤 | 说明 |\n|---|---|\n| 1 | 无操作列 |"
    assert fx.extract(_chapters(bad))["modules"] == []


def test_extracted_flow_feeds_flow_matrix(tmp_path, monkeypatch):
    """整条链路：章节库 → 配置 → flow_matrix 产出可执行的端到端用例。"""
    mods = fx.extract(_chapters(TABLE))["modules"]
    cases = [{"模块": "示例模块", "页面菜单": "示例模块", "用例标题": "占位",
              "测试步骤": "", "预期结果": "", "备注": ""}]
    p = tmp_path / "data" / "projects" / "T" / "config"
    p.mkdir(parents=True, exist_ok=True)
    (p / "flows.json").write_text(json.dumps({"modules": mods}, ensure_ascii=False),
                                  encoding="utf-8")
    monkeypatch.setattr(fx, "_ROOT", str(tmp_path))
    rows, stat = fx.supplement("T", cases)
    assert stat["added"] == 1
    assert rows[0]["用例标题"] == "【正向】示例模块-主数据维护流程"
    assert rows[0]["测试步骤"].count("\n") == 1
    assert rows[0]["预期结果"].count("\n") == 1
