"""打回反哺：历史口径注入生成提示词（core/generator/lesson_inject）。

这是复利层，风险不在「注入得不够多」，而在「注入了脏东西」——库里存着早期
迁移/测试产生的畸形规则（「打回原因0」、拿列名当关键词、改前改后一模一样）。
所以测试重心是**过滤器**和**预算**，不是文案好不好看。
"""

from __future__ import annotations

import pytest

from core import kb_store
from core.generator import feedback_store as fs
from core.generator import lesson_inject as li


@pytest.fixture()
def kb(tmp_path, monkeypatch):
    """整个知识库根指到 tmp，绝不动用户真实资产。"""
    monkeypatch.setattr(kb_store, "KB_DIR", str(tmp_path / "kb"))
    monkeypatch.delenv("CASE_FEEDBACK", raising=False)
    return tmp_path


def _rule(text: str, chapter: str = "", keyword: str = "前端", source: str = "feedback"):
    return {"rule": text, "chapter": chapter, "keyword": keyword,
            "source": source, "source_count": 3, "updated": "2026-11-01"}


def _seed_rules(project: str, rules: list[dict]) -> None:
    kb_store.save_kb("review_rules", project, rules)


# ---------------------------------------------------------------- 基本行为
def test_no_history_returns_empty(kb):
    """没有历史时必须返回空串——提示词要逐字不变，否则缓存全废。"""
    assert li.lessons("【1.1 台账维护】台账名称必填", "甲项目") == ""


def test_rules_are_injected_with_discipline(kb):
    _seed_rules("甲项目", [_rule("「前端」类场景生成时必须满足：前端会 trim 空格")])
    text = li.lessons("【1.1 台账维护】", "甲项目")
    assert "前端会 trim 空格" in text
    # 少了这条纪律，模型会把「被驳回」理解成「这个场景不用测了」
    assert "不是这个场景不测了" in text
    assert "覆盖的场景一条都不能少" in text


def test_raw_feedback_and_edits_are_included(kb):
    fs.add_feedback("车牌号首尾含空格", "前端会 trim，不用测空格场景",
                    chapter="1.1", project="甲项目")
    fs.add_edit("台账-新增", "1.1", "P0",
                [{"col": "测试步骤", "old": "点击保存按钮进行提交操作",
                  "new": "点击【保存】"}], project="甲项目")
    text = li.lessons("【1.1 台账维护】", "甲项目")
    assert "前端会 trim" in text
    assert "点击【保存】" in text


def test_same_input_is_stable(kb):
    """同输入必须逐字一致，否则跨请求命中不了缓存、也没法回归比较。"""
    _seed_rules("甲项目", [_rule("「前端」类场景生成时必须满足：前端会 trim 空格")])
    assert li.lessons("【1.1 台账维护】", "甲项目") == \
        li.lessons("【1.1 台账维护】", "甲项目")


# ---------------------------------------------------------------- 脏数据过滤
@pytest.mark.parametrize("bad", [
    "「真实链路打回」类场景生成时必须满足：真实链路打回原因0；打回原因1",
    "短规则",
    "「测试步骤 预」类场景参考用户修正写法：「测试步骤」由「1、点击」改为「1、点击」",
    "「前置条件 测」类场景生成时必须满足：前置条件写法要改",
])
def test_junk_rules_are_dropped(kb, bad):
    _seed_rules("甲项目", [_rule(bad)])
    assert li.lessons("【1.1 台账维护】", "甲项目") == ""


def test_usable_accepts_real_rule():
    assert li.usable("「前端」类场景生成时必须满足：前端会 trim 空格")
    assert li.usable("「超长」类场景生成时必须满足：超过 20 字符要截断并提示")


def test_edit_pairs_with_no_difference_are_dropped(kb):
    """旧版截断会把长 diff 截成「由『1、点击菜单…』改为『1、点击菜单…』」，学不到东西。"""
    _seed_rules("甲项目", [_rule(
        "「台账」类场景参考用户修正写法：「前置条件」由「1、点击菜单…」改为「1、点击菜单…」")])
    assert li.lessons("【1.1 台账维护】", "甲项目") == ""


# ---------------------------------------------------------------- 预算与顺序
def test_budget_drops_whole_blocks(kb):
    _seed_rules("甲项目", [_rule(("「前端」类场景生成时必须满足：" + "空格要 trim " * 30)
                                 + str(i), keyword=f"k{i}") for i in range(3)])
    text = li.lessons("【1.1 台账维护】", "甲项目", budget=200)
    assert len(text) <= 200
    # 允许整块放不下就不放，但不许出现被砍一半的句子
    assert not text.rstrip().endswith("空格要")


def test_limits_count_items(kb):
    _seed_rules("甲项目", [_rule(f"「前端{i}」类场景生成时必须满足：前端会 trim 空格{i}",
                                 chapter="1.1", keyword=f"k{i}") for i in range(5)])
    text = li.lessons("【1.1 台账维护】", "甲项目")
    assert sum(1 for ln in text.splitlines() if ln.startswith("- ")) <= li.MAX_RULES


def test_rules_come_before_raw(kb):
    _seed_rules("甲项目", [_rule("「前端」类场景生成时必须满足：前端会 trim 空格")])
    fs.add_feedback("车牌号首尾含空格", "前端会 trim，不用测空格场景",
                    chapter="1.1", project="甲项目")
    text = li.lessons("【1.1 台账维护】", "甲项目")
    assert text.index("必须满足的口径") < text.index("近期被打回")


