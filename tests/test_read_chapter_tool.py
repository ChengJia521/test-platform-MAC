"""read_chapter 工具 + 反模板纪律 自验证（纯逻辑，不联网不调模型）。

背景：Agent 曾把「模板导入型」功能套成万能查询模板（写成「输入多辆车牌号
查询」），根因是 prompt 没有反模板纪律、且 parse_prd_chapters 只回标题
不回正文，模型只能凭印象写。这里锁住两点：正文可回读 + 纪律在 prompt 里。
"""
import json
import os
import sys

import pytest

sys.path.insert(0, ".")
from core.agents.case_agent import graph, tools

# 3.1.1.2 类「文件导入校验型」章节的操作链锚点（取自真实需求文档
# 「多车实时位置查询」一节，正文转写进 fixture 供确定性验证）。
CHAIN_ANCHORS = [
    "下载", "Excel 模板", "模板上传数据超100行", "车牌号", "车牌颜色",
    "字段校验通过条数", "未通过条数", "行号", "校验失败原因",
    "【开始查询】禁用", "【重新上传】",
]

MAIN = {
    "3.1.1.2": {
        "title": "多车实时位置查询（批量导入）",
        "text": (
            "功能说明：提供【批量查询】入口，用户可下载 Excel 模板，"
            "批量录入车牌号、车牌颜色后导入，完成系统校验与查询结果返回。\n"
            "【表1】\n"
            "| 功能点 | 说明 |\n|---|---|\n"
            "| 模版下载 | .xlsx 文件；模板字段：车牌号（必填）、车牌颜色（必选）；"
            "模板上传控制：单次 ≤ 100行；若单次上传数据超100行，"
            "则上传后只解析前100行数据，并提示：模板上传数据超100行，"
            "当前仅成功解析前100行数据； |\n"
            "| 模板字段校验 | 上传后由后端校验：（1）车牌号：省级简称+地市字母+5位/6位号；"
            "（2）车牌颜色：蓝色/黄色/黄绿色；页面统计字段校验通过条数与未通过条数；"
            "若文件中无数据填充，提示：文件中未检测到查询对象信息，请重新上传；"
            "若字段校验均为未通过，则【开始查询】禁用（置灰显示）；"
            "未通过数据以列表展示行号、车牌号、车牌颜色、校验失败原因； |\n"
            "| 查询结果返回 | 【重新上传】返回文件上传页面；【开始查询】触发批量查询； |"
        ),
        "table_count": 1,
        "body_len": 0,
    },
    "3.1.1.3": {"title": "单一车辆查询", "text": "输入车牌号后点击【查询】。",
                "table_count": 0, "body_len": 0},
}

BASELINE = {
    "3.1.1.2": {
        "title": "多车实时位置查询（基线版）",
        "text": "基线：提供【批量查询】入口，下载 Excel 模板后导入。",
        "table_count": 1, "body_len": 0,
    },
}


