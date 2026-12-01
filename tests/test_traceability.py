"""REQ → 用例溯源：抽取 / 赋值 / 双向校验 / 缺口 / 工作簿回读。"""

from __future__ import annotations

from core.agents.case_agent import spec
from core.generator import gate, traceability as tr

TEXT = """# 3.1.1 车辆查询

1、输入车牌号后点击【查询】；
2、车牌号为空时提示「请输入车牌号」。

Given 用户已登录
When 输入有效车牌号
Then 展示车辆实时位置
"""


def _cases() -> list[dict]:
    base = {"前置条件": "已登录", "优先级": "P0", "备注": "", "页面菜单": "查询",
            "测试结果": "", "截图": "", "模块": "车辆查询"}
    return [
        {**base, "用例标题": "输入车牌号查询车辆位置",
         "测试步骤": "1、输入车牌号\n2、点击【查询】",
         "预期结果": "1、展示车辆实时位置"},
        {**base, "用例标题": "车牌号为空提交",
         "测试步骤": "1、清空车牌号\n2、点击【查询】",
         "预期结果": "1、提示「请输入车牌号」"},
    ]


def test_extract_points_numbered_and_bdd():
    pts = tr.extract_points(TEXT, prefix="3.1.1")
    ids = [p["id"] for p in pts]
    assert "3.1.1-1" in ids and "3.1.1-2" in ids
    assert "BDD-Given-1" in ids and "BDD-When-1" in ids
    assert "BDD-Then-1" in ids


def test_ensure_req_ids_keeps_valid_and_fills_missing():
    pts = tr.extract_points(TEXT, prefix="3.1.1")
    cases = _cases()
    cases[0]["req_id"] = "BDD-When-1"          # 模型给的合法 id 保留
    cases[1].pop("req_id", None)               # 缺 req_id，按相似度回填
    stats = tr.ensure_req_ids(cases, pts)
    assert cases[0]["req_id"] == "BDD-When-1"
    assert cases[1]["req_id"] == "3.1.1-2"     # 「请输入车牌号」对应需求点 2
    assert stats == {"kept": 1, "filled": 1, "unmatched": 0}


def test_unmatched_case_gets_req0_not_forced():
    pts = tr.extract_points(TEXT, prefix="3.1.1")
    cases = [{"用例标题": "zzz qqq", "测试步骤": "1、foo bar",
              "预期结果": "1、baz", "模块": "车辆查询"}]
    stats = tr.ensure_req_ids(cases, pts)
    assert cases[0]["req_id"] == "REQ-0"
    assert stats["unmatched"] == 1


def test_check_bidirectional_and_gap():
    all_pts = tr.extract_points(TEXT, prefix="3.1.1")
    pts = [p for p in all_pts if p["id"] in ("3.1.1-1", "3.1.1-2")]
    assert len(pts) == 2
    cases = _cases()
    cases[0]["req_id"] = "3.1.1-1"
    cases[1]["req_id"] = "REQ-0"
    # 软覆盖（2026-10-30）：3.1.1-2 没被 req_id 指到，但「车牌号为空提交」
    # 用例与其语义强匹配（≥0.10），不再报假缺口，进 soft_covered 留证据。
    res = tr.check(pts, cases)
    assert res["total_points"] == 2
    assert res["coverage"] == 1.0
    assert res["uncovered"] == []
    assert "3.1.1-2" in [p["id"] for p in res["soft_covered"]]
    assert res["orphan_cases"] == ["车牌号为空提交"]
    assert res["point_case_counts"]["3.1.1-1"] == 1
    # 真缺口：没有任何用例语义沾边的需求点仍要报。
    pts2 = pts + [{"id": "3.1.1-99", "text": "登月舱燃料加注阀与遥测自检"}]
    res2 = tr.check(pts2, cases)
    assert "3.1.1-99" in [p["id"] for p in res2["uncovered"]]
    assert res2["coverage"] < 1


def test_gate_reports_gap_without_blocking():
    pts = [p for p in tr.extract_points(TEXT, prefix="3.1.1")
           if p["id"] in ("3.1.1-1", "3.1.1-2")]
    pts.append({"id": "3.1.1-99", "text": "登月舱燃料加注阀与遥测自检"})
    cases = _cases()
    cases[0]["req_id"] = "3.1.1-1"
    cases[1]["req_id"] = "3.1.1-1"
    plain = gate.run_gate(cases, kind="ui")
    traced = gate.run_gate(cases, kind="ui", points=pts)
    assert traced["pass"] == plain["pass"]          # G9 只警告不阻断
    assert any(w["code"] == "G9" for w in traced["warnings"])
    assert traced["sections"]["需求点覆盖"]["coverage"] < 1
    # 语义有对应用例的需求点不报 G9（软覆盖消假缺口）
    traced2 = gate.run_gate(cases, kind="ui", points=pts[:2])
    assert not any(w["code"] == "G9" for w in traced2["warnings"])


