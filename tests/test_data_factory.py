"""阶段3 单测：声明式造数 + 项目级 skip 规则 + 车牌数据约定一致性。

红线：造数测试用临时项目目录（data/projects/_ut_*），跑完必清理；
     不触碰「商用大数据」真实数据文件的内容，只做只读断言。
"""

from __future__ import annotations

import json
import os
import shutil

import pytest

from core.data_factory import builder
from core.data_factory.spec import SpecError, build_rows, validate

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UT_PROJECT = "_ut_data_factory"


# ------------------------------------------------------------ spec 校验/展开

def test_validate_rejects_bad_config():
    assert validate({"pools": {}, "files": []}) == []
    errs = validate({"pools": {"p": []}, "files": [
        {"name": "a.xlsx", "columns": {"c": {"pool": "nope", "key": "x"}}},
        {"name": "a.xlsx", "columns": {"c": {"fixed": 1}}},
        {"name": "not-xlsx", "columns": {"c": {"fixed": 1}}},
    ]})
    assert any("不存在" in e for e in errs)      # 引用空池/未知池
    assert any("重复" in e for e in errs)        # 文件名重复
    assert any(".xlsx" in e for e in errs)       # 非法后缀


def test_build_rows_pool_align_and_fixed_cycle():
    pools = {"plates": [{"plate": "云F07017D", "color": "黄绿色",
                         "status": "confirmed"},
                        {"plate": "粤BGK491", "color": "黄色",
                         "status": "confirmed"}]}
    entry = {"columns": {
        "车牌号": {"pool": "plates", "key": "plate",
                   "where": {"status": "confirmed"}},
        "颜色": {"pool": "plates", "key": "color",
                 "where": {"status": "confirmed"}},
        "阈值": {"fixed": [5, 10]}}}
    headers, rows = build_rows(entry, pools)
    assert headers == ["车牌号", "颜色", "阈值"]
    assert rows == [["云F07017D", "黄绿色", 5], ["粤BGK491", "黄色", 10]]
    # 行数显式优先 + fixed 轮转
    entry2 = {"rows": 3, "columns": {"v": {"fixed": ["a", "b"]}}}
    assert build_rows(entry2, pools)[1] == [["a"], ["b"], ["a"]]


def test_build_rows_blank_and_unknown_spec():
    _, rows = build_rows({"rows": 2, "columns": {"c": {"blank": True}}}, {})
    assert rows == [[""], [""]]
    with pytest.raises(SpecError):
        build_rows({"rows": 1, "columns": {"c": {"wat": 1}}}, {})


def test_build_rows_pool_cycles_when_rows_exceed_pool():
    """行数大于池大小时按池循环，且车牌/颜色逐行仍对齐（「超过100条」模板）。

    2026-10-29 真机：该模板原来是 云F03786D1/2/3… 这种假车牌凑 101 行，
    100 行全是「非法车牌号」→ 校验未通过 100 条、【开始查询】点不动，
    批量查询用例必挂。改成池循环后每行都是合法车牌。
    """
    pools = {"plates": [{"plate": "A1", "color": "蓝"},
                        {"plate": "B2", "color": "黄"}]}
    entry = {"rows": 5, "columns": {
        "车牌号": {"pool": "plates", "key": "plate"},
        "颜色": {"pool": "plates", "key": "color"}}}
    _headers, rows = build_rows(entry, pools)
    assert len(rows) == 5
    assert rows == [["A1", "蓝"], ["B2", "黄"], ["A1", "蓝"],
                    ["B2", "黄"], ["A1", "蓝"]]
    # cycle=False 时不复制，按池长度截断（保持旧行为可用）
    entry["columns"]["车牌号"]["cycle"] = False
    assert len(build_rows(entry, pools)[1]) == 2


# ------------------------------------------------------------ builder 铺底/清理

@pytest.fixture()
def ut_project():
    yield UT_PROJECT
    d = os.path.join(ROOT, "data", "projects", UT_PROJECT)
    if os.path.isdir(d):
        shutil.rmtree(d, ignore_errors=True)


