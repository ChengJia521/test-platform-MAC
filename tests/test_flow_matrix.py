# -*- coding: utf-8 -*-
"""核心流程层（V3.2 Step 2）的契约：一条流程 = 一条端到端用例。

这一层与其他补全层最大的不同是**输入是项目配置**而不是需求正文，所以测试要盯
两件事：配置读不出来时不能凭空造流程；配置写错（步骤与预期不等）时宁可丢掉也
不能产出一条对不上的用例——那是 8 维 C 维的硬 0 分项。
"""

from __future__ import annotations

import json
import os

from core.generator import flow_matrix as fx

BASE = [{"用例标题": "【正向】占位", "模块": "甲页面", "页面菜单": "甲页面",
         "测试步骤": "1、打开页面。", "预期结果": "1、页面加载完成。", "备注": ""}]


def _project(tmp_path, cfg: dict) -> str:
    """在临时目录里造一个项目配置，返回项目名（flow_matrix 按项目名去找）。"""
    proj = tmp_path / "data" / "projects" / "P1" / "config"
    proj.mkdir(parents=True, exist_ok=True)
    (proj / "flows.json").write_text(json.dumps(cfg, ensure_ascii=False),
                                     encoding="utf-8")
    return "P1"


def _cfg(steps: list[dict]) -> dict:
    return {"modules": [{"match": ["1.1", "甲页面"],
                         "flows": [{"title": "【正向】甲主流程", "priority": "P0",
                                    "pre": ["已登录。"],
                                    "steps": steps}]}]}


def _chapters(tmp_path, project, table):
    """在临时目录造项目章节库（含一张主流程表），无静态 flows.json。"""
    d = tmp_path / "data" / "kb" / "prd_baseline_chapters"
    d.mkdir(parents=True, exist_ok=True)
    ch = {"9.5.3": {"number": "9.5.3", "title": "（3）主流程",
                    "path": "需求 > FR-X-001 甲页面",
                    "text": "主数据维护流程：\n" + table}}
    (d / f"{project}.json").write_text(json.dumps(ch, ensure_ascii=False),
                                       encoding="utf-8")


_TABLE = ("| 步骤 | 操作者 | 操作 | 系统响应 |\n|---|---|---|---|\n"
          "| 1 | 运营 | 进入甲页面 | 加载列表 |\n"
          "| 2 | 运营 | 点击新增 | 打开弹窗 |")


def test_no_config_means_no_flow(tmp_path, monkeypatch):
    """项目既没配流程、也没有章节库就一条都不产——没有来源就没有业务路径可推。"""
    monkeypatch.setattr(fx, "_ROOT", str(tmp_path))
    rows, stat = fx.supplement("P_none", BASE)
    assert rows == [] and stat["flows"] == 0


def test_chapters_alone_produce_flow(tmp_path, monkeypatch):
    """核心机制：无静态 flows.json，章节库有主流程表也要自动产出（一类问题）。"""
    monkeypatch.setattr(fx, "_ROOT", str(tmp_path))
    _chapters(tmp_path, "P1", _TABLE)
    rows, stat = fx.supplement("P1", BASE)
    assert stat["added"] == 1 and stat["flows"] == 1
    assert rows[0]["模块"] == "甲页面"
    assert rows[0]["测试步骤"].count("\n") == 1


def test_prd_update_is_picked_up_next_generation(tmp_path, monkeypatch):
    """需求改了下次生成自动跟上——不靠人记得重跑导出脚本。"""
    monkeypatch.setattr(fx, "_ROOT", str(tmp_path))
    _chapters(tmp_path, "P1", _TABLE)
    fx.supplement("P1", BASE)
    updated = _TABLE + "\n| 3 | 运营 | 点击保存 | 提示成功 |"
    _chapters(tmp_path, "P1", updated)
    rows, _stat = fx.supplement("P1", BASE)
    assert rows[0]["测试步骤"].count("\n") == 2


def test_manual_flow_overrides_auto_same_module(tmp_path, monkeypatch):
    """静态 flows.json 是人工覆盖层：同名模块只出人工那一条，不重复。"""
    monkeypatch.setattr(fx, "_ROOT", str(tmp_path))
    _chapters(tmp_path, "P1", _TABLE)
    name = _project(tmp_path, _cfg([{"do": "手工步骤", "expect": "手工预期"}]))
    rows, stat = fx.supplement(name, BASE)
    assert stat["added"] == 1
    assert "手工步骤" in rows[0]["测试步骤"]


def test_flow_becomes_one_case_with_matched_module(tmp_path, monkeypatch):
    monkeypatch.setattr(fx, "_ROOT", str(tmp_path))
    name = _project(tmp_path, _cfg([
        {"do": "点击【查询】。", "expect": "结果区刷新，无报错。"},
        {"do": "点击【导出】。", "expect": "触发下载，文件类型为 csv。"},
    ]))
    rows, stat = fx.supplement(name, BASE)
    assert stat["added"] == 1
    c = rows[0]
    assert c["模块"] == "甲页面"          # 挂到已有用例的模块上，不新建重复 sheet
    assert c["优先级"] == "P0"
    assert c["测试步骤"].count("\n") == 1 and c["预期结果"].count("\n") == 1


def test_step_count_must_equal_expect_count(tmp_path, monkeypatch):
    """少一句预期的流程整条丢弃：步骤 3 条预期 2 条目，执行人无法判 PASS/FAIL。"""
    monkeypatch.setattr(fx, "_ROOT", str(tmp_path))
    name = _project(tmp_path, _cfg([
        {"do": "点击【查询】。", "expect": "结果区刷新。"},
        {"do": "点击【导出】。"},                       # 没有 expect
    ]))
    rows, stat = fx.supplement(name, BASE)
    assert rows == [] and stat["skipped"] == 1


