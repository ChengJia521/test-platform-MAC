"""A/D/S/I 维度缺口的追问清单（core/generator/dim_questions，2026-11-01）。

这一层不生成用例，只把「PRD 没给口径」转成「已向产品提出的问题」。所以测试
重心不在文案好不好听，而在三件事：该问的都要问、不该问的一句都不多、追问
里不能夹带任何项目专属词。
"""

from __future__ import annotations

import openpyxl
import pytest

from core.agents.case_agent import spec
from core.generator import dim_questions as dq


def _case(title: str, module: str, steps: str = "1、执行操作",
          expect: str = "1、操作完成", prio: str = "P1") -> dict:
    return {"用例标题": title, "模块": module, "测试步骤": steps,
            "预期结果": expect, "优先级": prio}


def _write(module: str = "台账维护") -> dict:
    """一个只有写操作、没有任何 A/D/I/S 覆盖的模块。"""
    return _case("【正向】台账-新增成功", module,
                 "1、填写台账名称\n2、点击保存", "1、填写成功\n2、提示保存成功", "P0")


def _dims(items: list[dict]) -> list[str]:
    return [d for it in items for d in it["dims"]]


def _by_dim(items: list[dict], dim: str) -> dict:
    return next(it for it in items if it["dims"] == [dim])


# ---------------------------------------------------------------- 该问的都要问
def test_four_dims_become_questions():
    """写操作模块缺 A/D/I/S 四维 → 四条追问，顺序固定（权限最常被问）。"""
    items = dq.collect(spec.group_by_module([_write()]))
    assert _dims(items) == ["A", "D", "I", "S"]
    assert len(items) == 4
    assert all("台账维护" in it["question"] for it in items)
    assert all(it["kind"] == dq.KIND for it in items)


def test_question_has_no_placeholder_left():
    """模板占位必须全部被替换掉——留着 {mods} 就是一封发给产品的残稿。"""
    items = dq.collect(spec.group_by_module([_write()]))
    for it in items:
        assert "{" not in it["question"] and "}" not in it["question"]


def test_same_dim_across_modules_merges_into_one():
    """同一维度在多个模块都缺 → 合成一条并列出模块，不按模块重复问。"""
    cases = [_write("台账维护"), _write("状态维护")]
    items = dq.collect(spec.group_by_module(cases))
    dep = _by_dim(items, "D")
    assert "「台账维护」" in dep["question"] and "「状态维护」" in dep["question"]
    assert len(dep["modules"]) == 2
    assert len([it for it in items if it["dims"] == ["D"]]) == 1


# ---------------------------------------------------------------- 不该问的别问
def test_covered_dim_not_asked():
    """模块里已经有用例覆盖权限 → 不再追问权限，其余三维照问。"""
    cases = [_write(), _case("【异常】台账-未登录访问被拦截", "台账维护",
                            "1、退出登录\n2、访问台账页", "1、退出成功\n2、跳转登录页")]
    items = dq.collect(spec.group_by_module(cases))
    assert "A" not in _dims(items)
    assert _dims(items) == ["D", "I", "S"]


def test_all_covered_asks_nothing():
    cases = [_case("【异常】台账-无权限角色不可见", "台账维护"),
             _case("【异常】台账-上游接口超时降级", "台账维护"),
             _case("【异常】台账-重复提交只生成一条", "台账维护"),
             _case("【异常】台账-名称输入脚本注入被拦截", "台账维护")]
    assert dq.collect(spec.group_by_module(cases)) == []


def test_read_only_module_not_asked_idempotency():
    """纯查询模块没有重复提交问题，问幂等纯属噪音。"""
    cases = [_case("【正向】台账-列表查询", "台账查询",
                   "1、输入名称\n2、点击查询", "1、输入成功\n2、列表展示数据", "P2")]
    items = dq.collect(spec.group_by_module(cases))
    assert "I" not in _dims(items)
    assert _dims(items) == ["A", "D", "S"]


def test_empty_input_returns_empty():
    assert dq.collect({}) == []
    assert dq.summary([]) == "四维（权限/依赖/幂等/安全）均有覆盖，无需追问"


# ---------------------------------------------------------------- 措辞随 PRD 走
def test_prd_signal_switches_to_pointed_wording():
    """PRD 提过该类要求 → 措辞改成「提了但没给口径」，比「未描述」更能推动答复。"""
    cases = [_write()]
    miss = _by_dim(dq.collect(spec.group_by_module(cases), "本章只描述台账录入流程。"), "A")
    hit = _by_dim(dq.collect(spec.group_by_module(cases), "本功能需按角色授权，越权不可访问。"), "A")
    assert "未描述权限控制" in miss["question"]
    assert "提到权限" in hit["question"] and "没有任何权限场景" in hit["question"]


def test_signal_word_must_match_that_dim():
    """「依赖」类信号词不能把权限也带成 hit 版——四个维度各认各的。"""
    items = dq.collect(spec.group_by_module([_write()]), "本功能依赖第三方推送接口。")
    assert "未描述权限控制" in _by_dim(items, "A")["question"]
    assert "提到外部系统或接口依赖" in _by_dim(items, "D")["question"]


