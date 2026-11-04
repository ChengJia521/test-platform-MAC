"""降级链承接 Agent 会话（core/agents/case_agent/fallback_bridge + graph._fallback_*）。

背景（2026-11-01 真实端到端复盘）：主模型超时后，降级链 100% 救不回——
`role="tool"` 原样发给 OpenAI 兼容接口缺 tool_call_id → 422；另两家丢掉工具
结果后只回一句「请提供需求」→ JSON 解析失败。整批零产出。这组用例锁三件事：

1. 压平后的消息**永远不含** role="tool"、tool_calls、空 content；
2. 体积可控（单条工具结果上限 + 总量预算），不会因为章节太长把请求撑爆；
3. 降级链跳过刚失败的那一家，且降级产出必须真的落盘。
"""

import json

import pytest
from langchain_core.messages import (AIMessage, HumanMessage, SystemMessage,
                                     ToolMessage)

from core.agents.case_agent import fallback_bridge as fb
from core.agents.case_agent import graph
from core.generator import case_generator


def _convo():
    """一次真实会话的形态：system → user → assistant(tool_calls) → tool → assistant。"""
    return [
        SystemMessage(content="你是测试用例专家。"),
        HumanMessage(content="请为 5.1.5 章节生成用例"),
        AIMessage(content="", tool_calls=[{"name": "read_chapter",
                                           "args": {"chapter": "5.1.5"},
                                           "id": "call_1"}]),
        ToolMessage(content="5.1.5 航空基础数据\n支持新增机型档案……",
                    tool_call_id="call_1", name="read_chapter"),
        AIMessage(content="", tool_calls=[{"name": "page_fields",
                                           "args": {"page": "机型档案"},
                                           "id": "call_2"}]),
        ToolMessage(content="【/机型档案】\n最大载重 | 数值 | 0-999.99",
                    tool_call_id="call_2", name="page_fields"),
    ]


# ---------------------------------------------------------------- 协议兼容
def test_no_tool_role_and_no_tool_calls():
    out = fb.to_api_messages(_convo())
    roles = [m["role"] for m in out]
    assert "tool" not in roles
    assert set(roles) <= {"system", "user", "assistant"}
    for m in out:
        assert "tool_calls" not in m
        assert m["content"].strip()          # 空 content 会被部分端点 400


def test_tool_calls_rendered_as_plain_text():
    out = fb.to_api_messages(_convo())
    joined = "\n".join(m["content"] for m in out)
    assert "[调用工具] read_chapter" in joined
    assert "5.1.5" in joined


def test_tool_result_becomes_user_message_with_name():
    out = fb.to_api_messages(_convo())
    tools = [m for m in out if (m["content"] or "").startswith("[工具结果]")]
    assert len(tools) == 2
    assert all(m["role"] == "user" for m in tools)
    assert "read_chapter" in tools[0]["content"]
    assert "机型档案" in tools[1]["content"]


def test_first_message_is_system_and_tail_is_last():
    out = fb.to_api_messages(_convo())
    assert out[0]["role"] == "system"
    assert out[-1]["role"] == "user"
    assert out[-1]["content"] == fb.TAIL
    assert "不要再调用任何工具" in fb.TAIL


def test_empty_messages_still_yields_tail_only():
    out = fb.to_api_messages([])
    assert out == [{"role": "user", "content": fb.TAIL}]


def test_block_content_is_flattened():
    msg = HumanMessage(content=[{"type": "text", "text": "第一段"},
                                {"type": "text", "text": "第二段"}])
    out = fb.to_api_messages([msg], tail="")
    assert "第一段第二段" in out[0]["content"]


def test_tail_can_be_disabled():
    out = fb.to_api_messages(_convo(), tail="")
    assert all(m["content"] != fb.TAIL for m in out)


# ---------------------------------------------------------------- 体积预算
def test_huge_tool_result_is_clipped_but_keeps_head_and_tail():
    body = "头部定义。" + "中间内容。" * 8000 + "尾部规则。"
    msg = ToolMessage(content=body, tool_call_id="c", name="read_chapter")
    out = fb.to_api_messages([msg], tail="")
    text = out[0]["content"]
    assert len(text) < len(body)
    assert "头部定义" in text and "尾部规则" in text