def test_seed_clean_roundtrip(ut_project):
    cfg_dir = os.path.join(ROOT, "data", "projects", UT_PROJECT, "data")
    os.makedirs(cfg_dir, exist_ok=True)
    with open(os.path.join(cfg_dir, "data_factory.json"), "w",
              encoding="utf-8") as fh:
        json.dump({"pools": {"p": [{"v": "x"}]}, "files": [
            {"name": "gen.xlsx", "columns": {"c": {"pool": "p", "key": "v"}}},
            {"name": "empty.xlsx", "rows": 0,
             "columns": {"c": {"blank": True}}},
        ]}, fh, ensure_ascii=False)
    # 手工文件：clean 绝不碰
    manual = os.path.join(cfg_dir, "手工模板.xlsx")
    with open(manual, "w", encoding="utf-8") as fh:
        fh.write("keep")
    res = builder.seed(UT_PROJECT)
    assert res["gen.xlsx"]["rows"] == 1 and res["empty.xlsx"]["rows"] == 0
    import openpyxl
    wb = openpyxl.load_workbook(os.path.join(cfg_dir, "gen.xlsx"))
    assert [c.value for c in wb.worksheets[0][1]] == ["c"]
    assert [c.value for c in wb.worksheets[0][2]] == ["x"]
    wb.close()
    # 二次 seed：旧文件落 .bak 备份，不静默覆盖
    res2 = builder.seed(UT_PROJECT, only=["gen.xlsx"])
    assert res2["gen.xlsx"]["bak"]
    st = builder.status(UT_PROJECT)
    assert all(f["factory"] for f in st["files"])
    # clean：只删 manifest 生成物
    removed = builder.clean(UT_PROJECT)
    assert sorted(removed) == ["empty.xlsx", "gen.xlsx"]
    assert os.path.isfile(manual)
    assert not os.path.isfile(os.path.join(cfg_dir, "gen.xlsx"))


def test_seed_rejects_bad_config(ut_project):
    cfg_dir = os.path.join(ROOT, "data", "projects", UT_PROJECT, "data")
    os.makedirs(cfg_dir, exist_ok=True)
    with open(os.path.join(cfg_dir, "data_factory.json"), "w",
              encoding="utf-8") as fh:
        json.dump({"files": [{"name": "a.xlsx",
                              "columns": {"c": {"pool": "幽灵池"}}}]}, fh)
    with pytest.raises(SpecError):
        builder.seed(UT_PROJECT)


# ------------------------------------------------------------ 项目级 skip 规则

def test_skip_rules_reason(tmp_path):
    from core.ui import skip_rules
    skip_rules.clear_cache()
    # 未配置项目 → 空规则
    assert skip_rules.reason_for("任何标题", "不存在的项目_x") == ""
    # 动态建规则（用完即清）
    proj = "_ut_skip_rules"
    d = os.path.join(ROOT, "data", "projects", proj, "data")
    os.makedirs(d, exist_ok=True)
    try:
        with open(os.path.join(d, "skip_rules.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"rules": [{"match": "接口报错",
                                  "reason": "本项目不测第三方接口"}]}, fh)
        skip_rules.clear_cache()
        assert skip_rules.reason_for("【异常】第三方实时位置接口报错提示失败",
                                     proj) == "本项目不测第三方接口"
        assert skip_rules.reason_for("【正向】正常查询", proj) == ""
        # 坏配置 → 视为无规则，不炸
        with open(os.path.join(d, "skip_rules.json"), "w",
                  encoding="utf-8") as fh:
            fh.write("{broken")
        skip_rules.clear_cache()
        assert skip_rules.reason_for("接口报错", proj) == ""
    finally:
        shutil.rmtree(os.path.join(ROOT, "data", "projects", proj),
                      ignore_errors=True)
        skip_rules.clear_cache()


def test_skip_rule_lands_in_generated_script(real_projects):
    from core.ui.script_generator import generate
    cases = [{"用例标题": "【异常】第三方实时位置接口报错提示查询失败并可重试",
              "页面菜单": "车辆查询",
              "测试步骤": "1、点击菜单「车辆查询」",
              "预期结果": "1、页面跳转登录页"}]
    script, _ = generate(cases, "http://127.0.0.1:9/", "商用大数据")
    assert '@pytest.mark.skip(reason="本项目不测第三方接口")' in script


