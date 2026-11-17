"""所选项目的测试环境按该项目 env_profile.json 显示，不再串全局冷链地址。"""

from web import app2, forensics_views as fv


def test_load_ui_env_reads_selected_project(monkeypatch):
    monkeypatch.setattr(app2, "UI_ENV_FILE", "/nonexistent/global.json")
    cold = app2._load_ui_env("冷链物流综合平台")
    assert "zsl-dev.e6gpshk.com" in cold["url"]
    assert cold["user"] == "admin"

    biz = app2._load_ui_env("商用大数据")
    assert "172.16.41.212:8086" in biz["url"]
    assert biz["user"] == "user_001"

    # 没传项目才用全局兜底（老语义保留）
    monkeypatch.setattr(app2, "UI_ENV_FILE", "data/ui_env.json")
    glob = app2._load_ui_env()
    assert glob["url"]


def test_forensics_shows_project_env_not_global(monkeypatch):
    monkeypatch.setattr(fv.qs, "open_items", lambda p: [])
    monkeypatch.setattr(fv.selectors, "summary", lambda p: None)
    html = fv.view_forensics({"project": ["商用大数据"]})
    assert "172.16.41.212:8086" in html
    assert "zsl-dev.e6gpshk.com" not in html