def test_total_size_under_budget():
    msgs = [SystemMessage(content="S" * 500)]
    for i in range(12):
        msgs.append(ToolMessage(content=f"结果{i}" + "x" * 20000,
                                tool_call_id=f"c{i}", name=f"t{i}"))
    out = fb.to_api_messages(msgs, max_chars=20000)
    total = sum(len(m["content"]) for m in out)
    assert total <= 20000 + len(fb.TAIL) + 200      # 尾巴单独追加，不计入预算
    assert all(m["content"].strip() for m in out)


def test_describe_reports_shape():
    line = fb.describe(_convo())
    assert "会话 6 条" in line and "字符" in line


# ---------------------------------------------------------------- 降级链选型
def test_fallback_chain_skips_failed_model(monkeypatch):
    from core import model_config
    monkeypatch.setattr(model_config, "chain", lambda: ["a:x", "b:y", "c:z"])
    monkeypatch.setattr(graph, "_model_name", lambda: "a:x")
    assert graph._fallback_chain() == ["b:y", "c:z"]


def test_fallback_chain_falls_back_to_full_when_only_one(monkeypatch):
    from core import model_config
    monkeypatch.setattr(model_config, "chain", lambda: ["a:x"])
    monkeypatch.setattr(graph, "_model_name", lambda: "a:x")
    assert graph._fallback_chain() == ["a:x"]


def test_fallback_chain_survives_broken_config(monkeypatch):
    from core import model_config

    def boom():
        raise RuntimeError("配置坏了")

    monkeypatch.setattr(model_config, "chain", boom)
    assert graph._fallback_chain() == []


# ---------------------------------------------------------------- generate 健壮性
def _fake_chat(replies):
    """按顺序返回预置的响应体（chat 的返回值是 (body, elapsed)，这里只给 body）。"""
    calls = []

    def _chat(model, prompt, max_tokens=None, timeout=None):
        calls.append((model, prompt))
        return replies.pop(0), 1.0

    return _chat, calls


def test_null_content_does_not_crash_chain(monkeypatch):
    """推理端点关思考失败会返回 content=null，以前 .strip() 直接把降级链带崩。"""
    good = json.dumps([{"用例标题": "【正向】新增机型档案"}], ensure_ascii=False)
    chat, _ = _fake_chat([
        {"choices": [{"message": {"content": None}, "finish_reason": "length"}]},
        {"choices": [{"message": {"content": good}}], "usage": {}},
    ])
    monkeypatch.setattr(case_generator, "chat", chat)
    monkeypatch.setattr(case_generator, "_record_usage", lambda *a, **k: None)
    res = case_generator.generate("需求", chain=["m1", "m2"])
    assert res["ok"] is True and res["model"] == "m2"
    assert "空回复" in res["fallbacks"][0]


def test_empty_choices_does_not_crash(monkeypatch):
    chat, _ = _fake_chat([{"choices": []},
                          {"choices": [{"message": {"content": "[]"}}]}])
    monkeypatch.setattr(case_generator, "chat", chat)
    monkeypatch.setattr(case_generator, "_record_usage", lambda *a, **k: None)
    res = case_generator.generate("需求", chain=["m1", "m2"])
    assert res["ok"] is False
    assert "空回复" in res["error"]


def test_single_object_result_is_wrapped(monkeypatch):
    one = json.dumps({"用例标题": "【正向】查询"}, ensure_ascii=False)
    chat, _ = _fake_chat([{"choices": [{"message": {"content": one}}], "usage": {}}])
    monkeypatch.setattr(case_generator, "chat", chat)
    monkeypatch.setattr(case_generator, "_record_usage", lambda *a, **k: None)
    res = case_generator.generate("需求", chain=["m1"])
    assert res["ok"] is True and isinstance(res["cases"], list)


@pytest.mark.parametrize("prompt,expect", [
    ("abc", 3),
    (("sys", "user"), 7),
    ([{"role": "system", "content": "12345"},
      {"role": "user", "content": "123"}], 8),
])
def test_prompt_chars_counts_all_shapes(prompt, expect):
    assert case_generator._prompt_chars(prompt) == expect