# ------------------------------------------------------------ 车牌约定一致性

def _plates():
    p = os.path.join(ROOT, "data", "projects", "商用大数据", "data",
                     "plates.json")
    with open(p, encoding="utf-8") as fh:
        return json.load(fh)


def test_plates_confirmed_pool_matches_user_spec(real_projects):
    plates = _plates()
    conf = {p["plate"]: p["color"] for p in plates["plates"]}
    assert conf == {"云F07017D": "黄绿色", "云F03786D": "黄绿色",
                    "粤BGK491": "黄色", "粤BEJ894": "蓝色",
                    "粤BKE210": "蓝色", "粤BLG064": "蓝色",
                    "粤BNV516": "蓝色", "云F03771D": "黄绿色"}
    # 候选车道 2026-10-29 真机探针证实有数据，已并入 confirmed（探针结论落盘可查）
    assert plates.get("candidate") == []


def test_assignments_target_confirmed_plates_only(real_projects):
    plates = _plates()
    conf = {p["plate"] for p in plates["plates"]}
    reserved = {p["plate"] for p in plates.get("reserved_invalid", [])}
    # 允许的「旧值」：无效假车牌 + 两处真机证据驱动的换牌
    # - 陕云F07017D：文档笔误
    # - 云F07017D：2026-10-29 真机近24H查无轨迹数据 → 换有数据的黄绿牌
    allow = ("陕YH0009", "京A12345", "京a12345", "陕云F07017D", "云F07017D")
    for a in plates["assignments"]:
        for o, n in a["pairs"]:
            assert o.startswith(allow), a
            # 新车牌：confirmed 池成员（大小写形态也算，如小写输入用例）；
            # 或 reserved_invalid 成员——空态用例的换牌目标就是预留空态牌
            # （2026-11-02：无定位数据用例误填真实牌导致空态场景查出数据），
            # 但只允许发生在标题明确是空态语义的 assignment 上。
            if any(n.upper() == c.upper() for c in conf):
                continue
            assert n in reserved, a
            assert ("空态" in a["title"] or "无定位" in a["title"]
                    or "无数据" in a["title"]), a


def test_factory_templates_match_plate_pool(real_projects):
    """工厂产物与约定联动：正向模板行 = confirmed 池，颜色逐行一致。"""
    import openpyxl
    plates = _plates()
    conf = [(p["plate"], p["color"]) for p in plates["plates"]]
    for fname in ("批量实时位置查询模板-正向.xlsx",
                  "批量历史轨迹查询模板-正向.xlsx"):
        path = os.path.join(ROOT, "data", "projects", "商用大数据", "data",
                            fname)
        wb = openpyxl.load_workbook(path, read_only=True)
        ws = wb.worksheets[0]
        rows = [(str(r[0]), str(r[1])) for r in
                ws.iter_rows(min_row=2, values_only=True) if r[0]]
        wb.close()
        assert rows == conf, fname


def test_unfilled_file_picked_for_case39(real_projects):
    """造数文件接回用例链路：test_39（empty 场景）能唯一命中未填充文件。"""
    from core.ui import data_files as df
    files = df.scan_files("商用大数据")
    rows = {f: df.rows_of(os.path.join(df.project_data_dir("商用大数据"), f))
            for f in files}
    module_files = ["批量实时位置查询模板-正向.xlsx",
                    "批量实时位置查询模板-超过100条数据.xlsx",
                    "批量查询-实时位置-车牌号为空-异常.xlsx",
                    "批量查询-实时位置-未填充.xlsx"]
    hit = df.pick(module_files, "【异常】上传未填充数据的模板提示文件中未检测到查询对象信息",
                  {f: rows.get(f, 0) for f in module_files})
    assert hit == "批量查询-实时位置-未填充.xlsx"
    # 正向用例仍唯一命中正向文件（不受新文件干扰）
    assert df.pick(module_files, "【正向】上传10行合法模板完成字段校验并发起批量查询",
                   {f: rows.get(f, 0) for f in module_files}) \
        == "批量实时位置查询模板-正向.xlsx"
