# -*- coding: utf-8 -*-
"""门禁「运行样本」取数的回归：挑哪一次 run、够不够格当全量。

为什么单列一组：通过率维最容易变成假绿/假红的一维——
- 目录倒序取最新 → 一次 16 条子集验证就让门禁整天红（红久了没人看）；
- 反过来「找不到全量就退成子集」→ 门禁显示 PASS 但只测了 16% 的东西。

所以这里锁三件事：① 分母来自用例文件而不是谁自称全量；② 子集 run 必须被
跳过而不是被采用；③ 全都不达标时给「样本不合格」而不是编一个通过率。
"""

from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import ci_gate as cg            # noqa: E402
import ci_gate_run as cgr       # noqa: E402
from core.agents.case_agent import spec_io  # noqa: E402


def _xlsx(path, n: int):
    """造 n 条用例的真 xlsx（走平台自己的写出器，不手搓列）。"""
    cases = [{"模块": "模块A", "用例标题": "场景%d" % i, "前置条件": "已登录",
              "测试步骤": "1、打开页面", "预期结果": "1、页面打开",
              "优先级": "P1", "备注": "", "页面菜单": "/a"}
             for i in range(n)]
    spec_io.write_workbook(cases, str(path))
    return str(path)


def _run(root, name: str, n_tests: int, passed: int, total: int,
         snapshot: int | None = None):
    """造一次 run。snapshot 非 None 时同时写 `input.xlsx`（执行当时的用例快照）。"""
    d = root / name
    d.mkdir(parents=True)
    body = "".join("def test_%02d():\n    pass\n\n" % i for i in range(n_tests))
    (d / "script.py").write_text("import os\n\n\n" + body, encoding="utf-8")
    (d / "result.json").write_text(json.dumps(
        {"passed": passed, "total": total, "failed": total - passed,
         "base_cases": 0, "skipped": 0}), encoding="utf-8")
    if snapshot is not None:
        _xlsx(d / "input.xlsx", snapshot)
    return d


def _stack(tmp_path, monkeypatch):
    """把「项目根」换到 tmp：`ci_gate_run` 与 `ci_gate` 各自的 ROOT 都要换。"""
    monkeypatch.setattr(cgr, "ROOT", str(tmp_path))
    monkeypatch.setattr(cg, "ROOT", str(tmp_path))
    return tmp_path / "data" / "projects" / "样本项目" / "runs"


def test_script_cases_counts_test_functions(tmp_path):
    p = tmp_path / "s.py"
    p.write_text("def _step_01():\n    pass\n\n\ndef test_a():\n    pass\n\n"
                 "def test_b():\n    pass\n", encoding="utf-8")
    assert cgr.script_cases(str(p)) == 2          # _step_ 是辅助函数，不算用例


def test_script_cases_survives_broken_or_missing_file(tmp_path):
    bad = tmp_path / "bad.py"
    bad.write_text("def test_a(:\n", encoding="utf-8")
    assert cgr.script_cases(str(bad)) == 0
    assert cgr.script_cases(str(tmp_path / "nope.py")) == 0


def test_picks_newest_full_run_skipping_subset(tmp_path, monkeypatch):
    """最新的 run 是 2 条子集验证，更早那次才是 10 条全量 → 必须取早的。"""
    root = _stack(tmp_path, monkeypatch)
    xlsx = _xlsx(tmp_path / "cases.xlsx", 10)
    _run(root, "20261001-010101", 10, 9, 10)      # 全量
    _run(root, "20261002-020202", 2, 2, 2)        # 子集验证（最新）
    got = cgr.pick({"project": "样本项目", "case_xlsx": xlsx})
    assert got["ok"] is True
    assert got["run"] == "20261001-010101"
    assert got["cases"] == 10 and got["full_cases"] == 10
    assert got["cover"] == 1.0