def test_generate_accepts_messages_list_and_records_chars(monkeypatch):
    good = json.dumps([{"用例标题": "【正向】查询"}], ensure_ascii=False)
    chat, _ = _fake_chat([{"choices": [{"message": {"content": good}}], "usage": {}}])
    seen = {}
    monkeypatch.setattr(case_generator, "chat", chat)
    monkeypatch.setattr(case_generator, "_record_usage",
                        lambda m, u, chars, **k: seen.update(chars=chars))
    prompt = [{"role": "system", "content": "S" * 100},
              {"role": "user", "content": "U" * 50}]
    res = case_generator.generate(prompt, chain=["m1"])
    assert res["ok"] is True
    assert seen["chars"] == 150              # 以前记的是「消息条数」= 2


# ---------------------------------------------------------------- 落库
def _cases():
    return [{"用例标题": "【正向】新增机型档案并保存",
             "前置条件": "已登录且具备机型档案菜单权限",
             "测试步骤": "1、点击「新增」\n2、点击「确定」",
             "预期结果": "1、弹出新增窗口\n2、提示「保存成功」",
             "优先级": "P0", "备注": "", "页面菜单": "机型档案",
             "模块": "机型档案"}]


def test_save_fallback_archives_cases():
    import os

    from core.agents.case_agent import tools as agent_tools
    agent_tools.reset_pending()
    agent_tools.set_context(project="降级落库项目", kind="ui")
    try:
        kept, note = graph._save_fallback(_cases(), {"project": "降级落库项目"})
        assert "落库 1 条" in note and "失败" not in note
        assert kept and kept[0].get("用例标题")
        path = agent_tools.last_archive()
        assert path and os.path.exists(path)   # 以前这里一条都不写盘
    finally:
        agent_tools.reset_pending()


def test_save_fallback_keeps_cases_when_write_fails(monkeypatch):
    from core.agents.case_agent import tools as agent_tools
    agent_tools.reset_pending()

    class Boom:
        def invoke(self, *_a, **_k):
            raise RuntimeError("磁盘满了")

    monkeypatch.setattr(agent_tools, "write_cases", Boom())
    kept, note = graph._save_fallback(_cases(), {"project": "降级落库项目"})
    assert "落库失败" in note
    assert kept == _cases()                  # 内存里的用例不能丢


# ---------------------------------------------------------------- 端到端：主模型超时不再零产出
def test_main_model_timeout_still_yields_archived_cases(monkeypatch):
    """真实事故的最小复现：主模型一路超时，降级链必须救回并落盘。"""
    import os

    from core.agents.case_agent import tools as agent_tools

    class Timeout(Exception):
        pass

    def _boom(_messages):
        raise Timeout("504 Gateway Time-out")

    body = json.dumps(_cases(), ensure_ascii=False)
    monkeypatch.setattr(graph, "_call_model", _boom)
    monkeypatch.setattr(case_generator, "chat",
                        lambda m, p, **k: ({"choices": [{"message": {"content": body}}],
                                            "usage": {}}, 0.5))
    monkeypatch.setattr(case_generator, "_record_usage", lambda *a, **k: None)
    monkeypatch.setattr(graph, "_model_name", lambda: "主模型:不可用")

    out = graph.run("机型档案支持新增、修改、删除。", project="降级端到端",
                    kind="ui", max_iterations=2)
    assert out["end_reason"] == "fallback"
    assert out["count"] >= 1
    assert out["file"] and os.path.exists(out["file"])
    assert any("跳过主模型" in line for line in out["steps"])
    agent_tools.reset_pending()


def test_save_fallback_merges_with_existing_drafts():
    """主模型前几轮已存了草稿，第 4 轮才超时——降级产出要合并，不许覆盖。"""
    from core.agents.case_agent import tools as agent_tools
    agent_tools.reset_pending()
    agent_tools.set_context(project="降级合并项目", kind="ui")
    try:
        agent_tools.write_cases.invoke({
            "cases_json": json.dumps([{
                "用例标题": "【正向】查询运单轨迹并展示节点",
                "前置条件": "已登录", "测试步骤": "1、点击「查询」",
                "预期结果": "1、列表刷新", "优先级": "P1", "备注": "",
                "页面菜单": "运单轨迹", "模块": "运单轨迹"}], ensure_ascii=False),
            "mode": "generate", "project": "降级合并项目", "kind": "ui"})
        drafts = agent_tools.current_cases()
        assert len(drafts) == 1

        kept, note = graph._save_fallback(_cases(), {"project": "降级合并项目",
                                                    "draft_cases": drafts})
        titles = [c.get("用例标题") for c in kept]
        assert "【正向】查询运单轨迹并展示节点" in titles     # 旧草稿还在
        assert any("新增机型档案" in t for t in titles)       # 新产出也进来了
        assert "落库" in note and "失败" not in note
    finally:
        agent_tools.reset_pending()