@pytest.fixture
def kb(tmp_path, monkeypatch):
    """把 _KB_DIR 指到 tmp：read_chapter 走 _load_kb 的模块级路径。"""
    d = tmp_path / "kb"
    d.mkdir()
    # 主需求章节缓存仍是单文件；基线章节按项目分文件（项目名为空 → _shared）
    json.dump(MAIN, open(d / "prd_chapters.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    base = d / "prd_baseline_chapters"
    base.mkdir()
    json.dump(BASELINE, open(base / "_shared.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    monkeypatch.setattr(tools, "_KB_DIR", str(d))
    return d


# ------------------------------------------------ 规则 1：main 回读完整正文
def test_read_chapter_main_returns_full_text(kb):
    out = json.loads(tools.read_chapter.func("3.1.1.2"))
    assert out["ok"] is True
    assert out["number"] == "3.1.1.2"
    assert out["title"] == MAIN["3.1.1.2"]["title"]
    assert out["table_count"] == 1
    for kw in CHAIN_ANCHORS:
        assert kw in out["text"], f"正文缺少操作链锚点：{kw}"


# ------------------------------------------- 规则 2：baseline 源 + 号不存在
def test_read_chapter_baseline_source(kb):
    out = json.loads(tools.read_chapter.func("3.1.1.2", source="baseline"))
    assert out["ok"] is True and "基线版" in out["title"]
    assert "下载 Excel 模板" in out["text"]


def test_read_chapter_unknown_number_returns_list(kb):
    out = json.loads(tools.read_chapter.func("9.9.9"))
    assert out["ok"] is False and "不存在" in out["error"]
    avail = {x["number"] for x in out["available"]}
    assert {"3.1.1.2", "3.1.1.3"} <= avail
    assert out["available"][0].get("title")


def test_read_chapter_bad_source_and_empty_kb(kb):
    bad = json.loads(tools.read_chapter.func("3.1.1.2", source="hist"))
    assert bad["ok"] is False and "main / baseline" in bad["error"]
    os.remove(kb / "prd_chapters.json")
    empty = json.loads(tools.read_chapter.func("3.1.1.2"))
    assert empty["ok"] is False and "为空" in empty["error"]


# ------------------------------------- 规则 3：导入型正文可支撑整条操作链
def test_import_type_chain_anchors_complete(kb):
    """正/用例步骤要沿「下载→上传→校验→结果→置灰→重传」展开，
    前提是回读正文里这些环节都在——缺一个模型就只能编。"""
    out = json.loads(tools.read_chapter.func("3.1.1.2"))
    chain = ["下载", "上传", "字段校验", "行号", "校验失败原因",
             "【开始查询】禁用", "【重新上传】"]
    missing = [c for c in chain if c not in out["text"]]
    assert not missing, f"操作链缺失环节：{missing}"
    # 反模板红线：导入型功能的正文绝不能被写成车牌号直查
    assert "输入车牌号后点击【查询】" not in out["text"]


# --------------------------------------- 规则 4：注册与 prompt 纪律到位
def test_read_chapter_registered_and_graph_intact():
    names = [t.name for t in graph.TOOLS]
    assert names == ["parse_prd_chapters", "read_chapter", "search_prd",
                     "kb_search", "page_fields", "page_texts", "write_cases",
                     "quality_gate", "export_cases"]
    # build_agent 能编译 = ToolNode 接受新工具、图结构没坏（不调模型）
    graph.build_agent(max_iterations=1)
    # 原 5 个工具签名不能被动过
    import inspect
    assert list(inspect.signature(
        tools.parse_prd_chapters.func).parameters) == ["source"]
    assert list(inspect.signature(
        tools.write_cases.func).parameters)[0] == "cases_json"


def test_prompt_has_anti_template_discipline():
    # 读全量正文：双文档模式自 2026-11-01 起按需注入，常规正文里没有它。
    from core.agents.case_agent.prompt import SYSTEM_PROMPT_FULL as p
    # 新节：反模板纪律
    assert "反模板纪律" in p and "先判类型" in p
    for t in ("条件查询型", "文件导入校验型", "表单提交型", "列表浏览型"):
        assert t in p, f"缺少功能类型：{t}"
    assert "输入多条业务编号后点查询" in p      # 反例红线原文（已改为项目无关表述）
    assert "下载模板/上传文件/字段校验" in p     # 链式展开红线
    assert "禁止合并成一条通用用例" in p
    assert "`read_chapter`" in p               # 记不准就回读
    # 工作流程第 1 步已改为：解析 → read_chapter 精读 → 再查库生成
    wf = p[p.index("工作流程"):p.index("停止条件")]
    assert "read_chapter" in wf and "parse_prd_chapters" in wf
    # 双文档规则原句不能被顺延编号改坏（存量断言）
    assert "本次发版改动" in p and "绝不为它全量生成用例" in p