def test_all_runs_subset_is_rejected_not_counted(tmp_path, monkeypatch):
    """一次全量都没有时，不能拿子集凑通过率，必须报「样本不合格」。"""
    root = _stack(tmp_path, monkeypatch)
    xlsx = _xlsx(tmp_path / "cases.xlsx", 10)
    _run(root, "20261002-020202", 2, 2, 2)
    monkeypatch.delenv("CASE_XLSX", raising=False)
    got = cgr.collect_pass_rate({"project": "样本项目", "case_xlsx": xlsx})
    assert got.get("reject") is True
    assert "16" not in got.get("note", "")        # 别把百分比写进措辞断言
    assert "2/10" in got["note"] and "重跑全量" in got["note"]
    dim = next(d for d in cg.evaluate({"pass_rate": got, "audit": {"violations": 0},
                                       "judgeable": {"coverage": 0.9}},
                                      dict(cg.DEFAULTS, skip_unit=True))["dims"]
               if d["key"] == "pass_rate")
    assert dim["ok"] is False and "样本不合格" in dim["detail"]


def test_pinned_run_is_respected_even_if_subset(tmp_path, monkeypatch):
    """--run-id 是人工验子集的口子；尊重它，但要把覆盖率写进附注。"""
    root = _stack(tmp_path, monkeypatch)
    xlsx = _xlsx(tmp_path / "cases.xlsx", 10)
    _run(root, "20261001-010101", 10, 10, 10)
    _run(root, "20261002-020202", 3, 3, 3)
    got = cgr.collect_pass_rate({"project": "样本项目", "case_xlsx": xlsx,
                                 "run_id": "20261002-020202"})
    assert got["run"] == "20261002-020202" and not got.get("reject")
    assert "3/10" in got["note"]


def test_pinned_run_missing_is_red(tmp_path, monkeypatch):
    _stack(tmp_path, monkeypatch)
    got = cgr.collect_pass_rate({"project": "样本项目", "run_id": "20260101-000000"})
    assert got.get("reject") is True and "不存在" in got["note"]


def test_no_case_file_means_unknown_denominator(tmp_path, monkeypatch):
    """没配用例文件时不假装全量：明确说分母未知，而不是算个 100% 哄人。"""
    root = _stack(tmp_path, monkeypatch)
    _run(root, "20261001-010101", 5, 5, 5)
    got = cgr.collect_pass_rate({"project": "样本项目"})
    assert not got.get("reject") and got["passed"] == 5
    assert "分母未知" in got["note"]


def test_case_xlsx_prefers_config_then_newest_in_project_cases(tmp_path, monkeypatch):
    runs = _stack(tmp_path, monkeypatch)
    ui = runs.parent / "cases" / "ui"
    ui.mkdir(parents=True)
    old = _xlsx(ui / "旧用例.xlsx", 3)
    new = _xlsx(ui / "新用例.xlsx", 4)
    _xlsx(ui / "新用例.xlsx.bak-20260101", 99)    # 人工备份不是用例源
    os.utime(old, (1, 1))
    assert cgr.case_xlsx_of({"project": "样本项目"}) == new
    assert cgr.case_xlsx_of({"project": "样本项目", "case_xlsx": old}) == old
    # 配置了但文件不存在 → 空串（提示未配置），不能悄悄退成目录里那份
    assert cgr.case_xlsx_of({"project": "样本项目",
                             "case_xlsx": str(tmp_path / "x.xlsx")}) == ""


def test_base_url_from_config_then_env_profile(tmp_path, monkeypatch):
    assert cgr.base_url({"base_url": "http://a.test/"}) == "http://a.test/"
    prof = tmp_path / "data" / "projects" / "样本项目" / "config"
    prof.mkdir(parents=True)
    (prof / "env_profile.json").write_text(
        json.dumps({"base_url": "http://b.test/"}, ensure_ascii=False),
        encoding="utf-8")
    monkeypatch.setattr("core.project_config._ROOT", str(tmp_path))
    from core import project_config
    project_config.clear_cache()
    assert cgr.base_url({"project": "样本项目"}) == "http://b.test/"
    project_config.clear_cache()
    assert cgr.base_url({"project": "无档案项目"}) == ""   # 拿不到就空，不编