def test_open_breaker_skips_primary_without_waiting(monkeypatch):
    """主模型熔断中：不该再向它发请求，直接走降级。

    4 批并发时这条最值钱——第一块撞上上游 ~190s 窗口后，其余块若还去试，
    等于各自再白等一个窗口。
    """
    from core import model_breaker
    from core.agents.case_agent import tools as agent_tools

    agent_tools.reset_pending()
    model_breaker.note_fail("主模型:x", "timeout")
    model_breaker.note_fail("主模型:x", "timeout")

    def _must_not_call(_messages):
        raise AssertionError("主模型熔断中，不该再调用")

    body = json.dumps(_cases(), ensure_ascii=False)
    monkeypatch.setattr(graph, "_model_name", lambda: "主模型:x")
    monkeypatch.setattr(graph, "_call_model", _must_not_call)
    monkeypatch.setattr(case_generator, "chat",
                        lambda m, p, **k: ({"choices": [{"message": {"content": body}}],
                                            "usage": {}}, 0.5))
    monkeypatch.setattr(case_generator, "_record_usage", lambda *a, **k: None)

    try:
        out = graph.run("机型档案支持新增。", project="熔断跳过",
                        kind="ui", max_iterations=2)
        assert out["end_reason"] == "fallback"
        assert any("熔断冷却中" in line for line in out["steps"])
    finally:
        agent_tools.reset_pending()


def test_fallback_logs_repair_line(monkeypatch):
    """返修结果必须留一行日志：否则排查时看不出「这批格式为什么变好了」。"""
    from core.agents.case_agent import fallback_repair
    from core.agents.case_agent import tools as agent_tools

    agent_tools.reset_pending()
    body = json.dumps(_cases(), ensure_ascii=False)
    monkeypatch.setattr(graph, "_call_model",
                        lambda _m: (_ for _ in ()).throw(TimeoutError("504")))
    monkeypatch.setattr(case_generator, "chat",
                        lambda m, p, **k: ({"choices": [{"message": {"content": body}}],
                                            "usage": {}}, 0.5))
    monkeypatch.setattr(case_generator, "_record_usage", lambda *a, **k: None)
    monkeypatch.setattr(fallback_repair, "repair_cases",
                        lambda cases, **k: {"cases": cases, "changed": 2,
                                            "note": "返修 3 条，改好 2 条",
                                            "elapsed": 8.4})
    try:
        out = graph.run("机型档案支持新增。", project="返修日志",
                        kind="ui", max_iterations=2)
        assert any(line.startswith("[降级返修]") and "改好 2 条" in line
                   for line in out["steps"])
    finally:
        agent_tools.reset_pending()


def test_repair_failure_still_archives(monkeypatch):
    """返修炸了也必须落库——返修是锦上添花，产出本身不能丢。"""
    from core.agents.case_agent import fallback_repair
    from core.agents.case_agent import tools as agent_tools

    agent_tools.reset_pending()
    body = json.dumps(_cases(), ensure_ascii=False)
    monkeypatch.setattr(graph, "_call_model",
                        lambda _m: (_ for _ in ()).throw(TimeoutError("504")))
    monkeypatch.setattr(case_generator, "chat",
                        lambda m, p, **k: ({"choices": [{"message": {"content": body}}],
                                            "usage": {}}, 0.5))
    monkeypatch.setattr(case_generator, "_record_usage", lambda *a, **k: None)

    def _boom(*_a, **_k):
        raise RuntimeError("返修模块自身故障")

    monkeypatch.setattr(fallback_repair, "repair_cases", _boom)
    try:
        out = graph.run("机型档案支持新增。", project="返修故障",
                        kind="ui", max_iterations=2)
        # repair_cases 抛错会冒到 fallback_node 外面 → 这本身是设计缺陷，
        # 所以调用点必须兜住；这条测试锁的就是「兜住后仍有产出」。
        assert out["count"] >= 1
    finally:
        agent_tools.reset_pending()
