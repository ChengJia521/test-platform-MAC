"""系统提示词的按需注入与体积闸门（2026-11-01 瘦身）。

两件事必须同时成立，缺一不可：
1. **规则不能少**：每个口径锚点在「需要它的时候」必须出现；
2. **常规路径不能臃肿**：单文档生成不该背着双文档/单条补生成两节，
   否则模型要在两套无关规则之间分神，系统提示词也白涨 500 多字符。

第 2 条以前没人守，结果提示词一路涨到 9554 字符（靠人工记「别再加了」是靠不住的），
这里用字符上限把它钉住。
"""

from __future__ import annotations

from core.agents.case_agent import prompt as P

# 常规路径（单文档）体积上限。2026-11-01 瘦身后约 8200；2026-11-02 加「3.2 设计方法」
# 一节（401 字符，七种方法与三条硬纪律）后 8648。方法节是**常驻**规则（每次生成都要），
# 不属于「该按需注入」的东西，所以上限抬到 8800 并留约 150 余量。
# 2026-11-03 加「预期结果三条硬要求」（G11 守卫的写作侧，约 150 字符）后 8801：
# 预期表述是**每条用例都涉及**的常驻约束，不属于按需注入内容，上限抬到 8850。
# 2026-11-03 晚加 `page_texts`（页面实测提示文案）的常驻指引，约 250 字符后 9103：
# 提示文案同样是**每条异常/边界用例都涉及**的常驻口径，而且模型不看到指针就不会去查
# 这个工具（工具 docstring 只在它决定调用时才起作用），所以不能改成按需注入，抬到 9130。
# 再涨就要认真想：是不是又往常驻正文里塞了只对少数需求有用的内容。
MAX_CHARS_CORE = 9130
# 全量（含两节按需内容）上限，原 9554；2026-11-02 加方法节后 9187，抬到 9400；
# 2026-11-03 同上（+page_texts）后 9642，抬到 9670。
MAX_CHARS_FULL = 9670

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
    core_len = len(P.SYSTEM_PROMPT)
    full_len = len(P.SYSTEM_PROMPT_FULL)
    assert core_len <= MAX_CHARS_CORE, f"常规提示词 {core_len} 字符，超过上限 {MAX_CHARS_CORE}"
    assert full_len <= MAX_CHARS_FULL, f"全量提示词 {full_len} 字符，超过上限 {MAX_CHARS_FULL}"
    # 截断式瘦身：按需两节确实占了一定体积，说明确实没有常驻
    assert full_len - core_len > 400


def test_default_and_project_overlay_still_work():
    assert P.build_system_prompt("") == P.SYSTEM_PROMPT
    # 不传 requirement 也不该带上按需节（老调用点行为不变）
    assert "双文档模式" not in P.build_system_prompt("")
