"""失败截图链路：pytest 参数、截图索引、收尾汇总。

钉住四件事，都是改一处就会静默失效的地方：
1. `--output` 必须是正斜杠（反斜杠在 PYTEST_ADDOPTS 场景被当转义，png 静默丢失）；
2. `--confcutdir` 指向平台根，否则平台根的 conftest 钩子根本不加载；
3. 截图短名在中文/emoji/参数化下都得是 ASCII 且互不覆盖；
4. `_finalize_run` 必须把 broken 与 failed 分开写，且带上截图路径。
"""

import json
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _load_root_conftest():
    """按路径加载**平台根** conftest（截图钩子）。

    `import conftest` 会命中 tests/conftest.py（同名单模块，tests 目录在 sys.path 前），
    拿不到根目录那份，所以这里显式按文件路径加载。
    """
    import importlib.util
    path = os.path.join(ROOT, "conftest.py")
    spec = importlib.util.spec_from_file_location("_root_conftest", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


shot_hook = _load_root_conftest()
import web.app2 as app2  # noqa: E402


# ---------------------------------------------------------------- pytest 参数

def test_shot_dir_is_sibling_of_allure_results():
    got = app2._shot_dir_of(os.path.join("a", "run", "report", "allure-results"))
    assert got.replace(os.sep, "/").endswith("run/report/artifacts")


def test_args_include_screenshot_and_output(tmp_path, monkeypatch):
    monkeypatch.setattr(app2, "_has_module", lambda py, m: True)
    monkeypatch.setattr(app2, "_has_allure", lambda py: True)
    res = str(tmp_path / "report" / "allure-results")
    args = app2._pytest_args("PY", str(tmp_path / "script.py"), res, {})
    joined = " ".join(args)
    assert "--screenshot=only-on-failure" in joined
    out = [a for a in args if a.startswith("--output=")][0]
    # 正斜杠是硬要求：反斜杠会让 pytest-playwright 的 --output 解析失败、png 不落盘
    assert "\\" not in out, out
    assert out.endswith("/report/artifacts"), out


def test_args_create_output_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(app2, "_has_module", lambda py, m: True)
    monkeypatch.setattr(app2, "_has_allure", lambda py: True)
    res = str(tmp_path / "report" / "allure-results")
    app2._pytest_args("PY", str(tmp_path / "script.py"), res, {})
    # 目录不先建好，pytest-playwright 只在日志里嘀咕一句，一张 png 都不落
    assert os.path.isdir(tmp_path / "report" / "artifacts")


def test_collect_only_has_no_screenshot(tmp_path, monkeypatch):
    monkeypatch.setattr(app2, "_has_module", lambda py, m: True)
    monkeypatch.setattr(app2, "_has_allure", lambda py: True)
    res = str(tmp_path / "report" / "allure-results")
    joined = " ".join(app2._pytest_args("PY", str(tmp_path / "s.py"), res, {},
                                        collect_only=True))
    assert "--screenshot" not in joined and "--output" not in joined
    # 收集阶段也不许造 artifacts 目录（和 --alluredir 同理）
    assert not os.path.isdir(tmp_path / "report" / "artifacts")


def test_confcutdir_points_to_platform_root(tmp_path, monkeypatch):
    monkeypatch.setattr(app2, "_has_module", lambda py, m: False)
    monkeypatch.setattr(app2, "_has_allure", lambda py: False)
    script = os.path.join(app2.store.ROOT, "data", "projects", "_test", "s.py")
    args = app2._pytest_args("PY", script, str(tmp_path / "r"), {})
    conf = [a for a in args if a.startswith("--confcutdir=")][0]
    assert "\\" not in conf
    assert conf.endswith("test-platform")
    assert "--noconftest" not in args
    assert f"--rootdir={app2.store.ROOT.replace(os.sep, '/')}" in args


def test_script_outside_platform_uses_noconftest_and_script_rootdir(
        tmp_path, monkeypatch):
    """pytest 8.x 下平台外脚本不能以平台根为 confcutdir/rootdir。"""
    monkeypatch.setattr(app2, "_has_module", lambda py, m: False)
    monkeypatch.setattr(app2, "_has_allure", lambda py: False)
    args = app2._pytest_args("PY", str(tmp_path / "s.py"), str(tmp_path / "r"), {})
    assert "--noconftest" in args
    assert not any(a.startswith("--confcutdir=") for a in args)
    assert f"--rootdir={tmp_path.as_posix()}" in args


def test_stray_conftest_forces_noconftest(tmp_path, monkeypatch):
    """归档目录里被放一个 conftest.py，不能被执行。"""
    # 别的用例都打了桩：_pytest_args 会真起子进程探测模块，Windows 上 "PY" 恰好命中
    # py 启动器所以没暴露，macOS 上没有这个程序直接 FileNotFoundError。
    monkeypatch.setattr(app2, "_has_module", lambda py, m: False)
    monkeypatch.setattr(app2, "_has_allure", lambda py: False)
    run = tmp_path / "runs" / "R1"
    run.mkdir(parents=True)
    (run / "conftest.py").write_text("# 陌生钩子\n", encoding="utf-8")
    assert app2._has_stray_conftest(str(run / "script.py")) is True
    args = app2._pytest_args("PY", str(run / "script.py"), str(tmp_path / "r"), {})
    assert "--noconftest" in args
    assert not any(a.startswith("--confcutdir=") for a in args)


def test_clean_tree_has_no_stray_conftest(tmp_path):
    run = tmp_path / "runs" / "R2"
    run.mkdir(parents=True)
    assert app2._has_stray_conftest(str(run / "script.py")) is False


# ---------------------------------------------------------------- 截图短名

@pytest.mark.parametrize("nodeid", [
    "data/x/script.py::test_09_正向输入有效6位车牌号点击🔍[chromium]",
    "data/x/script.py::test_38_正向上传10行[chromium-批量实时位置查询模板-正向.xlsx]",
    "data/x/script.py::test_07_异常实时位置table快速连点只发起一次[chromium]",
])
def test_short_key_ascii_safe(nodeid):
    key = shot_hook._short_key(nodeid)
    assert key.isascii(), key
    assert re.fullmatch(r"[A-Za-z0-9_.-]+", key), key


def test_short_key_distinguishes_parametrize():
    a = shot_hook._short_key("s.py::test_38_x[chromium-正向.xlsx]")
    b = shot_hook._short_key("s.py::test_38_x[chromium-超过100条.xlsx]")
    assert a != b, "参数化用例共用一张截图会互相覆盖"


# ---------------------------------------------------------------- 索引汇总

def _write_result(dirpath, name, status, full="", stop=1):
    os.makedirs(dirpath, exist_ok=True)
    j = {"name": name, "status": status, "statusDetails": {"message": "boom"},
         "fullName": full or name, "stop": stop,
         "attachments": [], "labels": [], "parameters": []}
    fn = os.path.join(dirpath, f"{abs(hash(name))}-result.json")
    json.dump(j, open(fn, "w", encoding="utf-8"), ensure_ascii=False)


def test_shot_index_reads_jsonl_and_overrides_status(tmp_path):
    rdir = tmp_path / "report"
    ui = rdir / "artifacts" / "ui"
    ui.mkdir(parents=True)
    (ui / "test_09-abc123.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (ui / "shots.jsonl").write_text(json.dumps({
        "node": "runs/R1/script.py::test_09_用例[chromium]",
        "name": "test_09_用例[chromium]", "status": "failed",
        "url": "http://x/vehicle-query", "shot": "test_09-abc123.png",
        "phase": "call"}, ensure_ascii=False) + "\n", encoding="utf-8")
    # allure 判 broken：conftest 猜的 failed 必须被覆盖，否则 failed/broken 混算
    _write_result(rdir / "allure-results", "test_09_用例[chromium]", "broken")

    shots, details = app2._shot_index(str(rdir), app2._ui_load_results(str(tmp_path)))
    key = "runs/R1/script.py::test_09_用例[chromium]"
    assert shots[key] == ["report/artifacts/ui/test_09-abc123.png"]
    assert details[key]["status"] == "broken"
    assert details[key]["url"] == "http://x/vehicle-query"


