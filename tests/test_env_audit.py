"""环境符合度核对（env_audit）的离线测试。

核对是报告不是改写：只验报告内容与去重；「换业务词结构逐字一致」锁通用性
——同一结构换两个业务域，报告除名字外必须完全相同。
"""

import json
from pathlib import Path

import pytest

from core.generator import env_audit as ea
from core.ui import selector_map as sm


def _make_recon(tmp_path: Path, project: str, field: str, tab: str,
                vals: tuple[str, ...]):
    root = tmp_path / "sel"
    d = root / project
    d.mkdir(parents=True, exist_ok=True)
    (d / "v.json").write_text(json.dumps(
        {"_meta": {"page": "/p1", "project": project},
         field: {"role": "select-container", "name": field,
                 "options": list(vals)},
         tab: {"role": "tab", "name": tab}},
        ensure_ascii=False), encoding="utf-8")
    monkeypatch_done.append(root)
    return root


monkeypatch_done: list = []


@pytest.fixture()
def sel_root(tmp_path, monkeypatch):
    monkeypatch.setattr(sm, "MAP_ROOT", str(tmp_path / "sel"))
    yield tmp_path


def _case(title: str, steps: str, expect: str) -> dict:
    return {"用例标题": title, "测试步骤": steps, "预期结果": expect}


def test_no_recon_reports_honestly(sel_root):
    """零侦察：如实说没有事实，不报任何越界（没资格判别人错）。"""
    res = ea.audit([_case("t", "1、做一点事", "1、正常")], "无侦察项目")
    assert res["recon"] is False and res["enum_fields"] == 0
    assert res["off_enum"] == [] and "侦察" in ea.summary(res)


def test_off_enum_detected_in_value_window(sel_root):
    _make_recon(sel_root, "甲项目", "颜色甲", "顶栏甲", ("甲一", "甲二"))
    cases = [
        _case("【正向】选甲一", "1、选择「颜色甲」为「甲一」", "1、设置成功"),
        _case("【异常】越界值", "1、选择「颜色甲」为「甲九」", "1、提示拦截"),
    ]
    res = ea.audit(cases, "甲项目")
    assert res["recon"] is True and res["referenced_cases"] == 2
    assert [(r["field"], r["value"]) for r in res["off_enum"]] == \
        [("颜色甲", "甲九")]
    assert "待人工核对 1 处" in ea.summary(res)
    lines = ea.warning_lines(res)
    # 第 1 行是取值核对；「设置成功」只说成功会被可判定性块追加（2026-11-01 起）
    assert "甲九" in lines[0] and "颜色甲" in lines[0]
    assert any("只说成功" in x for x in lines)


def test_bare_value_detected_and_empty_skipped(sel_root):
    """真机句式取证（2026-11-01 归档用例）：裸值「为蓝色」「选择字段蓝色」要认；
    「为空」是清空场景不是越界取值。"""
    _make_recon(sel_root, "甲项目", "颜色甲", "顶栏甲", ("甲一", "甲二"))
    res = ea.audit([
        _case("a", "1、选择「颜色甲」为甲九", "1、拦截"),
        _case("b", "1、选择颜色甲甲八后确认", "1、拦截"),
        _case("c", "1、设置「颜色甲」为空", "1、清空成功"),
    ], "甲项目")
    assert [(r["field"], r["value"]) for r in res["off_enum"]] == \
        [("颜色甲", "甲九"), ("颜色甲", "甲八")]


def test_pending_resolvable_counted(sel_root):
    _make_recon(sel_root, "甲项目", "颜色甲", "顶栏甲", ("甲一",))
    res = ea.audit([
        _case("a", "1、设置「颜色甲」", "1、提示【待确认】。"),
        _case("b", "1、设置「颜色甲」", "1、显示甲一"),
        _case("c", "1、别的事", "1、提示【待确认】。"),
    ], "甲项目")
    assert res["pending_resolvable"] == 1


def test_quoted_literal_outside_window_not_flagged(sel_root):
    """字段名后没有紧跟取值（引号词在别处）→ 不报（宁少报不误报）。"""
    _make_recon(sel_root, "甲项目", "颜色甲", "顶栏甲", ("甲一",))
    case = _case("t", "1、设置「颜色甲」后等待"
                     f"{'一' * 45}个节奏再观察「界面文案」", "1、正常")
    assert ea.audit([case], "甲项目")["off_enum"] == []


def test_value_window_does_not_cross_lines(sel_root):
    """取值只认与字段名**同一行**的词。

    真机取证（2026-11-05 交付稿）：预期写「仅展示甲字段输入框与颜色甲下拉框，
    不展示…」，下一行「甲字段输入框显示「某值」」——跨行取会把下一行的值算成
    颜色甲的取值，5 处「待人工核对」全是这么来的，评审一看就知平台没读懂用例。
    """
    _make_recon(sel_root, "甲项目", "颜色甲", "顶栏甲", ("甲一", "甲二"))
    case = _case("【正向】只看展示项",
                 "1、查看查询条件区展示的字段\n2、在「甲字段」输入框中输入「某值」",
                 "1、仅展示甲字段输入框与颜色甲下拉框\n2、甲字段输入框显示「某值」")
    assert ea.audit([case], "甲项目")["off_enum"] == []


