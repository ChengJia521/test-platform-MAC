"""CI 多维门禁的回归（阶段6 + 契约漂移维）。

判定层是纯函数（`evaluate`），所以这里全部离线：喂假快照验各维判定、
阈值边界、跳过语义、退出码；只有「读 result.json」这一维用 tmp 目录造真文件。
不跑真 pytest、不真生成脚本（那是 CI 自己的活）。
"""

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import ci_gate as cg  # noqa: E402


def _snap(**over):
    snap = {
        "unit": {"passed": 530, "failed": 0},
        "audit": {"violations": 0, "lines": 6096},
        "judgeable": {"coverage": 0.711, "total": 377, "todo": 109},
        "pass_rate": {"passed": 75, "total": 98, "run": "20261029-210009"},
        "drift": {"status": "same", "apis": [], "summary": "契约无漂移"},
    }
    snap.update(over)
    return snap


def _cfg(**over):
    cfg = dict(cg.DEFAULTS)
    cfg.update(over)
    return cfg


def _dim(res, key):
    return next(d for d in res["dims"] if d["key"] == key)


# ------------------------------------------------------------------ 判定
def test_all_dimensions_pass():
    res = cg.evaluate(_snap(), _cfg())
    assert res["ok"] is True and res["passed"] == 5 and res["total"] == 5
    assert [d["key"] for d in res["dims"]] == ["unit", "audit", "judgeable",
                                               "pass_rate", "drift"]


def test_each_dimension_can_fail_alone():
    cases = {
        "unit": {"unit": {"passed": 528, "failed": 0}},          # 条数掉了
        "audit": {"audit": {"violations": 2}},
        "judgeable": {"judgeable": {"coverage": 0.60}},
        "pass_rate": {"pass_rate": {"passed": 60, "total": 98}},
        "drift": {"drift": {"status": "drifted", "summary": "1 个接口漂移",
                            "apis": [{"api": "GET /x", "changes": ["字段删除"]}]}},
    }
    for dim, over in cases.items():
        res = cg.evaluate(_snap(**over), _cfg())
        assert res["ok"] is False, dim
        assert _dim(res, dim)["ok"] is False, dim
        assert res["passed"] == 4, dim


def test_drift_no_baseline_and_missing_are_red():
    """无基线是失败态；完全没采集这一维也是红——都不许静默绿。"""
    nb = cg.evaluate(_snap(drift={"status": "no_baseline", "apis": [],
                                  "summary": "没有契约基线"}), _cfg())
    assert _dim(nb, "drift")["ok"] is False
    assert "基线" in _dim(nb, "drift")["detail"]
    missing = cg.evaluate({"pass_rate": {"skip": True}}, _cfg())
    assert _dim(missing, "drift")["ok"] is False
    err = cg.evaluate(_snap(drift={"status": "error", "note": "新契约读不到"}), _cfg())
    assert _dim(err, "drift")["ok"] is False


def test_unit_failures_and_errors_both_red():
    """有 failed 就红（条数够也不行）；采集异常也算红。"""
    assert cg.evaluate(_snap(unit={"passed": 530, "failed": 1}), _cfg())["ok"] is False
    assert cg.evaluate(_snap(unit={"passed": 0, "failed": 0, "error": True}),
                       _cfg())["ok"] is False


def test_threshold_boundary_is_inclusive():
    """等于阈值算过（>= 而不是 >），否则阈值数字会骗人。"""
    res = cg.evaluate(_snap(unit={"passed": 530, "failed": 0},
                            audit={"violations": 0, "lines": 1},
                            judgeable={"coverage": 0.70, "total": 10, "todo": 3},
                            pass_rate={"passed": 75, "total": 100}),
                      _cfg(min_passed=530, max_violations=0,
                           min_judgeable=0.70, min_pass_rate=0.75))
    assert res["ok"] is True
    # 差一点点就红
    assert cg.evaluate(_snap(judgeable={"coverage": 0.6999, "total": 10, "todo": 3}),
                       _cfg())["ok"] is False


