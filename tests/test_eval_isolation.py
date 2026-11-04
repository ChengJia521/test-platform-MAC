"""评估区隔离：临时项目不进 data/projects/、命令结束自清、真实项目不被误删。

三条主线（对应任务验收）：
1. 临时项目建在隔离区 —— `eval_area.temp_projects()` 里 store 的写盘全部落
   `data/eval/_tmp_projects/<用途>/…`，真实项目区一个新目录都不多。
2. 命令结束自动清理 —— 退出 with 就删；`keep=True` 保留现场；崩了留下的残留
   由 `cleanup_tmp_projects()` 下次清掉。
3. 真实项目不受影响 —— 清理只认 `_tmp_projects` 前缀，真实项目目录（商用大数据
   这类）与正在使用的临时根都跳过。

验收数据一律 tmp_path，不碰真实 data/ 目录。
"""

import os

import pytest

from core import eval_area, store


@pytest.fixture
def area(tmp_path, monkeypatch):
    """把评估区与真实项目区都指到 tmp，任何写盘都不会碰到真实 data/。"""
    tmp_root = tmp_path / "eval_tmp"
    projects = tmp_path / "projects"
    projects.mkdir()
    monkeypatch.setattr(eval_area, "TMP_PROJECTS_DIR", str(tmp_root))
    monkeypatch.setattr(store, "PROJECTS_DIR", str(projects))
    monkeypatch.setattr(store, "REPORTS_DIR", str(tmp_path / "reports"))
    return {"tmp": tmp_root, "projects": projects, "root": tmp_path}


def _write_case(dest_dir, name="【正向】台账-列表加载"):
    os.makedirs(dest_dir, exist_ok=True)
    src = os.path.join(dest_dir, "_src.xlsx")
    with open(src, "wb") as f:
        f.write(b"x")
    return src


# ---------------------------------------------------------------- 1 隔离区
def test_temp_project_lands_in_eval_area(area):
    """临时项目建在隔离区：store 的 project/sub_dir/save_case_file 全落评估区。"""
    with eval_area.temp_projects("demo_agent") as root:
        assert eval_area.in_tmp_projects(root)
        d = store.sub_dir("演示项目", "cases/ui")
        assert eval_area.in_tmp_projects(d), "sub_dir 没落在评估区"
        assert str(area["tmp"]) in d
        rec = store.save_case_file("演示项目", _write_case(d), "ui")
        assert eval_area.in_tmp_projects(rec["file"]), rec["file"]
        # 报告目录也跟着进评估区，不往 data/reports 堆
        assert eval_area.in_tmp_projects(store.report_dir("演示项目"))
        assert root in rec["file"] or rec["file"].startswith(root)
    # 真实项目区始终没有「演示项目」
    assert not (area["projects"] / "演示项目").exists()


def test_scope_restores_paths_after_exit(area):
    """退出后 PROJECTS_DIR / REPORTS_DIR 原样还回去，后续真实写入不受影响。"""
    before = (store.PROJECTS_DIR, store.REPORTS_DIR)
    with eval_area.temp_projects("probe"):
        assert store.PROJECTS_DIR != before[0]
    assert (store.PROJECTS_DIR, store.REPORTS_DIR) == before


# ---------------------------------------------------------------- 2 自动清理
def test_scope_deletes_after_command(area):
    """命令结束自动清理：退出 with 目录就不在了，_tmp_projects 保持空。"""
    with eval_area.temp_projects("verify_generate") as root:
        store.sub_dir("验证项目", "cases/ui")
        assert os.path.isdir(root)
    assert not os.path.exists(root)
    assert eval_area.list_tmp_projects() == []


def test_keep_flag_preserves_scene(area, capsys):
    """keep=True 保留现场供排查（打印路径），便于复现失败。"""
    with eval_area.temp_projects("probe", keep=True) as root:
        store.sub_dir("验证项目", "cases/ui")
    assert os.path.isdir(root)
    assert "保留" in capsys.readouterr().out
    eval_area.cleanup_tmp_projects()


