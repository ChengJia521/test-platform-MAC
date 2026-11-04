"""环境档案（env_profile）的离线测试。

锁四件事：未配置时注入为空串（提示词逐字不变）、有配置时形状固定、
预算截断不截半句、结构校验只认结构不认内容。
"""

import json
from pathlib import Path

import pytest

from core import project_config as pc
from core import registry_schema as rs
from core.generator import env_profile as ep

PROFILE = {
    "base_url": "http://env.example",
    "accounts": [{"role": "角色甲", "note": "可访问全部模块"},
                 {"role": "角色乙", "note": ""}],
    "data_sets": {"数据集甲": "各状态各一条"},
    "deps": [{"name": "接口甲", "available": True},
             {"name": "接口乙", "available": False}],
}


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    """项目配置根指到 tmp；清缓存避免上一个用例的读取结果残留。"""
    monkeypatch.setattr(pc, "_ROOT", str(tmp_path))
    pc.clear_cache()
    yield "甲项目"
    pc.clear_cache()


def _write(project: str, data: dict):
    d = Path(pc.config_dir(project))
    d.mkdir(parents=True, exist_ok=True)
    (d / ep.NAME).write_text(json.dumps(data, ensure_ascii=False),
                             encoding="utf-8")


def test_no_profile_injects_nothing(proj):
    """未配置 = 空串：提示词逐字不变（安全降级的回归点）。"""
    assert ep.has_profile(proj) is False
    assert ep.facts(proj) == ""
    assert ep.known_names(proj) == set()
    assert ep.summary(proj).startswith("未配置")


def test_facts_lists_four_sections(proj):
    _write(proj, PROFILE)
    txt = ep.facts(proj)
    assert txt.startswith("## 环境档案")
    assert "- 环境地址：http://env.example" in txt
    assert "- 可用角色：角色甲（可访问全部模块）、角色乙" in txt
    assert "- 可用数据：数据集甲（各状态各一条）" in txt
    assert "- 外部依赖：接口甲（可用）、接口乙（不可用）" in txt
    assert "一律不要编造" in txt


def test_budget_truncates_tail_not_half_line(proj):
    big = {"base_url": "u" * 50,
           "accounts": [{"role": f"角色{i}" * 5, "note": "说明"} for i in range(20)]}
    _write(proj, big)
    txt = ep.facts(proj, budget=120)
    assert txt == "" or txt.endswith("缺的标【待确认】。")
    assert len(txt) <= 120


def test_known_names_cover_roles_sets_deps(proj):
    _write(proj, PROFILE)
    assert ep.known_names(proj) == {"角色甲", "角色乙", "数据集甲",
                                    "接口甲", "接口乙"}


def test_summary_counts_items(proj):
    _write(proj, PROFILE)
    s = ep.summary(proj)
    assert "2 个角色" in s and "1 项数据" in s and "2 个依赖" in s


def test_empty_profile_counts_as_unconfigured(proj):
    """只有 _meta 的空模板 = 未配置：不许因为「文件存在」就说配好了。"""
    _write(proj, {"_meta": {"note": "说明"}, "accounts": [], "data_sets": {}})
    assert ep.facts(proj) == ""
    assert ep.summary(proj).startswith("未配置")


def test_schema_accepts_valid_and_rejects_broken():
    assert rs.validate_env_profile(PROFILE) == []
    assert rs.validate_env_profile({"_meta": {}}) == []
    bad = rs.validate_env_profile({
        "base_url": 1,
        "accounts": [{"note": "缺 role"}, "不是对象"],
        "data_sets": {"数据集甲": 3},
        "deps": [{"available": "yes"}, {"name": "接口甲", "available": "有"}],
    })
    assert any("base_url" in e for e in bad)
    assert any("accounts[0] 缺 role" in e for e in bad)
    assert any("accounts[1] 必须是对象" in e for e in bad)
    assert any("data_sets.数据集甲" in e for e in bad)
    assert any("deps[0] 缺 name" in e for e in bad)
    assert any("available 必须是 true/false" in e for e in bad)


def test_validate_file_routes_env_profile(tmp_path):
    p = tmp_path / "env_profile.json"
    p.write_text(json.dumps(PROFILE, ensure_ascii=False), encoding="utf-8")
    kind, errs = rs.validate_file(str(p))
    assert kind == "env_profile" and errs == []


def test_module_has_no_business_words():
    """通用性红线：模块本体不许出现业务词（模板示例只能是甲/乙）。"""
    src = Path(ep.__file__).read_text(encoding="utf-8")
    for banned in ("车牌", "车辆", "轨迹", "蓝色", "黄绿色", "查询时段"):
        assert banned not in src, f"业务词「{banned}」混进了 env_profile"
