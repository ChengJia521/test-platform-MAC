"""系统提示词的按需注入与体积闸门（2026-11-01 瘦身）。

两件事必须同时成立，缺一不可：
1. **规则不能少**：每个口径锚点在「需要它的时候」必须出现；
2. **常规路径不能臃肿**：单文档生成不该背着双文档/单条补生成两节，
   否则模型要在两套无关规则之间分神，系统提示词也白涨 500 多字符。

第 2 条以前没人守，结果提示词一路涨到 9554 字符。2026-11-22 起权威口径改为
cl100k token ≤ 8499（AGENTS.md §0.5，用户授权定稿），字符数只是旧代理指标；
本测试按权威口径计 token，避免两个口径打架造成假红灯。
"""

from __future__ import annotations

import tiktoken

from core.agents.case_agent import prompt as P

# §0.5 形式闸权威口径：SYSTEM_PROMPT cl100k token ≤ 8499（2026-11-22 实测基线）。
# 旧字符上限 9130/9670 是 2026-11-03 定的代理值，口径改成 token 后一直没同步，
# 导致 CORE 9716 字符（8499 tok）被误判为红灯。全量基线 9003 tok 为当前实测值。
MAX_TOKENS_CORE = 8499
MAX_TOKENS_FULL = 9003
_ENC = tiktoken.get_encoding("cl100k_base")

_DUAL_REQ = "【本次发版改动 · 本次测试重点】新增导出按钮，支持按时间筛选。"
_PLAIN_REQ = "车辆查询支持按车牌号查询实时位置，展示车牌、定位时间、经纬度。"


def test_plain_requirement_skips_optional_sections():
    text = P.build_system_prompt("", _PLAIN_REQ)
    assert "双文档模式" not in text
    assert "单条补生成模式" not in text
    # 常驻的硬口径一个都不能少（2026-11-16：八维全覆盖/四类残留检查点已换成上界口径，
    # 它们是 3876 条的直接来源，不能再作为锚点守着）
    for anchor in ("矩阵是评审尺子", "每模块每类 ≤2 条", "一条用例只验证一个校验规则",
                   "写操作禁止标 P2", "反模板纪律", "图片里的规格不算需求"):
        assert anchor in text, anchor


def test_three_question_selfcheck_carried():
    """V3.2 检查点三问写进 Agent 主链提示词：写时就自检，不依赖写完被硬闸拦。"""
    text = P.build_system_prompt("", _PLAIN_REQ)
    for anchor in ("过三问", "换执行人能照做"):
        assert anchor in text, anchor


def test_dual_doc_section_injected_only_when_marked():
    for mark in ("本次发版改动", "完整需求 · 背景基线"):
        text = P.build_system_prompt("", f"需求：{mark} 新增导出按钮")
        assert "双文档模式" in text, mark
        assert "绝不为它全量生成用例" in text, mark
    assert "双文档模式" not in P.build_system_prompt("", _PLAIN_REQ)


def test_single_repair_mode_injected_only_when_marked():
    text = P.build_system_prompt("", "请单条补生成：用例「批量上传-非法后缀」")
    assert "单条补生成模式" in text
    assert "打回原因是最优先级修正指令" in text
    assert "单条补生成模式" not in P.build_system_prompt("", _PLAIN_REQ)


def test_both_marks_together_keep_both_sections():
    text = P.build_system_prompt("", "本次发版改动：X；单条补生成：用例A")
    assert "双文档模式" in text and "单条补生成模式" in text


def test_section_numbering_survives_skipped_sections():
    """跳过第九节不能让后面「按第十节核对」这类交叉引用错位。"""
    text = P.build_system_prompt("", _PLAIN_REQ)
    assert "## 九、" not in text
    assert "## 十、落库前覆盖自检清单" in text
    assert "按第十节逐项核对" in text
    assert "## 十三、停止条件" in text


def test_prompt_size_is_capped():
    core_tok = len(_ENC.encode(P.SYSTEM_PROMPT))
    full_tok = len(_ENC.encode(P.SYSTEM_PROMPT_FULL))
    assert core_tok <= MAX_TOKENS_CORE, f"常规提示词 {core_tok} tok，超过 §0.5 基线 {MAX_TOKENS_CORE}"
    assert full_tok <= MAX_TOKENS_FULL, f"全量提示词 {full_tok} tok，超过基线 {MAX_TOKENS_FULL}"
    # 截断式瘦身：按需两节确实占了一定体积，说明确实没有常驻
    assert full_tok - core_tok > 400


def test_default_and_project_overlay_still_work():
    assert P.build_system_prompt("") == P.SYSTEM_PROMPT
    # 不传 requirement 也不该带上按需节（老调用点行为不变）
    assert "双文档模式" not in P.build_system_prompt("")
