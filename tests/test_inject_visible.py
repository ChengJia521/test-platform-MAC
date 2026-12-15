# -*- coding: utf-8 -*-
"""注入可观测性回归（2026-11-05 对齐实验暴露）。

此前的缺陷：打回反哺/页面事实/环境档案/用例库/需求对齐这批 `[...]` 注入行挂在
state 上，不会出现在任何 stream chunk 里——页面进度与 CLI 日志**从不显示**它们。
效果只能靠生成产物间接推断（对齐实验里 B 组确实守了边界，但日志看不到注入段），
而「看不到注入了什么」与「没注入」在排障时无法区分。

测两件事：① 首轮指令真的带对齐段（注入进得去）；② 注入行经 on_step 与返回
steps 双通道可见（日志看得到）。假 app 打桩，不调模型。
"""
from __future__ import annotations

import shutil
from unittest import mock

from core import project_config as pc
from core.agents.case_agent import graph_run as gr
from core.generator import align as al

P = "__inject_visible__"


class _FakeApp:
    def __init__(self):
        self.seen_first_msg = ""

    def stream(self, state, config):
        self.seen_first_msg = state["messages"][0][1]
        return iter([{"model": {"messages": []}}])

    def invoke(self, state, config):
        raise AssertionError("on_step 非空时不该走 invoke")


def test_align_injected_and_logged():
    al.save(P, {"g_scope": "只测录入校验", "g_core": "编码唯一",
                "g_criteria": "重复被拦", "g_extra": ""})
    fake = _FakeApp()
    seen: list[str] = []
    try:
        with mock.patch.object(gr, "build_agent", lambda n: fake):
            out = gr.run_impl("测试需求：编码必填且唯一。", project=P, kind="ui",
                              on_step=lambda e: seen.extend(e), max_iterations=1)
        # ① 注入进得去：首轮 user 指令带对齐段
        assert "需求对齐结论" in fake.seen_first_msg
        # ② 日志看得到：on_step 通道与返回 steps 通道各有注入行
        assert any("[需求对齐]" in l for l in seen), seen
        assert any("[需求对齐]" in s for s in out.get("steps") or []), out.get("steps")
    finally:
        shutil.rmtree(pc.project_dir(P), ignore_errors=True)


def test_contract_switch_off_logged(monkeypatch):
    monkeypatch.setenv("TESTPLATFORM_CONTRACT_AB", "0")
    fake = _FakeApp()
    seen: list[str] = []
    try:
        with mock.patch.object(gr, "build_agent", lambda n: fake):
            gr.run_impl("测试需求：编码必填且唯一。", project=P, kind="ui",
                        on_step=lambda e: seen.extend(e), max_iterations=1)
        assert any("[规则契约] 开关关闭" in l for l in seen), seen
    finally:
        shutil.rmtree(pc.project_dir(P), ignore_errors=True)
