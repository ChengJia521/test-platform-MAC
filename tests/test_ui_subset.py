"""UI 精简子集（core/ui/ui_subset）：core / optional / exclude 三档的判定。

这层是「用例 → 脚本」之间的过滤器。规则一旦被放宽，全量用例又会灌进生成器，
所以每条规则（U1~U9）都要有对应用例钉住。
"""

from core.ui import ui_subset

CODE = lambda res, tier: [r["code"] for r in res[tier]]  # noqa: E731


def _case(title, steps="1、点击【查询】", prio="P1", module="车辆查询",
          front="已登录且具备菜单权限", exp="1、列表展示 10 条数据记录"):
    return {"用例标题": title, "前置条件": front, "测试步骤": steps,
            "预期结果": exp, "优先级": prio, "备注": "", "模块": module,
            "页面菜单": module}


def _tier_of(res, title):
    for tier in ("pick", "optional", "exclude"):
        for row in res[tier]:
            if row["title"] == title:
                return tier, row["code"]
    raise AssertionError(f"用例未出现在任何档：{title}")


# ---------------------------------------------------------------- 排除档
def test_backend_only_case_is_excluded():
    """纯后端核对没有页面动作，进 UI 套件只会白跑。"""
    res = ui_subset.select([_case("【正向】接口返回与数据库一致",
                                  "1、比对接口返回与数据库记录")])
    assert _tier_of(res, "【正向】接口返回与数据库一致") == ("exclude", "U1")


def test_manual_observation_case_is_excluded():
    res = ui_subset.select([_case("【正向】核对地图样式", "1、人工观察地图图层配色")])
    assert _tier_of(res, "【正向】核对地图样式") == ("exclude", "U2")


def test_env_dependent_case_is_excluded():
    """会话过期/推送这类场景 UI 层无法稳定复现，靠脚本只会稳定失败。"""
    res = ui_subset.select([_case("【异常】会话过期后跳转登录页",
                                  "1、点击【提交】", front="等待登录会话过期")])
    assert _tier_of(res, "【异常】会话过期后跳转登录页") == ("exclude", "U3")


# ---------------------------------------------------------------- 可存档
def test_low_step_mapping_goes_optional_not_excluded():
    """步骤句式不合格先降级为可选：改好句式还能回来，不该直接判死。"""
    res = ui_subset.select([_case("【正向】输入车牌后查询",
                                  "1、输入云F07017D\n2、点击【查询】\n3、页面展示结果")])
    assert _tier_of(res, "【正向】输入车牌后查询") == ("optional", "U4")


def test_p2_read_case_goes_optional():
    res = ui_subset.select([
        _case("【正向】查询实时位置", "1、点击【查询】", prio="P0"),
        _case("【异常】导出失败提示重试", "1、导出「实时定位信息」", prio="P2"),
    ])
    assert _tier_of(res, "【异常】导出失败提示重试") == ("optional", "U7")


# ---------------------------------------------------------------- 保留档
def test_module_main_path_is_always_kept():
    res = ui_subset.select([
        _case("【正向】查询实时位置", "1、点击【查询】", prio="P2"),
        _case("【正向】查询历史轨迹", "1、点击【查询】", prio="P2"),
    ])
    tier, code = _tier_of(res, "【正向】查询实时位置")
    assert (tier, code) == ("pick", "U8")


def test_parameter_variant_is_downgraded():
    """U5 只认**真重复**：标题归一化相同（同场景只差数字）才算参数化变体。

    旧版按「维度 ⊆ 已覆盖」判重，真实产物里把「机型代码为空」「重新上传」
    「下载结果」这类不同字段/页面的场景全判成重复（U5 占可选档 64/78），
    UI 子集被压到 12%。归因后改为只认正向证据。
    """
    res = ui_subset.select([
        _case("【边界】上传100行模板全部解析成功", "1、点击【上传】", prio="P0"),
        _case("【边界】上传200行模板全部解析成功", "1、点击【上传】", prio="P1"),
        _case("【边界】上传不足1行模板提示错误", "1、点击【上传】", prio="P1"),
    ])
    assert _tier_of(res, "【边界】上传200行模板全部解析成功") == ("optional", "U5")
    # 归一化不同（提示错误 vs 全部解析成功）= 独立场景，不判重
    assert _tier_of(res, "【边界】上传不足1行模板提示错误")[0] == "pick"


def test_same_dim_distinct_scenarios_are_kept():
    """同维度、不同字段/流程 = 独立场景。这是真实产物里被错杀最多的一类。"""
    res = ui_subset.select([
        _case("【异常】机型代码为空点确定提示请输入机型代码", "1、点击【确定】"),
        _case("【异常】机型名称为空点确定提示必填", "1、点击【确定】"),
        _case("【正向】重新上传模板回到上传页", "1、点击【重新上传】"),
        _case("【正向】结果反馈页下载异常列表csv", "1、点击【下载】"),
    ])
    for t in ("【异常】机型代码为空点确定提示请输入机型代码",
              "【异常】机型名称为空点确定提示必填",
              "【正向】重新上传模板回到上传页",
              "【正向】结果反馈页下载异常列表csv"):
        assert _tier_of(res, t)[0] == "pick", t
    row = next(r for r in res["pick"] if r["title"].startswith("【异常】机型名称为空"))
    assert "独立场景" in row["reasons"][-1]      # 同维度靠「独立场景」留在 pick