def test_workbook_with_trace_roundtrip(tmp_path):
    path = str(tmp_path / "cases.xlsx")
    cases = _cases()
    cases[0]["req_id"] = "3.1.1-1"
    spec.write_workbook(cases, path, kind="ui", with_trace=True)
    back = spec.read_workbook(path)
    assert back[0]["req_id"] == "3.1.1-1"

    # 默认仍 10 列：老批次写出不新增要求，读回也没有 req_id 键
    plain_path = str(tmp_path / "plain.xlsx")
    spec.write_workbook(cases, plain_path, kind="ui")
    assert "req_id" not in spec.read_workbook(plain_path)[0]


def test_extract_points_skips_refs_headers_and_leadin():
    """图表引用行/表头行/短引导行不是需求点（否则溯源假扣分，2026-10-30 实测）。"""
    pts = tr.extract_points(
        "【表1】\n图2 改版-某页面\n字段 / UI 控件 / 必填 / 取值/示例 / 说明\n"
        "查询条件字段：\n车牌号 / 输入框 / 必填 / 陕A12345 / 省级简称",
        prefix="X")
    assert [p["text"] for p in pts] == ["车牌号 / 输入框 / 必填 / 陕A12345 / 省级简称"]


def test_extract_points_header_match_is_case_insensitive():
    assert tr._is_header_row(["字段", " UI 控件 ", "必填", "取值/示例", "说明"])
    assert not tr._is_header_row(["支付渠道", "单选", "必填", "微信支付"])


def test_extract_points_skips_refs_headers_and_leadin():
    """图表引用行/表头行/短引导行不是需求点（否则溯源假扣分，2026-10-30 实测）。"""
    pts = tr.extract_points(
        "【表1】\n图2 改版-某页面\n字段 / UI 控件 / 必填 / 取值/示例 / 说明\n"
        "查询条件字段：\n车牌号 / 输入框 / 必填 / 陕A12345 / 省级简称",
        prefix="X")
    assert [p["text"] for p in pts] == ["车牌号 / 输入框 / 必填 / 陕A12345 / 省级简称"]


def test_extract_points_header_match_is_case_insensitive():
    assert tr._is_header_row(["字段", " UI 控件 ", "必填", "取值/示例", "说明"])
    assert not tr._is_header_row(["支付渠道", "单选", "必填", "微信支付"])


def test_boundary_points_flagged_not_counted_as_covered():
    """呈现类「平台测不到」项标 boundary：不入 covered、不被 soft_covered
    吞掉虚增覆盖率（2026-10-30 实证 U5-2/U6-1 假阳性）。

    特征词由调用方/项目配置给（代码里不内置业务词），这里显式传一份样本。
    """
    kws = ["地图标点", "定位图标", "轨迹", "10min更新"]
    pts = [p for p in tr.extract_points(TEXT, prefix="3.1.1")
           if p["id"] in ("3.1.1-1", "3.1.1-2")]
    pts += [{"id": "3.1.1-9", "text": "车辆在地图上标点并显示定位图标方向"},
            {"id": "3.1.1-8", "text": "轨迹点每 10min更新 一次"}]
    cases = _cases()
    cases[0]["req_id"] = "3.1.1-1"
    cases[1]["req_id"] = "3.1.1-2"
    res = tr.check(pts, cases, boundary_kws=kws)
    bids = [p["id"] for p in res["boundary"]]
    assert bids == ["3.1.1-9", "3.1.1-8"]        # 命中特征词即标边界
    assert all("evidence" in p for p in res["boundary"])
    assert "3.1.1-9" not in [p["id"] for p in res["soft_covered"]]
    assert "3.1.1-9" not in [p["id"] for p in res["uncovered"]]
    assert res["boundary_count"] == 2
    assert res["coverage"] == 1.0                # 分母 = total - boundary
    # 边界项即使被 req_id 指到也不算真覆盖：9 号不进 covered/soft/uncovered。
    cases[0]["req_id"] = "3.1.1-9"
    res2 = tr.check(pts, cases, boundary_kws=kws)
    assert "3.1.1-9" not in [p["id"] for p in res2["soft_covered"]]
    assert res2["coverage"] == 1.0
    # 若分母未排除边界项，这里会是被 req_id 假指后的 2/4=0.5——
    # 得 1.0 恰证明分母 = total - boundary（1/2 号均有软覆盖证据）。