def test_cleanup_removes_leftover_from_crash(area):
    """崩了没删干净的残留，下次命令开始前清掉。"""
    leftover = area["tmp"] / "demo_agent" / "20261031-010101-1" / "演示项目"
    leftover.mkdir(parents=True)
    removed = eval_area.cleanup_tmp_projects()
    assert removed and not leftover.exists()
    assert eval_area.list_tmp_projects() == []


def test_cleanup_skips_active_scope(area):
    """正在用的临时根不会被自己清掉（同一个命令里先清残留再干活）。"""
    with eval_area.temp_projects("running") as root:
        store.sub_dir("进行中项目", "cases/ui")
        assert eval_area.cleanup_tmp_projects() == []
        assert os.path.isdir(root)


# ---------------------------------------------------------------- 3 保护真实项目
def test_cleanup_never_touches_real_projects(area):
    """真实项目一个字节都不动：清理只认 _tmp_projects 前缀。"""
    real = area["projects"] / "商用大数据" / "cases" / "ui"
    real.mkdir(parents=True)
    (real / "【商用大数据】-UI测试用例-修改后.xlsx").write_bytes(b"keep")
    (area["tmp"] / "selftest_web_agent" / "x").mkdir(parents=True)

    removed = eval_area.cleanup_tmp_projects()

    assert removed, "残留没清"
    assert (real / "【商用大数据】-UI测试用例-修改后.xlsx").read_bytes() == b"keep"
    assert (area["projects"] / "商用大数据").is_dir()


def test_in_tmp_projects_rejects_real_path(area):
    """判定函数别把真实项目误判成评估区（删除保护的唯一依据）。"""
    assert eval_area.in_tmp_projects(str(area["tmp"] / "a" / "b")) is True
    assert eval_area.in_tmp_projects(str(area["projects"] / "商用大数据")) is False
    assert eval_area.in_tmp_projects(str(area["root"])) is False


# ---------------------------------------------------------------- 入口接线
def test_init_project_under_scope_goes_to_eval(area, tmp_path):
    """`init` 走 store：包在临时作用域里就落评估区，且幂等不覆盖。"""
    from scripts import platform_init as pi

    kb = str(tmp_path / "kb")
    with eval_area.temp_projects("demo_init"):
        base = store.project_dir("演示项目")
        assert pi.init_project("演示项目", kb_dir=kb) == 0
        assert eval_area.in_tmp_projects(base)
        assert os.path.isfile(os.path.join(base, "config", "plates.json"))
        assert os.path.isdir(os.path.join(kb, "selectors", "演示项目"))
        assert pi.init_project("演示项目", kb_dir=kb) == 0        # 幂等
    assert not os.path.exists(base)
    assert not (area["projects"] / "演示项目").exists()


def test_cli_eval_clean_keeps_real_projects(area, capsys):
    """`platform_cli eval-clean` 只清评估区，真实项目目录照旧。"""
    from scripts import platform_cli

    real = area["projects"] / "商用大数据"
    real.mkdir(parents=True)
    (area["tmp"] / "verify_generate" / "run1").mkdir(parents=True)

    assert platform_cli.main(["eval-clean"]) == 0

    assert real.is_dir(), "真实项目被误删"
    assert not (area["tmp"] / "verify_generate").exists()
    assert "清掉" in capsys.readouterr().out


@pytest.mark.parametrize("script", ["demo_agent.py", "verify_generate.py",
                                    "verify_ui_closed_loop.py"])
def test_temp_creating_scripts_no_longer_write_real_projects(script):
    """演示/验证/验收三个入口的源码里不再出现「data/projects」硬写路径。"""
    path = os.path.join(store.ROOT, "scripts", script)
    with open(path, encoding="utf-8") as f:
        src = f.read()
    assert '"data", "projects"' not in src, f"{script} 仍在往真实项目区写"
    assert "eval_area" in src, f"{script} 没接评估区"
