"""可复现性门禁：同 HEAD 多次 pytest 结果/告警一致才通过。"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

import check_reproducible as gate  # noqa: E402


def _xml(cases: str = "") -> str:
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<testsuites><testsuite tests="2">'
            + (cases or
               '<testcase classname="tests.test_x" name="test_a"/>'
               '<testcase classname="tests.test_x" name="test_b"/>')
            + '</testsuite></testsuites>')


def _stdout(warning: str = "") -> str:
    if not warning:
        return "2 passed in 0.01s\n"
    return ("2 passed in 0.01s\n\n"
            "=============================== warnings summary ===============================\n"
            "tests/test_x.py::test_a\n"
            "  /tmp/project/core/x.py:10: UserWarning: " + warning + "\n"
            "\n-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html\n")


def _runner(scripts):
    calls = {"n": 0}

    def run(cmd, cwd, timeout):
        i = calls["n"]
        calls["n"] += 1
        xml = next(a.split("=", 1)[1] for a in cmd if a.startswith("--junitxml="))
        with open(xml, "w", encoding="utf-8") as f:
            f.write(scripts[i][0])
        return scripts[i][1], scripts[i][2], ""

    return run


def _result(out):
    with open(os.path.join(str(out), "result.json"), encoding="utf-8") as f:
        return json.load(f)


def test_gate_passes_when_three_runs_match(tmp_path):
    scripts = [(_xml(), 0, _stdout("same warning"))] * 3
    code = gate.main(["--runs", "3", "--out", str(tmp_path), "--python", "PY"],
                     runner=_runner(scripts))
    assert code == 0
    data = _result(tmp_path)
    assert data["status"] == "PASS" and data["runs"] == 3
    assert data["head"]
    assert data["mismatches"] == [] and data["failing_tests"] == []
    assert data["run_details"][0]["passed"] == 2
    assert data["run_details"][0]["warnings"] == ["UserWarning: same warning"]
    assert os.path.isfile(os.path.join(str(tmp_path), "run_3.log"))


def test_gate_fails_on_count_mismatch(tmp_path):
    second = _xml('<testcase classname="t" name="test_a"/>'
                  '<testcase classname="t" name="test_b"><skipped/></testcase>')
    scripts = [(_xml(), 0, _stdout()), (second, 0, _stdout()),
               (_xml(), 0, _stdout())]
    code = gate.main(["--runs", "3", "--out", str(tmp_path), "--python", "PY"],
                     runner=_runner(scripts))
    assert code == 1
    data = _result(tmp_path)
    assert data["status"] == "FAIL"
    assert {m["kind"] for m in data["mismatches"]} == {"passed", "skipped"}


def test_gate_fails_on_warning_mismatch(tmp_path):
    scripts = [(_xml(), 0, _stdout("warning A")),
               (_xml(), 0, _stdout("warning B")),
               (_xml(), 0, _stdout("warning A"))]
    code = gate.main(["--runs", "3", "--out", str(tmp_path), "--python", "PY"],
                     runner=_runner(scripts))
    assert code == 1
    data = _result(tmp_path)
    assert data["status"] == "FAIL"
    assert data["mismatches"][0]["kind"] == "warnings"
    assert data["mismatches"][0]["counts"] == [1, 1, 1]


def test_gate_fails_and_saves_failure_name_and_traceback(tmp_path):
    failed = _xml(
        '<testcase classname="t" name="test_a"/>'
        '<testcase classname="t" name="test_b">'
        '<failure message="boom">Traceback (most recent call last):'
        ' AssertionError: boom</failure></testcase>')
    scripts = [(_xml(), 0, _stdout()), (failed, 1, "1 failed\n"),
               (_xml(), 0, _stdout())]
    code = gate.main(["--runs", "3", "--out", str(tmp_path), "--python", "PY"],
                     runner=_runner(scripts))
    assert code == 1
    data = _result(tmp_path)
    assert data["status"] == "FAIL"
    assert data["failing_tests"][0]["name"] == "t::test_b"
    assert "Traceback" in data["failing_tests"][0]["traceback"]
    assert data["run_details"][1]["failed"] == 1