def test_boundary_keywords_merge_builtin_platform_and_project(tmp_path, monkeypatch):
    """内置通用词 + 平台级 + 项目级增量合并；大小写不敏感、重复不叠加。

    业务对象名**不内置在代码里**（换了项目就串味），必须能靠项目配置声明
    「本项目哪类东西不可断言」——所以这条既是合并测试，也是项目级生效的闸。
    """
    import json

    from core import project_config

    proj = "边界词项目"
    pdir = tmp_path / "data" / "projects" / proj / "config"
    pdir.mkdir(parents=True)
    (pdir / "trace_boundary.json").write_text(json.dumps(
        {"keywords": ["占位不可断言项", "Canvas"]}, ensure_ascii=False),
        encoding="utf-8")
    monkeypatch.setattr(project_config, "_ROOT", str(tmp_path))
    project_config.clear_cache()

    kws = tr.load_boundary_kws(proj)
    assert "占位不可断言项" in kws                 # 项目级配置生效
    assert sum(1 for k in kws if k.lower() == "canvas") == 1    # 大小写去重
    assert tr.is_boundary("以占位不可断言项方式呈现", kws) is True
    assert tr.is_boundary("提示「请输入必填项」", kws) is False
    project_config.clear_cache()


def test_boundary_kws_without_project_are_generic_only():
    """不给项目名时只能拿到通用技术词——绝不能凭空拿到某个项目的业务词。"""
    kws = tr.load_boundary_kws()
    assert "canvas" in kws
    assert not [k for k in kws if k.startswith("占位")]


def test_mixed_row_with_map_word_is_not_boundary():
    """混合行（呈现类 + 标题区字段捆绑）不算整行边界：边界语义只在
    长描述单元格出现、功能点标签（短单元格）是可断言类 → 保持可计分。
    纯呈现行（短单元格=呈现类短词）才是边界（2026-10-30 实证：
    U5-2/U5-4/U6-3/U6-6 恰 4 条，与人工定性一致）。

    样本词在这里显式给出，不依赖任何项目的配置文件——用例数据自带口径。
    """
    kws = ["呈现A", "呈现B", "组件C"]
    pure = ("单一对象可视 / 基于“实时查询”返回后，以查询详情+组件C"
            "（前端）呈现A / 呈现A / 基于经纬度实现呈现B")
    mixed = ("单一对象可视 / 基于“实时查询”返回后，以查询详情+组件C"
             "（前端）呈现A / 查询详情 / 标题区：字段甲、字段乙")
    assert tr._row_is_boundary(pure, kws) is True
    assert tr._row_is_boundary(mixed, kws) is False


def test_weak_band_keeps_borderline_out_of_real_gaps(monkeypatch):
    """0.08~0.15 的语义沾边点进弱匹配档：不报真缺口，也不计入覆盖。

    2026-12-01 实测：147 条「未覆盖」里 134 条最佳相似度落在 0.08~0.15，
    2-gram 对表格行/长段落天然低估；直接报缺口是冤枉，直接算覆盖是虚增。
    相似度按文本打桩，避免依赖具体字面的 2-gram 巧合。
    """
    scores = {"甲": 0.12, "乙": 0.03, "丙": 0.40}
    monkeypatch.setattr(tr, "_score", lambda a, b: scores[str(b)[0]])
    points = [{"id": "REQ-1", "text": "甲字段行 / 文本 / 必填"},
              {"id": "REQ-2", "text": "乙功能：保存后提示成功"},
              {"id": "REQ-3", "text": "丙功能：保存后提示成功并刷新"}]
    cases = [{"用例标题": "随便一条", "测试步骤": "点保存", "预期结果": "提示成功"}]
    r = tr.check(points, cases, soft=0.15)
    assert [p["id"] for p in r["weak_covered"]] == ["REQ-1"]
    assert [p["id"] for p in r["uncovered"]] == ["REQ-2"]
    assert r["covered_points"] == 1                  # 弱匹配不算覆盖
    assert r["weak_threshold"] == 0.105


def test_weak_band_disabled_when_threshold_is_zero(monkeypatch):
    """弱匹配阈值可显式传 0：严格模式回到「要么覆盖要么缺口」。"""
    monkeypatch.setattr(tr, "_score", lambda a, b: 0.12)
    points = [{"id": "REQ-1", "text": "乙功能：保存后提示成功"}]
    cases = [{"用例标题": "无关用例"}]
    r = tr.check(points, cases, soft=0.15, weak=0)
    assert r["weak_covered"] == [] and r["uncovered"]
