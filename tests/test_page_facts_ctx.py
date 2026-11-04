"""页面事实注入（page_facts_ctx）的离线测试。

锁三件事：零侦察空串（提示词逐字不变）、有侦察时三段式形状、预算截断。
形状被生成提示词与单测共同依赖，改措辞必须同步这里。
"""

import json
from pathlib import Path

import pytest

from core.generator import page_facts_ctx as pf
from core.ui import selector_map as sm


def _make_recon(tmp_path: Path, project: str, table: dict, page: str = "/p1"):
    root = tmp_path / "sel"
    d = root / project
    d.mkdir(parents=True, exist_ok=True)
    (d / "v.json").write_text(json.dumps(
        {"_meta": {"page": page, "project": project}, **table},
        ensure_ascii=False), encoding="utf-8")
    return root


@pytest.fixture()
def no_recon(tmp_path, monkeypatch):
    monkeypatch.setattr(sm, "MAP_ROOT", str(tmp_path / "sel"))
    (tmp_path / "sel").mkdir()
    yield


@pytest.fixture()
def recon(tmp_path, monkeypatch):
    root = _make_recon(tmp_path, "甲项目", {
        "颜色甲": {"role": "select-container", "name": "颜色甲",
                   "options": ["甲一", "甲二", "甲三"]},
        "开关": {"role": "select-container", "name": "开关",
                 "options": ["开", "关"]},
        "顶栏甲": {"role": "tab", "name": "顶栏甲"},
        "车牌颜色": {"role": "select-container", "name": "车牌颜色"},
    })
    monkeypatch.setattr(sm, "MAP_ROOT", str(root))
    yield


def test_no_recon_returns_empty(no_recon):
    """零侦察 = 空串：调用方提示词逐字不变（安全降级的回归点）。"""
    assert pf.has_recon("甲项目") is False
    assert pf.facts("甲项目") == ""
    assert pf.facts("") == ""
    assert pf.load_enum_fields("甲项目") == {}


def test_facts_lists_enum_tabs_pages(recon):
    assert pf.has_recon("甲项目") is True
    txt = pf.facts("甲项目")
    assert txt.startswith("## 环境侦察事实")
    assert "- 枚举字段「颜色甲」可选值：甲一、甲二、甲三" in txt
    assert "- 页签：顶栏甲" in txt
    assert "- 已侦察页面：/p1" in txt
    assert "不要标【待确认】" in txt and "以环境为准" in txt
    # 没采过 options 的容器不冒充枚举
    assert "车牌颜色" not in txt


def test_enum_fields_dedup_across_contexts(tmp_path, monkeypatch):
    root = _make_recon(tmp_path, "甲项目", {
        "颜色甲": {"role": "select-container", "name": "颜色甲",
                   "options": ["甲一"]},
        "颜色甲@乙页签": {"role": "select-container", "name": "颜色甲",
                          "options": ["甲一", "甲四"]},
    })
    monkeypatch.setattr(sm, "MAP_ROOT", str(root))
    assert pf.load_enum_fields("甲项目") == {"颜色甲": ["甲一", "甲四"]}


def test_budget_truncates_tail_not_half_line(tmp_path, monkeypatch):
    table = {f"字段{i}": {"role": "select-container", "name": f"字段{i}",
                          "options": [f"值{i}a", f"值{i}b"]}
             for i in range(20)}
    root = _make_recon(tmp_path, "甲项目", table)
    monkeypatch.setattr(sm, "MAP_ROOT", str(root))
    txt = pf.facts("甲项目", budget=300)
    assert txt.endswith("以环境为准，并在备注列说明差异。")
    assert len(txt) <= 300


def test_module_has_no_business_words():
    """通用性红线：模块代码里不许出现任何业务词（机械拦）。"""
    src = Path(pf.__file__).read_text(encoding="utf-8")
    for banned in ("车牌", "颜色甲", "历史轨迹", "查询时段", "蓝色", "车辆"):
        assert banned not in src, f"业务词「{banned}」混进了 page_facts_ctx"


# ---------------------------------------------------------------- 上下文分列
def test_enum_rows_split_by_context_and_dedup_alias(tmp_path, monkeypatch):
    """同名下拉按页签分列；同一控件的两种叫法只出一条（真机 vehicle-query 形状）。"""
    root = _make_recon(tmp_path, "甲项目", {
        # 同一控件：标题式长名 + placeholder 短名，两者的 name 相同
        "颜色甲与编号": {"role": "select-container", "name": "*颜色甲与编号",
                         "options": ["甲一", "甲二"], "context": ""},
        "颜色甲": {"role": "select-container", "name": "*颜色甲与编号",
                   "options": ["甲一", "甲二"], "context": ""},
        # 另一页签的同名下拉：取值不同，必须单独一行
        "颜色甲@乙页签": {"role": "select-container", "name": "*颜色甲与编号",
                          "options": ["乙一"], "context": "乙页签"},
    })
    monkeypatch.setattr(sm, "MAP_ROOT", str(root))
    rows = pf.enum_rows("甲项目")
    assert rows == [("颜色甲", ["甲一", "甲二"]), ("颜色甲（乙页签）", ["乙一"])]
    txt = pf.facts("甲项目")
    assert "- 枚举字段「颜色甲」可选值：甲一、甲二" in txt
    assert "- 枚举字段「颜色甲（乙页签）」可选值：乙一" in txt
    # 别名不再重复占预算
    assert txt.count("颜色甲") == 2


def test_enum_rows_prefer_short_alias_name(tmp_path, monkeypatch):
    """长名是整行标题（同一行还摆着另一个输入框），拿它命名下拉会误导模型。"""
    root = _make_recon(tmp_path, "甲项目", {
        "甲乙与编号": {"role": "select-container", "name": "*甲乙与编号",
                       "options": ["甲一"], "context": ""},
        "甲乙": {"role": "select-container", "name": "*甲乙与编号",
                 "options": ["甲一"], "context": ""},
    })
    monkeypatch.setattr(sm, "MAP_ROOT", str(root))
    assert [r[0] for r in pf.enum_rows("甲项目")] == ["甲乙"]


def test_enum_fields_union_kept_for_audit(tmp_path, monkeypatch):
    """核对侧口径不变：同名不同页签仍是并集（值属于任一合法枚举就算合法）。"""
    root = _make_recon(tmp_path, "甲项目", {
        "颜色甲": {"role": "select-container", "name": "颜色甲",
                   "options": ["甲一"], "context": ""},
        "颜色甲@乙页签": {"role": "select-container", "name": "颜色甲",
                          "options": ["乙一"], "context": "乙页签"},
    })
    monkeypatch.setattr(sm, "MAP_ROOT", str(root))
    assert pf.load_enum_fields("甲项目") == {"颜色甲": ["甲一", "乙一"]}