def test_sentence_particle_bare_value_skipped(sel_root):
    """无动词引导的裸值带助词 → 半句话不是取值（「…与「颜色甲」的**记录**」）。"""
    _make_recon(sel_root, "甲项目", "颜色甲", "顶栏甲", ("甲一", "甲二"))
    case = _case("t", "1、查询", "1、结果中只出现同时满足「甲字段」与「颜色甲」的记录。")
    assert ea.audit([case], "甲项目")["off_enum"] == []


def test_visibility_word_is_not_an_enum_value(sel_root):
    """「…「颜色甲」可见」是呈现态，不是下拉取值。"""
    _make_recon(sel_root, "甲项目", "颜色甲", "顶栏甲", ("甲一", "甲二"))
    case = _case("t", "1、查看", "1、「颜色甲」可见。")
    assert ea.audit([case], "甲项目")["off_enum"] == []


def test_off_enum_dedup_same_field_value(sel_root):
    _make_recon(sel_root, "甲项目", "颜色甲", "顶栏甲", ("甲一",))
    cases = [_case(f"t{i}", f"1、选择「颜色甲」为「甲九」", "1、拦截")
             for i in range(3)]
    assert len(ea.audit(cases, "甲项目")["off_enum"]) == 1


def test_same_structure_two_domains_identical(sel_root):
    """换业务词断言逐字一致：结构相同、只有名字不同的两个项目，报告同构。"""
    _make_recon(sel_root, "甲项目", "颜色甲", "顶栏甲", ("甲一", "甲二"))
    _make_recon(sel_root, "乙项目", "颜色乙", "顶栏乙", ("乙一", "乙二"))
    a = ea.audit([_case("t", "1、选择「颜色甲」为「甲九」", "1、拦截")], "甲项目")
    b = ea.audit([_case("t", "1、选择「颜色乙」为「乙九」", "1、拦截")], "乙项目")
    assert a["recon"] == b["recon"] and a["enum_fields"] == b["enum_fields"]
    assert a["referenced_cases"] == b["referenced_cases"]
    assert [(("颜色甲", "甲九"))] == [(r["field"], r["value"]) for r in a["off_enum"]]
    assert [(("颜色乙", "乙九"))] == [(r["field"], r["value"]) for r in b["off_enum"]]
    sa, sb = ea.summary(a), ea.summary(b)
    for x, y in (("颜色甲", "颜色乙"), ("甲九", "乙九")):
        assert sa.replace(x, y) == sb


def test_module_has_no_business_words():
    """通用性红线：模块代码里不许出现任何业务词（机械拦）。"""
    src = Path(ea.__file__).read_text(encoding="utf-8")
    for banned in ("车牌", "颜色甲", "历史轨迹", "查询时段", "蓝色", "车辆"):
        assert banned not in src, f"业务词「{banned}」混进了 env_audit"


# ---------------------------------------------------------------- 快照时效
def _page(tmp_path: Path, project: str, name: str, stamp: str, ttl: int = 7):
    """造一页侦察数据（每页一个文件，_meta 带采集时间——真实结构就是这样）。"""
    d = tmp_path / "sel" / project
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.json").write_text(json.dumps({
        "_meta": {"page": f"/{name}", "project": project,
                  "recon_at": stamp, "ttl_days": ttl},
        f"字段{name}": {"role": "select-container", "name": f"字段{name}",
                       "options": ["甲一", "甲二"]},
    }, ensure_ascii=False), encoding="utf-8")


def _stamp(days_ago: float) -> str:
    import time as _t
    return _t.strftime("%Y-%m-%d %H:%M:%S", _t.localtime(_t.time() - days_ago * 86400))


def test_snapshot_line_fresh_shows_time_and_pages(sel_root):
    """新鲜快照：交代采集时间与页数，不说「仅供参考」。"""
    _page(sel_root, "甲项目", "甲页", _stamp(1))
    res = ea.audit([], "甲项目")
    line = ea.snapshot_line(res)
    assert "1 页" in line and "7 天内" in line
    assert "仅供参考" not in line


def test_snapshot_line_expired_warns_only_reference(sel_root):
    """过期快照必须自我怀疑：说清超期天数并建议重跑，不许让旧结论冒充现状。"""
    _page(sel_root, "甲项目", "甲页", _stamp(10))
    line = ea.snapshot_line(ea.audit([], "甲项目"))
    assert "超过 7 天有效期" in line
    assert "仅供参考" in line and "重跑环境侦察" in line


def test_snapshot_line_spans_oldest_to_newest(sel_root):
    """多页取区间：最旧的一份决定可信度，过期计数只数超期的页。"""
    _page(sel_root, "甲项目", "甲页", _stamp(12))
    _page(sel_root, "甲项目", "乙页", _stamp(0))
    line = ea.snapshot_line(ea.audit([], "甲项目"))
    assert " ~ " in line and "2 页" in line and "其中 1 页" in line


def test_snapshot_line_empty_without_recon_time(sel_root):
    """老数据没有 recon_at：宁可不写这一行，也不编一个时间出来。"""
    _make_recon(sel_root, "甲项目", "颜色甲", "页签甲", ("甲一",))
    assert ea.snapshot_line(ea.audit([], "甲项目")) == ""