def test_budget_overflow_goes_optional():
    res = ui_subset.select([
        _case("【正向】查询实时位置", "1、点击【查询】", prio="P0"),
        _case("【边界】车牌号为空", "1、点击【查询】", prio="P1"),
        _case("【异常】查询报错提示失败", "1、点击【查询】", prio="P1"),
        _case("【异常】查询超时提示重试", "1、点击【查询】", prio="P1"),
    ], per_module=2)
    assert len(res["pick"]) == 2
    assert "U6" in CODE(res, "optional")


def test_fresh_dimension_is_kept():
    res = ui_subset.select([
        _case("【正向】查询实时位置", "1、点击【查询】", prio="P0"),
        _case("【异常】查询报错提示失败", "1、点击【查询】", prio="P1"),
    ])
    assert _tier_of(res, "【异常】查询报错提示失败") == ("pick", "U9")


# ---------------------------------------------------------------- 汇总与导出
def test_stats_and_modules_are_consistent():
    res = ui_subset.select([
        _case("【正向】查询实时位置", "1、点击【查询】", prio="P0"),
        _case("【异常】人工核对地图", "1、人工观察地图图层", prio="P1"),
    ])
    st = res["stats"]
    assert st["total"] == 2
    assert st["pick"] + st["optional"] + st["exclude"] == st["total"]
    assert res["modules"]["车辆查询"]["total"] == 2
    assert "进自动化" in ui_subset.describe(res)


def test_pick_cases_returns_objects_in_order():
    cases = [_case("【正向】查询实时位置", "1、点击【查询】", prio="P0"),
             _case("【异常】人工核对地图", "1、人工观察地图图层", prio="P1")]
    picked = ui_subset.pick_cases(cases)
    assert [c["用例标题"] for c in picked] == ["【正向】查询实时位置"]
    assert picked[0] is cases[0]


def test_every_excluded_row_carries_reason():
    """不进的用例必须给得出原因，否则用户只能猜「为什么少了」。"""
    res = ui_subset.select([
        _case("【正向】接口返回与数据库一致", "1、比对接口返回与数据库记录"),
        _case("【正向】查询实时位置", "1、点击【查询】"),
    ])
    for row in res["exclude"]:
        assert row["reasons"] and row["reasons"][0].startswith("U")


def test_empty_batch_is_safe():
    res = ui_subset.select([])
    assert res["stats"]["total"] == 0
    assert res["stats"]["ratio"] == 0.0


# ---------------------------------------------- 缺前置动作（B-4 生成期识别）
def test_missing_prologue_first_step_view_only():
    """首步即查看、后面才有动作 → optional U10，提示补前置步骤。"""
    res = ui_subset.select([
        _case("【正向】先看统计再查询",
              "1、查看字段校验页面的条数统计；2、点击【开始查询】"),
        _case("【正向】先动作再看", "1、点击【查询】；2、查看结果列表"),
    ])
    tier, code = _tier_of(res, "【正向】先看统计再查询")
    assert (tier, code) == ("optional", "U10")
    row = next(r for r in res["optional"] if r["title"] == "【正向】先看统计再查询")
    assert "缺前置动作" in row["reasons"][0]
    # 对照组：动作在前的用例不受影响，正常进 pick 保底档。
    assert _tier_of(res, "【正向】先动作再看") == ("pick", "U8")


def test_missing_prologue_all_steps_view_only():
    """整条全是查看类：不排除（人工仍可执行），归 optional 并点名补动作链。"""
    res = ui_subset.select([
        _case("【正向】只看状态", "1、查看「车牌号」取值；2、查看「查询时段」默认值"),
    ])
    assert res["exclude"] == []
    assert _tier_of(res, "【正向】只看状态") == ("optional", "U10")
    row = next(r for r in res["optional"] if r["title"] == "【正向】只看状态")
    assert "无动作链" in row["reasons"][0]


# ---------------------------------------------------------------- 预算自适应
def test_budget_scales_with_module_size():
    """大模块预算随候选数走（40%），固定下限 8 会把大模块卡在 12%。"""
    cases = [_case(f"【正向】查询实时位置场景{chr(65 + i)}", "1、点击【查询】", prio="P0")
             for i in range(20)]
    res = ui_subset.select(cases)
    assert len(res["pick"]) == 8              # 20 × 40% = 8，与下限一致
    assert sum(1 for r in res["optional"] if r["code"] == "U6") == 12

    big = [_case(f"【正向】查询实时位置场景{chr(65 + i)}", "1、点击【查询】", prio="P0")
           for i in range(30)]
    res = ui_subset.select(big)
    assert len(res["pick"]) == 12             # 30 × 40% = 12 > 下限 8


def test_per_module_param_acts_as_floor():
    """显式传入的 per_module 是下限，不再被规模稀释。"""
    cases = [_case(f"【正向】查询实时位置场景{chr(65 + i)}", "1、点击【查询】", prio="P0")
             for i in range(30)]
    res = ui_subset.select(cases, per_module=15)
    assert len(res["pick"]) == 15


def test_small_module_uses_floor_budget():
    cases = [_case(f"【正向】查询实时位置场景{chr(65 + i)}", "1、点击【查询】", prio="P0")
             for i in range(5)]
    res = ui_subset.select(cases)
    assert len(res["pick"]) == 5              # 5 < 下限 8，全保留