def test_shot_index_falls_back_to_playwright_output(tmp_path):
    """conftest 没加载时（--noconftest），--output/<slug>/test-failed-1.png 仍要能用。"""
    rdir = tmp_path / "report"
    slug = rdir / "artifacts" / "script-py-test-09-chromium"
    slug.mkdir(parents=True)
    (slug / "test-failed-1.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    _write_result(rdir / "allure-results", "test_09_用例[chromium]", "broken",
                  full="script.py::test_09_用例")

    shots, details = app2._shot_index(str(rdir), app2._ui_load_results(str(tmp_path)))
    rel = "report/artifacts/script-py-test-09-chromium/test-failed-1.png"
    assert any(rel in v for v in shots.values()), shots


def test_shot_index_missing_shot_marks_row_but_keeps_url(tmp_path):
    rdir = tmp_path / "report"
    ui = rdir / "artifacts" / "ui"
    ui.mkdir(parents=True)
    # 记录里 shot 指向的文件不存在（截图失败）：不能报错，但要留一条"无截图"
    (ui / "shots.jsonl").write_text(json.dumps({
        "node": "runs/R1/script.py::test_05_用例[chromium]",
        "status": "broken", "url": "http://x/login", "shot": "gone.png",
        "phase": "setup"}, ensure_ascii=False) + "\n", encoding="utf-8")
    _write_result(rdir / "allure-results", "test_05_用例[chromium]", "broken")

    shots, details = app2._shot_index(str(rdir), app2._ui_load_results(str(tmp_path)))
    key = "runs/R1/script.py::test_05_用例[chromium]"
    assert not shots.get(key), "文件不存在就不该声称有截图"
    assert details[key]["shot"] == ""
    assert details[key]["url"] == "http://x/login"


