# -*- coding: utf-8 -*-
"""生成契约：一条用例 = 可执行场景，字段表能直译成操作。

背景：PRD 只有「功能说明 + 字段表 + 校验规则」（冷链 212/425 章有字段表、0 章有编号步骤），
生成器按需求条目 1:1 映射就会产出「访问 URL + 观察」这种无操作用例。契约必须钉住两点：
字段表的 UI 控件列能直译成步骤动作；URL 只能进前置，不能当步骤。
新增行同时受 §0.5 体积闸约束（cl100k ≤ 8499 tok，见 test_prompt_ondemand），
所以表述按最短可用写，不为解释扩写。
"""
from core.agents.case_agent import prompt_sections as P


def test_步骤契约含场景与URL约束():
    s1 = P.S1_FIELDS
    assert "一条用例 = 能独立跑完的场景" in s1
    assert "URL 只进前置" in s1


def test_字段表直译规则在契约里():
    s1 = P.S1_FIELDS
    assert "UI 控件" in s1 and "校验规则" in s1
    assert "不编控件名与文案" in s1


def test_预期句必须带可见细节且禁残句与填空():
    s1 = P.S1_FIELDS
    assert "每句必带可见细节" in s1
    assert "页面加载X" in s1 and "页面无报错提示" in s1


def test_write_scene_carries_cleanup():
    """写型场景要交代怎么把现场擦干净：I 维（清理完备）靠这句判。"""
    from core.agents.case_agent import prompt
    assert "写型场景末步带清理" in prompt.SYSTEM_PROMPT
