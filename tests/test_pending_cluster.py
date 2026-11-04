# -*- coding: utf-8 -*-
"""待澄清清单的同类问题收敛。

背景（2026-11-02 实测）：一次真实生成里模型在每个模块把同一件事各问一遍，
85 条待澄清里「空值拦截提示」一类就占 14 条——产品不想看 85 行，想回答 6 个问题。
三条口径：
1. 合并只对**模型自标**条目；平台确定性追问（extra_items）保持独立编号且在末尾；
2. 组内每条用例的备注引用**同一个 T-xx**（产品回答一次，断言判死一次覆盖全部），
   但保留各自原始问题；
3. 没有类别的条目照旧单独一行、保持出现顺序——收敛不吞信息。
"""

from __future__ import annotations

import re

from core.agents.case_agent import sheets


def _case(title: str, note: str, module: str = "模块甲") -> dict:
    return {"用例编号": "UI-001", "用例标题": title, "前置条件": "已登录",
            "测试步骤": "1、输入空值", "预期结果": "被拦截", "优先级": "P1",
            "备注": note, "页面菜单": module, "模块": module}


def _split(items: list[dict]) -> dict[str, list[str]]:
    """tid → 该组关联的用例标题（从备注回写的编号反查）。"""
    out: dict[str, list[str]] = {}
    for it in items:
        for m in it["members"]:
            tid = re.search(r"T-\d+", str(m["case"].get("备注") or ""))
            out.setdefault(tid.group(0) if tid else it["id"], []).append(
                str(m["case"].get("用例标题") or ""))
    return out


def test_same_kind_questions_merge_into_one_row():
    cases = [_case("【异常】名称为空被拦截", "待产品确认：名称为空时的提示文案"),
             _case("【异常】编码为空被拦截", "待产品确认：编码为空时的提示文案"),
             _case("【异常】备注为空被拦截", "待产品确认：备注为空时的提示文案")]
    items = sheets.collect_pending(cases)
    assert len(items) == 1, "同类问题只该问一次"
    assert "已合并" in items[0]["question"]
    refs = _split(items)
    assert len(refs[items[0]["id"]]) == 3, "三个用例共用同一个 T-xx"
    assert all("为空" in str(c["备注"]) for c in cases), "各自原始问题保留在备注里"


def test_unclustered_items_keep_order_and_unique_ids():
    cases = [_case("【异常】A", "待产品确认：导出文件命名规则需求未写"),
             _case("【异常】B", "待产品确认：名称为空时的提示文案"),
             _case("【异常】C", "待产品确认：地址跳转规则需求未写")]
    items = sheets.collect_pending(cases)
    assert [it["id"] for it in items] == ["T-01", "T-02", "T-03"]
    assert "已合并" not in items[0]["question"], "没有类别的照旧单独一行"
    assert items[0]["question"].startswith("导出文件命名规则")


def test_groups_sorted_by_size_then_singles():
    cases = [_case("【异常】A", "待产品确认：名称为空时的提示文案"),
             _case("【异常】B", "待产品确认：编码为空时的提示文案"),
             _case("【异常】C", "待产品确认：导出文件命名规则需求未写"),
             _case("【异常】D", "待产品确认：备注为空时的提示文案")]
    items = sheets.collect_pending(cases)
    assert len(items) == 2
    assert len(items[0]["members"]) == 3, "问得最多的排最前"
    assert items[0]["id"] == "T-01" and items[1]["id"] == "T-02"


def test_extra_items_not_merged_and_stay_at_tail():
    cases = [_case("【异常】A", "待产品确认：名称为空时的提示文案"),
             _case("【异常】B", "待产品确认：编码为空时的提示文案")]
    extra = [{"question": "维度缺口-C：是否所有输入项都必填？", "ref": "维度缺口-C"},
             {"question": "维度缺口-I：性能指标要求是什么？", "ref": "维度缺口-I"}]
    items = sheets.collect_pending(cases, extra)
    assert [it["id"] for it in items] == ["T-01", "T-02", "T-03"]
    tail = items[-2:]
    assert all(it["ref"].startswith("维度缺口") for it in tail), "追问保持独立且在末尾"
    assert all("已合并" not in it["question"] for it in tail)


def test_ref_lists_three_then_count():
    cases = [_case(f"【异常】用例{i}", "待产品确认：字段i为空时的提示文案")
             for i in range(5)]
    items = sheets.collect_pending(cases)
    assert "等 5 条" in items[0]["ref"], "关联用例多时用「等 N 条」收尾"
    assert items[0]["ref"].count("、") == 2, "正文最多列 3 个"


# --------------------------------------------------------- 口径类（2026-11-04）
def _scope_case(title: str, note: str) -> dict:
    c = _case(title, note)
    c["预期结果"] = "1、结果中只出现同时满足两个条件的记录。"
    return c


def test_scope_note_goes_to_list_without_counting_as_pending():
    """「口径待澄清」的用例：预期可执行、不算待确认，但必须进澄清清单。

    真机来由：多条件是「与」还是「或」PRD 没写。用例按「与」写、能直接执行
    （预期可判定），可这属于业务规则缺失，产品要回答。挂在用例预期里会让整条
    用例变成待确认——37 条里 19 条交不出去就是这么堆出来的。
    """
    c = _scope_case("【正向】查询条件-组合过滤",
                    "口径待澄清：多条件之间是「与」还是「或」（本条按「与」校验）")
    items = sheets.collect_pending([c])
    assert len(items) == 1, "口径项必须进清单，不能悄悄丢掉"
    assert items[0]["question"].startswith("【口径】")
    assert "还是「或」" in items[0]["question"]
    assert "T-" not in str(c["备注"]), "口径项不回写编号，回写用例就又成待确认"
    assert "【待确认】" not in c["预期结果"]


def test_scope_items_do_not_merge_with_copy_questions():
    """口径项不参与同类合并：一个问「规则是什么」，一个问「文案写什么」。"""
    cases = [_scope_case("【正向】组合过滤甲", "口径待澄清：多条件之间是「与」还是「或」"),
             _scope_case("【正向】组合过滤乙", "口径待澄清：多条件之间取交集还是并集"),
             _case("【异常】名称为空被拦截", "待产品确认：名称为空时的提示文案")]
    items = sheets.collect_pending(cases)
    scoped = [it for it in items if it["question"].startswith("【口径】")]
    assert len(scoped) == 2, "两条口径各问各的，别合并成一条"
    assert all(len(it["members"]) == 1 for it in scoped)
