"""全局上下文片段：只挑可判定短句、按模块相关度排序、封顶字数。"""

from __future__ import annotations

from core.generator import global_context as gc


CH = {
    "1": {"title": "概述", "is_parent": True, "text": ""},
    "1.1": {"title": "术语", "is_parent": False, "text":
            "运踪：对车辆在途位置的连续采集与回放。\n"
            "授权：运营方授予货主查看某一运输任务轨迹的权限。\n"
            "这一句没有任何约束也没有冒号结构，应该被丢掉。\n"},
    "1.2": {"title": "约束", "is_parent": False, "text":
            "车辆查询必须按权限过滤可见范围。\n"
            "单次导出最多 10000 行。\n"
            "车牌号的填写遵循车牌规范。"},
    "4.1": {"title": "用户管理", "is_parent": True, "text": "权限要求"},
    "4.1.1": {"title": "（1）功能描述", "is_parent": False, "text": "新增用户"},
}


def test_only_term_and_rule_sentences_are_kept():
    out = gc.pick(CH)
    assert "运踪：对车辆在途位置的连续采集与回放。" in out
    assert "单次导出最多 10000 行。" in out
    assert "这一句没有任何约束" not in out
    assert "新增用户" not in out, "模块正文不属于全局上下文"


def test_module_related_sentence_ranks_first():
    out = gc.pick(CH, module="用户管理")
    # 没有句子提到「用户管理」，按原序兜底不应崩
    assert out
    ch2 = dict(CH)
    ch2["1.2"] = {"title": "约束", "is_parent": False,
                  "text": "通用约束：所有页面必须显示操作人。\n用户管理必须校验账号唯一性。"}
    out2 = gc.pick(ch2, module="用户管理")
    assert out2.splitlines()[0].startswith("用户管理必须"), out2


def test_limit_caps_output():
    out = gc.pick(CH, limit=30)
    assert len(out) <= 30


def test_no_global_chapter_returns_empty():
    assert gc.pick({"4.1": {"title": "用户管理", "is_parent": False, "text": "必须如何"}}) == ""


def test_prelude_terms_table_hit_and_roles():
    ch = {
        "1.6": {"title": "术语", "is_parent": False, "text":
                "| | 术语 | 英文/缩写 | 定义 |\n|---|---|---|---|\n"
                "| 1 | 授权效期 | Validity | 运营方授权对特定车辆持续有效的时长。 |\n"
                "| 2 | 追踪号 | TraceNo | 货运平台对单次运输的唯一编号，至少 6 位。 |\n"},
        "2.1": {"title": "角色与画像", "is_parent": False, "text":
                "| 角色 | 描述 | 规模 |\n|---|---|---|\n| 平台运营 | 稽查与管理 | 2 人 |"},
    }
    cfg = {"terms": "1.6", "roles": "2.1", "limit": 900}
    out = gc.prelude_from_chapters(ch, cfg, text="车辆管理-授权效期设置")
    assert "授权效期" in out, out
    assert "追踪号" not in out, "术语应按本章命中筛选"
    assert "平台运营" in out, "角色整章注入"
    assert gc.prelude_from_chapters(ch, {}, unit="任何") == "", "没配置就是空串"


def test_prelude_limit_caps_output():
    ch = {"1.6": {"title": "术语", "is_parent": False, "text":
                  "| 术语 | 定义 |\n|---|---|\n| 车辆 | 机动车。 |\n| 车牌 | 号牌。 |"},
          "2.1": {"title": "角色", "is_parent": False, "text": "平台运营：稽查。"}}
    out = gc.prelude_from_chapters(ch, {"terms": "1.6", "roles": "2.1", "limit": 120},
                                   text="车辆")
    assert out and "车辆" in out
    assert len(out) <= 120, len(out)


def test_prelude_truncates_on_whole_line():
    ch = {"1.6": {"title": "术语", "is_parent": False, "text":
                  "| 术语 | 定义 |\n|---|---|\n| 车辆 | 机动车。 |\n| 车牌 | 号牌。 |"},
          "2.1": {"title": "角色", "is_parent": False, "text": "平台运营：稽查。"}}
    cfg = {"terms": "1.6", "roles": "2.1", "limit": 900}
    full = gc.prelude_from_chapters(ch, cfg, text="车辆")
    header, first = full.splitlines()[0], full.splitlines()[1]
    out = gc.prelude_from_chapters(ch, {**cfg, "limit": len(header) + 1 + len(first)}, text="车辆")
    assert out == header + "\n" + first, out