# ---------------------------------------------------------------- 篇幅与通用性
def test_many_modules_are_folded():
    """模块超过 3 个只点名 3 个、其余折成总数；完整清单在关联列里能查全。"""
    cases = [_write(f"模块{i}") for i in range(8)]
    dep = _by_dim(dq.collect(spec.group_by_module(cases)), "D")
    assert dep["question"].count("「") == 3
    assert "共 8 个模块" in dep["question"]
    assert len(dep["modules"]) == 8                  # 字段里是全量
    assert "模块7" in dep["ref"]                     # 关联列能查到没点名的那个


def test_placeholder_module_is_explained():
    """模型没给模块时用例落进「未分类」，追问里要说明，别让产品猜是哪个模块。"""
    cases = [dict(_write(), 模块="")]
    dep = _by_dim(dq.collect(spec.group_by_module(cases)), "D")
    assert "未分类（用例模块名缺失）" in dep["question"]


def test_wording_is_project_agnostic():
    """通用性红线：换掉业务词，追问必须逐字一致（文案里不许夹带项目专属词）。"""
    def _q(module: str, field: str) -> list[str]:
        cases = [_case(f"【正向】{module}-新增成功", module,
                       f"1、填写{field}\n2、点击保存", "1、填写成功\n2、提示保存成功", "P0")]
        return [it["question"].replace(module, "模块").replace(field, "字段")
                for it in dq.collect(spec.group_by_module(cases))]

    assert _q("航班管理", "航班号") == _q("商品管理", "商品名")


def test_question_text_has_no_case_title():
    """追问不是把用例标题抄一遍——那是把问题原样弹回给产品。"""
    items = dq.collect(spec.group_by_module([_write()]))
    assert all("新增成功" not in it["question"] for it in items)


# ---------------------------------------------------------------- 汇总与落地
def test_summary_counts_dim_and_module():
    items = dq.collect(spec.group_by_module([_write("台账维护"), _write("状态维护")]))
    text = dq.summary(items)
    assert "4 条" in text and "A-权限" in text and "S-安全" in text
    assert "2 个模块" in text


def test_pending_items_shape():
    """交给 collect_pending 的形态只认 question / ref，别多带字段。"""
    raw = dq.collect(spec.group_by_module([_write()]))
    items = dq.as_pending_items(raw)
    assert all(set(i) == {"question", "ref"} for i in items)
    assert all("维度缺口" in i["ref"] for i in items)


def test_questions_land_in_pending_out(tmp_path):
    """端到端：写一份交付文件，追问经 meta["pending_out"] 带出且编号连续。

    2026-11-04 起待澄清清单不随用例文件输出（追问走独立追问文档），
    pending 数据改由 meta["pending_out"] 回传调用方落台账。
    """
    path = str(tmp_path / "a.xlsx")
    cases = [_write(), _case("【边界】台账-编码超长被拦截", "台账维护")]
    cases[1]["备注"] = "待产品确认：超长提示文案未定义"
    meta = {}
    spec.write_workbook(cases, path, "ui", meta=meta)
    rows = meta["pending_out"]
    assert rows, "pending_out 未回传（meta 必须原地写入）"
    ids = [r["id"] for r in rows]
    assert ids == [f"T-{i:02d}" for i in range(1, len(ids) + 1)]
    # 用例自身的待确认项在前，维度缺口追问在后（关联用例列以「维度缺口」开头）
    assert "维度缺口" not in str(rows[0]["ref"])
    tail = [r for r in rows if "维度缺口" in str(r["ref"])]
    assert len(tail) == 4                        # A/D/I/S 各一条
    assert [r["id"] for r in rows[-4:]] == [r["id"] for r in tail]
    assert all("是否" in str(r["question"]) or "请确认" in str(r["question"])
               for r in tail)


def test_selfcheck_row_reports_questions(tmp_path):
    """「说明与覆盖自检」要有一行汇总，打开文件就知道缺口已经问出去了。"""
    path = str(tmp_path / "b.xlsx")
    spec.write_workbook([_write()], path, "ui")
    wb = openpyxl.load_workbook(path)
    rows = {str(r[0]): str(r[1]) for r in
            wb["说明与覆盖自检"].iter_rows(min_row=2, values_only=True) if r[0]}
    assert "维度缺口追问" in rows
    assert "4 条" in rows["维度缺口追问"]


@pytest.mark.parametrize("dim", list(dq.ASK_DIMS))
def test_every_dim_has_both_templates(dim):
    """四个维度都要有两套措辞；少一套就会在某个 PRD 下抛 KeyError。"""
    hit, miss = dq._TPL[dim]
    assert "{mods}" in hit and "{mods}" in miss
    assert hit != miss
    assert dq._SIGNALS[dim]           # 信号词表不能是空的
