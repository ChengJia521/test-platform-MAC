"""收集口径：用例数 vs 测试实例数，两个数必须能对上。

批量上传用例带 `@pytest.mark.parametrize("batch_file", [...])`，一条用例按
数据文件展开成 N 个实例。执行页说「共 98 条用例可执行」、进度页说「/103」，
用户会当成「少跑了 5 条」来报 bug —— 所以两个数都要带出去并在页面上写明白。

钉住四件事：
1. 节点 id 解析（扁平 `::` 输出 与 树形 `<Function …>` 兜底两种）；
2. `_collect_counts` 用真实 pytest 跑出来的 用例数/实例数；
3. `_expand_note` 只在真有展开时给文案（数字对不上宁可不说）；
4. 进度页 / 磁盘还原都带 base，页面里有承载拆分的那一行。
"""

import os
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import web.app2 as app2             # noqa: E402
import web.exec_jobs as exec_jobs   # noqa: E402
from core import runs               # noqa: E402

FLAT = """\
data/projects/演示/runs/x/script.py::test_1_正向[chromium]
data/projects/演示/runs/x/script.py::test_2_异常[chromium-a.xlsx]
data/projects/演示/runs/x/script.py::test_2_异常[chromium-b.xlsx]
data/projects/演示/runs/x/script.py::test_3_边界[chromium]

3 tests collected in 0.02s
"""

TREE = """\
collected 3 items

<Dir test-platform>
  <Module script.py>
              <Function test_1_正向[chromium]>
              <Function test_2_异常[chromium-a.xlsx]>
              <Function test_2_异常[chromium-b.xlsx]>
"""


def test_parse_flat_node_ids():
    ids = exec_jobs._node_ids(FLAT)
    assert len(ids) == 4
    assert ids[0].endswith("::test_1_正向[chromium]")


def test_tree_output_fallback():
    """-v 与 -q 同时给时 pytest 打树形；解析不能因此归零。"""
    ids = exec_jobs._node_ids(TREE)
    assert len(ids) == 3
    assert ids[1].split("[")[0].endswith("test_2_异常")


def test_match_total_prefers_summary_line():
    assert exec_jobs._match_total(FLAT) == 3
    assert exec_jobs._match_total("collected 7 items") == 7
    assert exec_jobs._match_total("没有任何汇总行") == 0


def test_collect_counts_splits_cases_and_instances(tmp_path):
    """真跑一次 pytest：3 个函数 + 一条 3 参数 = 5 个实例、3 条用例。"""
    script = tmp_path / "script.py"
    script.write_text(
        "import pytest\n\n"
        "def test_a():\n    assert True\n\n"
        "def test_b():\n    assert True\n\n"
        '@pytest.mark.parametrize("f", ["1.xlsx", "2.xlsx", "3.xlsx"])\n'
        "def test_c(f):\n    assert f\n",
        encoding="utf-8")
    env = app2._pytest_env({"BASE_URL": "http://127.0.0.1:1"})
    counts = exec_jobs.collect_counts(str(script), str(tmp_path / "allure"), env)
    assert counts["total"] == 5, counts
    assert counts["base"] == 3, counts


def test_collect_counts_returns_zero_when_script_broken(tmp_path):
    """收集失败不能让执行页 500：两个数都回 0，页面就不显示展开行。"""
    bad = tmp_path / "bad.py"
    bad.write_text("def test_x(:\n", encoding="utf-8")
    env = app2._pytest_env({"BASE_URL": "http://127.0.0.1:1"})
    counts = exec_jobs.collect_counts(str(bad), str(tmp_path / "allure"), env)
    assert counts == {"total": 0, "base": 0}


@pytest.mark.parametrize("base,total,want", [
    (98, 103, "98 条用例 + 5 条数据文件展开"),
    (103, 103, ""),      # 没有展开：不显示该行
    (0, 103, ""),        # 拿不到用例数：宁可不写，也不写「0 条用例」
    (98, 0, ""),         # 拿不到实例数
    (103, 98, ""),       # 数字对不上（历史脏数据）：不显示
    (98, None, ""),
    ("98", "103", "98 条用例 + 5 条数据文件展开"),
])
def test_expand_note(base, total, want):
    assert app2._expand_note(base, total) == want


def test_collect_json_roundtrip(tmp_path):
    app2.save_collect(str(tmp_path), {"total": 103, "base": 98})
    assert app2.load_collect(str(tmp_path)) == {"total": 103, "base": 98}
    # 目录里没有 collect.json（旧归档）不能抛
    assert app2.load_collect(str(tmp_path / "缺失")) == {}


def test_progress_carries_base(tmp_path):
    """进度接口必须带 base：页面靠它算「98 + 5」。

    直接往 job 表塞一条，不调 start()——start() 会真起一轮 pytest，
    自测产物还会落到平台根目录（`report/` 是相对 cwd 算出来的）。
    """
    rid = "29990101-000000"
    exec_jobs._JOBS[rid] = {
        "run_id": rid, "run": {"run_id": rid, "dir": str(tmp_path)},
        "state": "running", "total": 103, "base": 98, "t0": time.time(),
        "stopping": False, "rc": None, "error": "",
    }
    try:
        p = exec_jobs.progress(rid)
        assert p["total"] == 103 and p["base"] == 98
    finally:
        exec_jobs._JOBS.pop(rid, None)


def test_from_disk_restores_base(monkeypatch, tmp_path):
    """服务重启后从 result.json 还原，拆分数字不能丢。"""
    monkeypatch.setattr(runs, "find_run", lambda rid: {"dir": str(tmp_path)})
    monkeypatch.setattr(runs, "read_result",
                        lambda d: {"total": 103, "passed": 12, "failed": 5,
                                   "base_cases": 98})
    p = exec_jobs.progress("29990101-000001")
    assert p["state"] == "done" and p["total"] == 103 and p["base"] == 98


def test_finalize_writes_base_cases(monkeypatch, tmp_path):
    """result.json 要落 base_cases/instances，否则重启后页面只剩实例数。"""
    saved = {}
    monkeypatch.setattr(runs, "save_result", lambda run, d: saved.update(d))
    run = {"dir": str(tmp_path), "project": "口径测试"}
    app2._finalize_run(run, "s.py", {"BASE_URL": "u"}, -2, "起不来",
                       "2026-10-27 10:00:00", 0.0, "标题", "ui",
                       counts={"total": 103, "base": 98})
    assert saved["base_cases"] == 98 and saved["instances"] == 103


def test_progress_page_has_breakdown_slot():
    """页面要有承载拆分的元素与文案，否则后端算对也没人看得到。"""
    html = app2._ui_progress_page("29990101-000002")
    assert 'id="exp"' in html
    assert 'id="unit"' in html
    assert "条测试实例" in html        # JS 里的口径文案
    assert "跳过按用例计" in html