# ---------------------------------------------------------------- 开关与章节
def test_env_switch_disables(kb, monkeypatch):
    _seed_rules("甲项目", [_rule("「前端」类场景生成时必须满足：前端会 trim 空格")])
    monkeypatch.setenv("CASE_FEEDBACK", "0")
    assert li.lessons("【1.1 台账维护】", "甲项目") == ""


def test_project_isolation(kb):
    """A 项目的打回口径不能注入到 B 项目——这是按项目分文件的红线。"""
    _seed_rules("甲项目", [_rule("「前端」类场景生成时必须满足：甲的规矩要满足某个条件")])
    assert li.lessons("【1.1 台账维护】", "乙项目") == ""


def test_chapter_extraction():
    assert li.chapter_of("【3.1.1.1 车辆查询】\n车牌号必填") == "3.1.1.1"
    assert li.chapter_of("没有章节号的需求") == ""


def test_chapter_scoped_rule_used_for_same_chapter(kb):
    _seed_rules("甲项目", [
        _rule("「前端」类场景生成时必须满足：1.1 章的规矩要满足条件A", chapter="1.1"),
        _rule("「前端」类场景生成时必须满足：2.3 章的规矩要满足条件B", chapter="2.3",
              keyword="前端2"),
    ])
    text = li.lessons("【1.1 台账维护】", "甲项目")
    assert "条件A" in text


# ---------------------------------------------------------------- 与提示词装配
def test_instruction_carries_lesson():
    from core.agents.case_agent.graph_run import _instruction
    plain = _instruction("需求正文", "甲项目", "ui")
    rich = _instruction("需求正文", "甲项目", "ui", "## 本项目历史打回口径\n- 某条口径")
    assert "本项目历史打回口径" not in plain          # 无历史时逐字不变
    assert "某条口径" in rich and "需求原文" in rich
    assert rich.index("本项目历史打回口径") < rich.index("需求原文")


def test_summary_is_one_line(kb):
    _seed_rules("甲项目", [_rule("「前端」类场景生成时必须满足：前端会 trim 空格")])
    s = li.summary(li.lessons("【1.1 台账维护】", "甲项目"))
    assert "\n" not in s and "1 条" in s and "必须满足的口径" in s
    assert li.summary("") == "无历史打回口径可注入"


# ---------------------------------------------------------------- 蒸馏侧修正
def test_distill_edit_keyword_from_title_not_columns(kb):
    """关键词要取用例标题（场景），不能拿列名拼出「测试步骤 预」这种畸形词。"""
    for i in range(3):
        fs.add_edit(f"台账-新增台账记录{i}", "1.1", "P0",
                    [{"col": "测试步骤", "old": f"步骤{i}", "new": f"新步骤{i}"}],
                    project="甲项目")
    rules = kb_store.load_own("review_rules", "甲项目")
    assert rules, "三条同类修正应蒸馏出一条规则"
    kw = rules[-1]["keyword"]
    assert "测试步骤" not in kw and "预期结果" not in kw
    assert kw.startswith("台账-新增")


def test_diff_span_shows_the_actual_change():
    old = "1、点击菜单「车辆查询」，进入车辆查询页面 2、查看页面上方查询类型 table 标签"
    new = "1、点击菜单「车辆查询」，进入车辆查询页面 2、查看页面上方【查询类型】标签"
    a, b = fs._diff_span(old, new)
    assert a != b                       # 旧版两个前缀一模一样，等于什么都没说
    assert "查询类型" in b
    assert len(a) <= 42 and len(b) <= 42


# ---------------------------------------------------------------- 真实库踩出的坑
def test_chapter_rule_matches_subsection(kb):
    """库里存「3.1.1」、需求写「3.1.1.1.1」：父子章节要互通。

    真实库实测：精确比较把 5 条规则全滤掉，注入等于没做。父章节的口径
    对子章节同样成立。
    """
    _seed_rules("甲项目", [_rule("「前端」类场景生成时必须满足：车牌颜色取值要合法",
                                 chapter="3.1.1")])
    text = li.lessons("【3.1.1.1.1 车辆查询】\n车牌号必填", "甲项目")
    assert "车牌颜色取值要合法" in text


def test_edit_diff_beyond_head_is_visible(kb):
    """修正发生在第 36 字之后时，围绕差异点截取，不能两侧截成同前缀。"""
    old = "1. 已下载批量查询模板 2. " + "车辆信息检查通过，" * 4 + "10 辆车合法"
    new = old + "且已通过校验"
    a, b = li._diff_flat(old, new)
    assert a != b and "已通过校验" in b
    assert len(a) <= li.BUDGET and "…" in a        # 挪窗口后带省略号


def test_edit_diff_pure_newline_is_dropped(kb):
    """old/new 只差换行符（LF vs CRLF）：压行后相同 = 没有可学内容，丢弃。

    真实库里两条「修正」实际只是保存时的行尾差异，注入进去是纯噪音。
    """
    o, n = li._diff_flat("1、步骤一\n2、步骤二", "1、步骤一\r\n2、步骤二")
    assert o == n and li.usable(f"「台账」类场景参考用户修正写法：「测试步骤」由「{o}」改为「{n}」") is False