def test_missing_collection_is_red_not_silently_green():
    """采不到数（None）必须红：门禁最怕「没测到但显示通过」。"""
    res = cg.evaluate({"pass_rate": {"passed": 0, "total": 0, "run": ""}},
                      _cfg(require_run=True))
    assert _dim(res, "audit")["ok"] is False
    assert _dim(res, "judgeable")["ok"] is False
    assert _dim(res, "pass_rate")["ok"] is False
    assert _dim(res, "unit")["ok"] is False


def test_skip_semantics_do_not_hide_failures():
    """跳过只能出现在被显式跳过的维度上，且跳过项不计入分母。"""
    res = cg.evaluate(_snap(), _cfg(skip_unit=True))
    assert _dim(res, "unit")["skip"] is True
    assert res["total"] == 4 and res["passed"] == 4 and res["ok"] is True
    res2 = cg.evaluate(_snap(pass_rate={"skip": True, "note": "无运行记录"},
                             drift={"skip": True, "note": "未提供本轮契约"}),
                       _cfg(require_run=False))
    assert _dim(res2, "pass_rate")["skip"] is True
    assert _dim(res2, "drift")["skip"] is True and res2["ok"] is True


def test_format_report_marks_each_line():
    ok = cg.format_report(cg.evaluate(_snap(), _cfg()))
    assert ok.splitlines()[-1] == "RESULT: PASS (5/5)"
    assert ok.count("PASS") == 6
    bad = cg.format_report(cg.evaluate(_snap(audit={"violations": 3}), _cfg()))
    assert bad.splitlines()[-1] == "RESULT: FAIL (4/5)"
    # 中文宽度不同，别按字符位置断言；只认「这一行既有维名又有 FAIL」
    line = next(ln for ln in bad.splitlines() if "生成审计" in ln)
    assert "FAIL" in line and "[2/5]" in line
    assert "None" not in bad              # 采不到数不能打印 "None 行"


# ------------------------------------------------------------------ 采集
def test_pass_rate_reads_result_json(tmp_path, monkeypatch):
    """显式 run-id 时按它的 result.json 计数（挑样本的细活见 test_ci_gate_run）。"""
    proj = "门禁测试项目"
    root = tmp_path / "data" / "projects" / proj / "runs"
    (root / "20261002-020202").mkdir(parents=True)
    (root / "20261002-020202" / "result.json").write_text(
        json.dumps({"total": 10, "passed": 9, "failed": 1, "skipped": 0}),
        encoding="utf-8")
    (root / "20261003-030303").mkdir(parents=True)       # 最新但坏文件
    (root / "20261003-030303" / "result.json").write_text("{bad", encoding="utf-8")
    monkeypatch.setattr(cg, "ROOT", str(tmp_path))
    monkeypatch.setattr(cg._run_sample, "ROOT", str(tmp_path))
    got = cg.collect_pass_rate(_cfg(project=proj, run_id="20261002-020202"))
    assert got["passed"] == 9 and got["total"] == 10


def test_no_run_is_red_when_required(tmp_path, monkeypatch):
    monkeypatch.setattr(cg, "ROOT", str(tmp_path))
    monkeypatch.setattr(cg._run_sample, "ROOT", str(tmp_path))
    miss = cg.collect_pass_rate(_cfg(project="空项目", require_run=True))
    assert miss["total"] == 0 and "没有 result.json" in miss["note"]
    soft = cg.collect_pass_rate(_cfg(project="空项目", require_run=False))
    assert soft["skip"] is True