def test_empty_step_is_dropped(tmp_path, monkeypatch):
    """空动作同样要拦：配置里漏写 do 会产出一条「1、」的空白步骤。"""
    monkeypatch.setattr(fx, "_ROOT", str(tmp_path))
    name = _project(tmp_path, _cfg([
        {"do": " ", "expect": "结果区刷新。"},
        {"do": "点击【导出】。", "expect": "触发下载。"},
    ]))
    rows, _stat = fx.supplement(name, BASE)
    assert rows == []


def test_flow_goes_first_in_its_module(tmp_path, monkeypatch):
    """流程用例必须排在模块最前：评审翻开 sheet 第一眼找主路径。"""
    monkeypatch.setattr(fx, "_ROOT", str(tmp_path))
    name = _project(tmp_path, _cfg(
        [{"do": "点击【查询】。", "expect": "结果区刷新。"}]))
    rows, _ = fx.supplement(name, BASE)
    merged = rows + BASE
    assert merged[0]["用例标题"] == "【正向】甲主流程"


def test_unmatched_chapter_is_skipped(tmp_path, monkeypatch):
    """本次没写用例的模块不补骨架：不硬塞进别的 sheet，也不凭空造模块。

    双文档局部生成时基线只做背景、不生成用例；给配置里每个模块都补一条
    【正向】主流程骨架，会在配额裁剪时挤掉模型写的细粒度用例。只给已有
    用例的模块补骨架（与 supplement docstring 一致）。
    """
    monkeypatch.setattr(fx, "_ROOT", str(tmp_path))
    cfg = {"modules": [{"match": ["9.9", "乙页面"], "flows": [
        {"title": "【正向】乙主流程", "steps": [
            {"do": "点击【查询】。", "expect": "结果区刷新。"}]}]}]}
    name = _project(tmp_path, cfg)
    rows, _ = fx.supplement(name, [{"模块": "甲页面", "用例标题": "x",
                                   "页面菜单": "", "测试步骤": "", "预期结果": "",
                                   "备注": ""}])
    assert rows == []


def _prd_docs(tmp_path, project, docs):
    d = tmp_path / "data" / "kb" / "prd_docs"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{project}.json").write_text(json.dumps(docs, ensure_ascii=False),
                                       encoding="utf-8")


def test_change_text_alone_produces_flow(tmp_path, monkeypatch):
    """槽B 粘贴文本里的主流程表（无章节库）也能抽出用例——变更段不再是盲区。"""
    monkeypatch.setattr(fx, "_ROOT", str(tmp_path))
    change = "甲页面\n新增流程：\n" + _TABLE
    _prd_docs(tmp_path, "P1", {"change_text": change})
    rows, stat = fx.supplement("P1", BASE)
    assert stat["added"] == 1 and stat["flows"] == 1
    assert "甲页面" in rows[0]["模块"]
    assert rows[0]["测试步骤"].count("\n") == 1


def test_change_file_text_is_also_scanned(tmp_path, monkeypatch):
    """上传 docx 存的 change_file_text 同样要能抽（合并两个变更键）。"""
    monkeypatch.setattr(fx, "_ROOT", str(tmp_path))
    _prd_docs(tmp_path, "P1", {"change_file_text": "甲页面：\n" + _TABLE})
    rows, _stat = fx.supplement("P1", BASE)
    assert rows and "进入甲页面" in rows[0]["测试步骤"]


def test_change_overrides_baseline_same_module(tmp_path, monkeypatch):
    """变更段与基线同模块时只出变更那一条：需求改了不能再按老流程测。"""
    monkeypatch.setattr(fx, "_ROOT", str(tmp_path))
    baseline = _TABLE + "\n| 3 | 运营 | 旧步骤 | 旧响应 |"
    _chapters(tmp_path, "P1", baseline)
    _prd_docs(tmp_path, "P1", {"change_text": "甲页面：\n" + _TABLE})
    rows, stat = fx.supplement("P1", BASE)
    assert stat["added"] == 1 and stat["flows"] == 1
    assert "旧步骤" not in rows[0]["测试步骤"]


def test_manual_config_still_overrides_change(tmp_path, monkeypatch):
    """人工静态 flows.json 优先级最高：同名模块只出人工那一条。"""
    monkeypatch.setattr(fx, "_ROOT", str(tmp_path))
    _prd_docs(tmp_path, "P1", {"change_text": "甲页面：\n" + _TABLE})
    name = _project(tmp_path, _cfg([{"do": "手工步骤", "expect": "手工预期"}]))
    rows, stat = fx.supplement(name, BASE)
    assert stat["added"] == 1
    assert "手工步骤" in rows[0]["测试步骤"]


def test_real_project_config_is_wellformed():
    """本项目的 flows.json：每条流程步骤与预期都齐全（配置坏了要当场发现）。"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, "data", "projects", "商用大数据", "config", "flows.json")
    if not os.path.exists(path):
        return
    cfg = json.load(open(path, encoding="utf-8"))
    assert cfg.get("modules"), "配置里没有 modules"
    for mod in cfg["modules"]:
        assert mod.get("match"), "每个模块都要有 match 关键词"
        for f in mod.get("flows") or []:
            assert f.get("title") and f.get("steps"), f"流程缺标题或步骤：{f}"
            for s in f["steps"]:
                assert s.get("do") and s.get("expect"), f"步骤缺 do/expect：{s}"