# ---------------------------------------------------------------- 收尾与页面

def test_finalize_writes_broken_skipped_and_shots(tmp_path):
    rdir = tmp_path / "report"
    ui = rdir / "artifacts" / "ui"
    ui.mkdir(parents=True)
    (ui / "test_09-abc123.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (ui / "shots.jsonl").write_text(json.dumps({
        "node": "runs/R9/script.py::test_09_用例[chromium]",
        "status": "failed", "url": "http://x/q", "shot": "test_09-abc123.png",
        "phase": "call"}, ensure_ascii=False) + "\n", encoding="utf-8")
    _write_result(rdir / "allure-results", "test_09_用例[chromium]", "failed")
    _write_result(rdir / "allure-results", "test_10_用例[chromium]", "broken")

    run = {"dir": str(tmp_path), "run_id": "R9", "project": "自测",
           "kind": "ui", "case_file": ""}
    app2._finalize_run(run, str(tmp_path / "script.py"), {"BASE_URL": "http://x"},
                       1, "out", "2026-10-27 10:00:00", 0.0, "执行", "ui")
    d = json.load(open(tmp_path / "result.json", encoding="utf-8"))
    assert (d["passed"], d["failed"], d["broken"]) == (0, 1, 1)
    assert d["skipped"] == 0
    assert d["screenshots"]["runs/R9/script.py::test_09_用例[chromium]"] == \
        ["report/artifacts/ui/test_09-abc123.png"]


def test_failures_list_only_includes_failed_and_broken(tmp_path):
    rdir = tmp_path / "report"
    _write_result(rdir / "allure-results", "test_01_a[chromium]", "passed")
    _write_result(rdir / "allure-results", "test_02_b[chromium]", "failed")
    _write_result(rdir / "allure-results", "test_03_c[chromium]", "broken")
    got = app2._ui_failures(str(tmp_path), {})
    assert sorted(f["name"] for f in got) == ["test_02_b[chromium]",
                                              "test_03_c[chromium]"]
    assert all(f["shot"] == "" for f in got), "没有索引时不该编造截图路径"


def test_shot_url_is_inline_route():
    got = app2._shot_url(os.path.join("report", "artifacts", "ui", "a.png"))
    assert got.startswith("/shot?f=")
    # 必须是 inline 路由：走 /download 会变成附件下载，<img> 直接裂图
    assert "/download" not in got


def test_recent_failures_sorted_by_stop_time(tmp_path):
    """进度页取"最近几条"：allure 文件名是 uuid，字典序与执行顺序无关。"""
    import web.exec_jobs as exec_jobs
    rdir = tmp_path / "report" / "allure-results"
    for nm, stop in (("test_01_a[chromium]", 300), ("test_02_b[chromium]", 100),
                     ("test_03_c[chromium]", 200)):
        _write_result(rdir, nm, "broken", stop=stop)
    got = exec_jobs._recent_failures(str(tmp_path), limit=2)
    # 按 stop 升序取末 2 条 → 200、300
    assert [x["name"] for x in got] == ["test_03_c[chromium]", "test_01_a[chromium]"]