def test_case_todo_stat_counts_cases_not_assertions():
    """按用例口径：一条用例只要有一处 TODO 就算「要人工进去补」。"""
    from ci_gate_run import case_todo_stat
    script = (
        "def test_01_a(page):\n"
        "    expect(page).to_be_visible()\n"
        "def test_02_b(page):\n"
        "    # TODO: 需人工补断言\n"
        "    pass\n"
        "def test_03_c(page):\n"
        "    expect(page).to_have_url('x')\n")
    st = case_todo_stat(script)
    assert st == {"cases": 3, "todo_cases": 1}


def test_case_todo_stat_never_fabricates_on_empty_script():
    from ci_gate_run import case_todo_stat
    assert case_todo_stat("") == {"cases": 0, "todo_cases": 0}



def test_denominator_comes_from_run_snapshot_not_latest_xlsx(tmp_path, monkeypatch):
    """分母取 run 自己的快照：用例文件后来被替换（98→13 条）也不影响历史 run。

    这正是真机踩到的：改完代码顺手生成了个 13 条的新用例文件，「项目最新 xlsx」
    一换，98 个 test 的历史 run 覆盖率变成 754%，被判「全量覆盖」——一次假绿。
    """
    root = _stack(tmp_path, monkeypatch)
    cases_dir = root.parent / "cases" / "ui"
    cases_dir.mkdir(parents=True)
    old = _xlsx(cases_dir / "旧用例.xlsx", 10)
    _run(root, "20261001-010101", 10, 9, 10, snapshot=10)     # 按 10 条跑的全量
    _xlsx(cases_dir / "新用例.xlsx", 2)                        # 后来生成的小文件
    got = cgr.pick({"project": "样本项目"})
    assert got["run"] == "20261001-010101"
    assert got["denom_src"] == "run"
    assert got["full_cases"] == 10 and got["cover"] == 1.0     # 不是 10/2=500%
    assert old


def test_mismatched_denominator_is_rejected_not_fake_green(tmp_path, monkeypatch):
    """没有快照时退回配置分母，但「脚本用例数 ≫ 分母」必须判不合格。"""
    root = _stack(tmp_path, monkeypatch)
    xlsx = _xlsx(tmp_path / "cases.xlsx", 2)                   # 分母只有 2 条
    _run(root, "20261001-010101", 10, 10, 10)                  # 却跑了 10 个 test
    got = cgr.collect_pass_rate({"project": "样本项目", "case_xlsx": xlsx})
    assert got.get("reject") is True
    assert "不匹配" in got["note"] and "重跑全量" in got["note"]


def test_snapshot_missing_falls_back_to_config_denominator(tmp_path, monkeypatch):
    """老 run 没有 input.xlsx：退回配置分母，行为与改动前一致。"""
    root = _stack(tmp_path, monkeypatch)
    xlsx = _xlsx(tmp_path / "cases.xlsx", 10)
    _run(root, "20261001-010101", 10, 9, 10)                   # 不写快照
    got = cgr.pick({"project": "样本项目", "case_xlsx": xlsx})
    assert got["denom_src"] == "config" and got["full_cases"] == 10
    assert got["ok"] is True and got["cover"] == 1.0


def test_relative_case_xlsx_resolves_against_repo_root(tmp_path, monkeypatch):
    """配置写相对路径时，cwd 不是仓库根也要解析到。

    否则 `os.path.isfile` 判假 → 静默退回「目录里最新一份」，分母悄悄换成另一个
    文件，通过率整体失真，而报告上看不出任何异常（实测被两份 8 条残稿抢先）。
    """
    root = tmp_path / "repo"
    (root / "cases").mkdir(parents=True)
    _xlsx(root / "cases" / "用例.xlsx", 5)
    monkeypatch.setattr(cgr, "ROOT", str(root))
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    got = cgr.case_xlsx_of({"case_xlsx": "cases/用例.xlsx"})
    assert os.path.isabs(got) and os.path.isfile(got)
    # 确实不存在时仍返回空串（报「未配置」），不凭相对路径蒙一个
    assert cgr.case_xlsx_of({"case_xlsx": "cases/没有这份.xlsx"}) == ""