def test_missing_case_xlsx_is_reported_not_crashed():
    """采不到数要说「未配置」，不能返回 -1 那种假数字（-1 会被当违规数）。"""
    got = cg.collect_generate(_cfg(case_xlsx="/nope/input.xlsx"))
    assert got["audit"]["violations"] is None
    assert "未配置用例文件" in got["audit"]["note"]
    assert got["judgeable"]["coverage"] is None
    assert cg.evaluate({"audit": got["audit"], "judgeable": got["judgeable"],
                        "pass_rate": {"skip": True}}, _cfg())["ok"] is False


# ------------------------------------------------------------------ CLI
def test_main_exit_codes_and_json_output(tmp_path):
    snap = _snap()
    assert cg.main(["--no-unit"], gather_fn=lambda cfg: snap) == 0
    assert cg.main([], gather_fn=lambda cfg: _snap(audit={"violations": 1})) == 1
    out = tmp_path / "gate.json"
    code = cg.main(["--no-unit", "--json", str(out)],
                   gather_fn=lambda cfg: _snap(pass_rate={"passed": 1, "total": 2}))
    assert code == 1 and out.is_file()
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["ok"] is False and len(data["dims"]) == 5
    assert cg.main(["--help"]) == 0


def test_collect_drift_skips_without_contract_and_reports_no_baseline(
        tmp_path, monkeypatch):
    """没给本轮契约 → SKIP（不冒充通过）；给了但没基线 → no_baseline（红）。"""
    assert cg.collect_drift(_cfg(contract_current="", _root=str(tmp_path)))["skip"] is True

    cur = tmp_path / "cur.json"
    cur.write_text(json.dumps({"spec": {"paths": {
        "/x": {"get": {"responses": {"200": {}}}}}}}), encoding="utf-8")
    monkeypatch.setattr(cg, "ROOT", str(tmp_path))     # 空仓库 → 没有归档基线
    got = cg.collect_drift(_cfg(project="空项目", contract_current=str(cur)))
    assert got["status"] == "no_baseline"

    bad = tmp_path / "bad.json"
    bad.write_text("{不是 json", encoding="utf-8")
    err = cg.collect_drift(_cfg(project="空项目", contract_current=str(bad)))
    assert err["status"] == "error" and "读不到" in err["note"]


def test_config_file_override(tmp_path):
    p = tmp_path / "ci_gate.json"
    p.write_text(json.dumps({"min_pass_rate": 0.9, "min_passed": 999,
                             "unknown_key": 1}), encoding="utf-8")
    cfg = cg.load_config(str(p))
    assert cfg["min_pass_rate"] == 0.9 and cfg["min_passed"] == 999
    assert "unknown_key" not in cfg           # 未知键不污染配置
    assert cfg["min_judgeable"] == cg.DEFAULTS["min_judgeable"]
    repo = cg.load_config()                   # 仓库自带的 ci_gate.json 必须可读
    assert repo["min_passed"] >= 500 and repo["max_violations"] == 0


def test_offline_mode_skips_pass_rate_without_hiding_failures():
    """--mode offline：通过率维显式 SKIP (offline)，不拖累退出码；其余维照常判。"""
    snap = _snap(pass_rate={"passed": 0, "total": 0, "reject": True})
    res = cg.evaluate(snap, _cfg(mode="offline"))
    pr = _dim(res, "pass_rate")
    assert pr["skip"] is True and pr["ok"] is True
    assert "SKIPPED (offline)" in pr["detail"]
    assert res["ok"] is True
    # 其余维度仍可单独失败，不被离线模式掩盖
    bad = cg.evaluate(_snap(audit={"violations": 3}, pass_rate={"skip": True}), _cfg(mode="offline"))
    assert bad["ok"] is False and _dim(bad, "audit")["ok"] is False


def test_offline_mode_main_exit_code_zero_even_without_run():
    snap = _snap(pass_rate={"passed": 0, "total": 0, "reject": True})
    assert cg.main(["--mode", "offline", "--no-unit"], gather_fn=lambda cfg: snap) == 0
    assert cg.main(["--mode", "offline", "--no-unit"], gather_fn=lambda cfg: _snap(audit={"violations": 1})) == 1
