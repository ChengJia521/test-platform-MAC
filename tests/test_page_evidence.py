"""页面证据三态语义（2026-11-01 收紧）：无项目放行 / 有项目零快照拦 / 有快照逐字比对。

为什么锁这个：零侦察项目的 926 条文本断言假失败风险，根因是旧的
「无快照 → 放行」——平台在没有任何页面证据时不该自信。收紧后结构性断言
（role/URL/value）照常产出，文档话术类文本断言降级 TODO，与
「断言必须有页面证据」红线一致。这就是「一个项目跑通 = 平台 OK」成立的原因：
换任何零配置项目，无证据行为都是安全的。
"""

import pytest

from core.ui import page_evidence as ev


@pytest.fixture()
def snap_env(tmp_path, monkeypatch):
    root = tmp_path / "selroot"
    (root / "甲项目").mkdir(parents=True)
    (root / "甲项目" / "v.html").write_text(
        "<html><body>蓝色 黄色</body></html>", encoding="utf-8")
    monkeypatch.setattr(ev, "ROOT", str(root))
    ev._text_of.cache_clear()
    yield
    ev._text_of.cache_clear()


def test_no_project_context_passes():
    """离线/单测/独立调用（无项目上下文）→ 无法取证也不归这里管，放行。"""
    assert ev.has("任意话术", "") is True


def test_project_without_snapshot_is_conservative(snap_env):
    """有项目但零快照 = 无页面证据 → False（926 条假失败风险的根治点）。"""
    assert ev.has("查询成功", "乙项目") is False
    assert ev.has("蓝色", "乙项目") is False


def test_literal_must_appear_verbatim_in_snapshot(snap_env):
    assert ev.has("蓝色", "甲项目") is True
    assert ev.has("绿色", "甲项目") is False


def test_status_phrases_downgrade_without_snapshot(snap_env, monkeypatch):
    """状态话术闸在零快照项目上也生效（旧行为：不拦）。"""
    monkeypatch.setattr(ev, "_project", lambda: "乙项目")
    assert ev.suspicious("条件录入成功", "") != ""
    # 有快照且命中 → 不拦
    monkeypatch.setattr(ev, "_project", lambda: "甲项目")
    assert ev.suspicious("蓝色", "") == ""
