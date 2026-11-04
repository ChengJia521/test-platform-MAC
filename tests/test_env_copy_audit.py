"""env_copy_audit：预期结果文案核对（可判定性 + 页面话术三态）。"""

from __future__ import annotations

import pytest

from core.generator import env_copy_audit as ca


def _case(expect: str, title: str = "《甲》") -> dict:
    return {"用例标题": title, "测试步骤": "1、操作",
            "预期结果": expect}


# ---------------------------------------------------------- 可判定性（零侦察也能跑）

def test_vague_short_sentence_reported():
    """「页面显示正常」类短句模糊表述：PASS/FAIL 判不了 → 报出。"""
    res = ca.audit([_case("1、页面显示正常")], "某项目")
    assert [r["sent"] for r in res["vague"]] == ["页面显示正常"]
    assert "可判定性待改 1 处" in ca.summary(res)


def test_vague_skipped_when_concrete_evidence():
    """有引号话术/数字证据的长句不报（宁少报）。"""
    res = ca.audit([
        _case("1、显示「保存成功」提示，流程正常"),   # 有引号证据
        _case("1、返回 200，响应正常"),               # 有数字证据
    ], "某项目")
    assert res["vague"] == []


def test_success_only_and_promo_reported():
    """「操作成功」只说成功不说怎么算；「系统支持…」是宣传句不是验证点。"""
    res = ca.audit([
        _case("1、操作成功"),
        _case("1、系统支持批量导出"),
    ], "某项目")
    assert [r["sent"] for r in res["success_only"]] == ["操作成功"]
    assert [r["sent"] for r in res["promo"]] == ["系统支持批量导出"]


def test_concrete_expectation_clean():
    """具体可判定的预期：三类检查都不报。"""
    res = ca.audit([_case("1、显示「保存成功」提示\n2、返回 200")], "某项目")
    assert not (res["vague"] or res["promo"] or res["success_only"])
    assert "可判定性待改" not in ca.summary(res)


# ---------------------------------------------------------- 页面话术三态

@pytest.fixture()
def snap(monkeypatch, tmp_path):
    """写一个项目快照目录并把 page_evidence 指过去。"""
    proj_dir = tmp_path / "甲项目"
    proj_dir.mkdir()
    (proj_dir / "page.html").write_text(
        "<html>保存成功 已提交 查询完成</html>", encoding="utf-8")
    from core.ui import page_evidence as pe
    monkeypatch.setattr(pe, "ROOT", str(tmp_path))
    pe._text_of.cache_clear()
    yield pe
    pe._text_of.cache_clear()


def test_copy_off_miss_reported(snap):
    res = ca.audit([_case("1、提示「提交成功」", "t1")], "甲项目")
    assert [r["phrase"] for r in res["copy_off"]] == ["提交成功"]
    assert res["checked"] == 1


def test_copy_hit_not_reported(snap):
    res = ca.audit([_case("1、提示「保存成功」", "t1")], "甲项目")
    assert res["copy_off"] == [] and res["checked"] == 1


def test_copy_none_marked_unchecked_not_miss(snap, monkeypatch, tmp_path):
    """零快照项目：话术标「未核对」，不当成 miss（没有事实不判错）。"""
    res = ca.audit([_case("1、提示「保存成功」", "t1")], "乙项目")
    assert res["copy_off"] == [] and res["checked"] == 0


def test_copy_skips_data_and_known(snap):
    """数据串/字段名/枚举值不是话术，不核对（known 由 env_audit 传入）。"""
    res = ca.audit([
        _case("1、显示「2026-01-01」"),
        _case("1、选择「甲字段」"),
    ], "甲项目", known={"甲字段"})
    assert res["checked"] == 0 and res["copy_off"] == []


def test_lines_wording_is_manual_check(snap):
    """明细行措辞是「请人工核对/请补依据」，不是「错误/越界」。"""
    res = ca.audit([_case("1、操作成功"), _case("1、提示「提交成功」", "t2")],
                   "甲项目")
    ls = ca.lines(res)
    assert any("请补可判定依据" in x for x in ls)
    assert any("请人工核对" in x for x in ls)
    assert not any("越界" in x or "错误" in x for x in ls)


# ---------------------------------------------------------- 通用性机械拦

def test_word_swap_identical_structure(snap, tmp_path):
    """换业务词结论逐字一致：核对规则只认语言模式，不认词。"""
    proj_dir = tmp_path / "乙项目"
    proj_dir.mkdir()
    (proj_dir / "p.html").write_text("<html>乙存成功</html>", encoding="utf-8")
    snap._text_of.cache_clear()
    r1 = ca.audit([_case("1、页面显示正常", "t")], "甲项目")
    r2 = ca.audit([_case("1、界面显示正常", "t")], "乙项目")
    r1["summary"] = r2["summary"] = ""
    assert list(r1.keys()) == list(r2.keys())
    assert [r["sent"] for r in r1["vague"]][0].endswith("显示正常")
    assert [r["sent"] for r in r2["vague"]][0].endswith("显示正常")


# ---------------------------------------------------------- env_audit 集成

def test_env_audit_zero_recon_still_runs_copy(tmp_path, monkeypatch):
    """零侦察项目：取值核对跳过，但可判定性块照常报。"""
    from core.ui import selector_map as sm
    from core.generator import env_audit as ea
    monkeypatch.setattr(sm, "MAP_ROOT", str(tmp_path / "sel"))
    res = ea.audit([_case("1、操作成功")], "无侦察项目")
    assert res["recon"] is False
    assert res["copy"] is not None
    assert [r["sent"] for r in res["copy"]["success_only"]] == ["操作成功"]
    assert "预期可判定性待改 1 处" in ea.summary(res)
