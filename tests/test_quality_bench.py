# -*- coding: utf-8 -*-
"""质量基准台（M1）回归测试。

这个脚本的职责是「让两次优化可比」，所以测试重点不在分数本身，而在**口径稳定**：
- 同一批数据重复跑分数必须一样；
- 同目录下 cases.json 与 cases.xlsx 是同一批数据的两种格式，只能算一次
  （否则金标准 459 条会被算成 918 条，所有比例失真）；
- 缺标题的坏条目要单列成「无效」而不是悄悄丢掉。
"""

import json
import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))

import case_quality_bench as bench  # noqa: E402
from core.agents.case_agent import spec  # noqa: E402


def _case(title="【正向】新增保存成功", prio="P0", steps="1、点击【保存】。",
          expect="1、提示「保存成功」。"):
    return {"用例标题": title, "前置条件": "1. 已登录", "测试步骤": steps,
            "预期结果": expect, "优先级": prio, "备注": "",
            "页面菜单": "台账", "模块": "台账", "测试结果": "", "截图": ""}


# ------------------------------------------------------------ 口径
def test_empty_input_does_not_crash():
    r = bench.score([], "空")
    assert r["total"] == 0 and r["score"] == 0.0


def test_scores_stay_in_range():
    r = bench.score([_case() for _ in range(5)], "t")
    for key in ("coverage", "executable", "pending", "format", "score"):
        assert 0.0 <= r[key] <= 1.0, f"{key}={r[key]}"


def test_blank_rows_counted_as_invalid_not_dropped():
    """缺标题的条目要单列成「无效」，否则「提交 88 条文件里只有 58 条」查不出来。"""
    rows = [_case(), {"用例标题": ""}, {"title": "英文键"}]
    r = bench.score(rows, "t")
    assert r["raw"] == 3
    assert r["total"] == 2, "英文键 title 应被别名救回，只剩 1 条真空"
    assert r["invalid"] == 1


def test_chinese_and_english_keys_score_the_same():
    """同一个内容的两种键名写法，分数必须一致（别名层在 normalize 里）。"""
    zh = [_case(prio="P0")]
    en = [{"title": "【正向】新增保存成功", "priority": "P0",
           "steps": "1、点击【保存】。", "expected": "1、提示「保存成功」。",
           "module": "台账", "menu": "台账"}]
    a, b = bench.score(zh, "zh"), bench.score(en, "en")
    assert a["total"] == b["total"] == 1
    assert a["executable"] == b["executable"]


def test_repair_switch_improves_executable():
    """同一个产物，开不开格式自愈的差值 = 自愈救回来的条数。"""
    bad = [_case(steps="1. 点击【新增】\n2) 点击【保存】",
                 expect="打开窗口。保存成功。") for _ in range(3)]
    plain = bench.score(bad, "修前")
    fixed = bench.score(bad, "修后", do_repair=True)
    assert plain["executable"] < fixed["executable"]
    assert fixed["executable"] == 1.0


def test_pending_marker_lowers_pending_score():
    """带【待确认】的越多，1-pending 越低（待确认是减分项）。"""
    clean = bench.score([_case() for _ in range(4)], "c")
    fuzzy = bench.score([_case(expect="1、提示成功【待确认】。") for _ in range(4)], "f")
    assert clean["pending"] == 0.0
    assert fuzzy["pending"] == 1.0
    assert fuzzy["score"] < clean["score"]


def test_by_dim_reports_all_eight():
    r = bench.score([_case()], "t")
    assert set(r["by_dim"]) == {"N", "B", "T", "E", "A", "D", "I", "S"}


# ------------------------------------------------------------ 读文件
def test_same_dir_json_and_xlsx_counted_once(tmp_path):
    """同目录 cases.json + cases.xlsx 是同一批数据，读两遍会把样本算成两倍。

    标题各不相同：同名标题会在 write_workbook 的 V8 去重里被合并（2026-11-04
    起），这条测的是「双格式只读一份」，不是标题去重，别让两个闸混在一起。
    """
    rows = [_case(f"【正向】新增保存成功{i}") for i in range(3)]
    spec.write_workbook(rows, str(tmp_path / "cases.xlsx"), "ui")
    (tmp_path / "cases.json").write_text(
        json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    got = bench.load_cases(str(tmp_path))
    assert len(got) == 3, f"应该只读一份，实际读到 {len(got)} 条"


def test_load_cases_accepts_dict_wrapper(tmp_path):
    p = tmp_path / "one.json"
    p.write_text(json.dumps({"cases": [_case()]}, ensure_ascii=False), encoding="utf-8")
    assert len(bench.load_cases(str(p))) == 1


def test_load_cases_skips_excel_lock_files(tmp_path):
    """Excel 打开时生成的 ~$xxx.xlsx 是锁文件，读它会抛异常。"""
    spec.write_workbook([_case()], str(tmp_path / "cases.xlsx"), "ui")
    (tmp_path / "~$cases.xlsx").write_bytes(b"junk")
    assert len(bench.load_cases(str(tmp_path))) == 1


# ------------------------------------------------------------ CLI
def test_main_writes_json(tmp_path):
    src = tmp_path / "cases.json"
    src.write_text(json.dumps([_case()], ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out.json"
    assert bench.main(["--cases", str(src), "--json", str(out)]) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert "product" in data and data["product"]["total"] == 1


def test_gold_dir_has_459_cases_once():
    """金标准必须能读到，且只算一遍（同目录两种格式不重复计）。

    项目金标准是「按模块分组」的 dict（{组名: {"cases": [...]}}），不摊平就是
    0 条——「没有基线可对照」会静默通过。条数不写死：和文件里逐组 len(cases)
    对账，只守下限防归零。（声明字段 case_count 与实际不符，不能拿来对数。）
    """
    p = bench.gold_path("商用大数据")
    if not os.path.exists(p):
        pytest.skip("没有金标准样本文件")
    rows = bench.load_cases(p)
    raw = json.load(open(p, encoding="utf-8"))
    expect = sum(len(v.get("cases") or []) for v in raw.values())
    assert len(rows) == expect, f"金标准读到 {len(rows)} 条，文件里 {expect} 条"
    assert len(rows) > 400, f"金标准只读到 {len(rows)} 条，疑似格式没认"
