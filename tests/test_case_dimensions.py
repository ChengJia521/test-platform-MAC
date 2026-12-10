"""8 维覆盖矩阵与优先级口径（core/generator/dimensions）。

这些断言锁住三件事：
1. 维度是**推断**出来的，不是模型自报的——否则门禁形同虚设；
2. 优先级口径（P0 关键写路径 / P1 其他写 / P2 读）不会被后续改动放宽；
3. 覆盖要求按**口径档**算，把关键写路径标成 P2 也躲不掉 N/B/E 要求。
"""

from core.generator import dimensions as dim


def _case(title, steps="1、点击【查询】", exp="1、列表展示 10 条数据记录",
          prio="P1", module="车辆查询"):
    return {"用例标题": title, "测试步骤": steps, "预期结果": exp,
            "优先级": prio, "备注": "", "模块": module, "页面菜单": module,
            "前置条件": "已登录"}


# --------------------------------------------------------------- 维度推断
def test_infer_normal_and_boundary_from_prefix():
    assert dim.infer_dims(_case("【正向】默认选中实时位置table")) == ["N"]
    assert dim.infer_dims(_case("【边界】上传0条数据模板"))[0] == "B"


def test_infer_by_content_not_by_declaration():
    """没写前缀也能按内容认出维度：第三方接口报错 → E+D，XSS → S。"""
    e_d = dim.infer_dims(_case("【异常】第三方接口报错提示查询失败"))
    assert "E" in e_d and "D" in e_d
    assert "S" in dim.infer_dims(_case("【异常】备注输入XSS脚本被转义"))
    assert "A" in dim.infer_dims(_case("【异常】会话过期后跳转登录页"))
    assert "I" in dim.infer_dims(_case("【异常】连续点击提交按钮仅生成一条任务"))
    assert "T" in dim.infer_dims(_case("【异常】上传扩展名为xls的文件被拦截"))


def test_dim_labels_are_stable():
    assert dim.dim_labels(["N", "E"]) == "N-正常/E-异常"
    assert dim.DIM_ORDER == ("N", "B", "T", "E", "A", "D", "I", "S")


# --------------------------------------------------------------- 优先级口径
def test_policy_priority_three_tiers():
    write = _case("【正向】上传模板并提交查询", "1、上传「模板」\n2、点击【提交】")
    assert dim.op_kind(write) == "write"
    assert dim.is_core_write(write)
    assert dim.policy_priority(write) == "P0"

    # 关键模块里的异常用例仍是 P1：不然同模块每条都要求 P0，档位失去区分度。
    assert dim.policy_priority(_case("【异常】上传超限文件被拦截")) == "P1"
    assert dim.policy_priority(_case("【正向】查询实时位置")) == "P2"


def test_batch_is_a_qualifier_not_a_core_write():
    """「批量」只限定范围：批量查询/批量上图是读，不按 P0 要八维。"""
    read = _case("【正向】多对象批量轨迹上图进入详情并联动显示",
                 "1、点击【批量查询】")
    assert not dim.is_core_write(read)
    assert dim.policy_priority(read) == "P2"
    # 真正的批量写仍由「导入/上传/提交」命中。
    assert dim.is_core_write(_case("【正向】批量导入模板", "1、上传「模板」"))


def test_required_dims_by_priority():
    # 2026-11-17 改口径：P0 不再是八维全覆盖（真交付稿凑不齐，门禁永远红）。
    # 与 prompt_sections / case_prompt 的措辞同源，改一处必须改三处。
    assert dim.required_dims("P0") == ("N", "B", "E")
    assert dim.required_dims("P1") == ("N", "B", "E")
    assert dim.required_dims("P2") == ("N", "B")
    assert dim.required_dims("") == ("N", "B", "E")           # 空档按 P1 保守处理


def test_low_priority_write_is_flagged():
    issues = dim.priority_issues(_case("【异常】导入文件被拦截", "1、上传「模板」",
                                       prio="P2"))
    assert [i["code"] for i in issues] == ["V2"]
    # 读操作标 P2 是合规的，不该被报。
    assert dim.priority_issues(_case("【正向】查询实时位置", prio="P2")) == []


def test_case_requirement_follows_policy_not_stated_priority():
    """把关键写路径标成 P2 也不能少要维度。"""
    sneaky = _case("【正向】提交批量查询任务", "1、上传「模板」\n2、点击【提交】",
                   prio="P2")
    assert dim.case_requirement(sneaky) == ("N", "B", "E")


# --------------------------------------------------------------- 模块矩阵
def _full_module():
    return [
        _case("【正向】上传模板并提交查询", "1、上传「模板」\n2、点击【提交】", prio="P0"),
        _case("【边界】上传0条数据模板", "1、上传「空模板」", prio="P1"),
        _case("【异常】上传扩展名为xls的文件", "1、上传「错误.xls」", prio="P1"),
        _case("【异常】未登录提交跳转登录页", "1、点击【提交】", prio="P1"),
        _case("【异常】第三方接口报错提示失败", "1、点击【提交】", prio="P1"),
        _case("【异常】连续点击提交仅生成一条", "1、连续点击【提交】", prio="P1"),
        _case("【异常】备注输入XSS脚本被转义", "1、点击【备注】", prio="P1"),
    ]


def test_matrix_core_write_module_needs_three_dims():
    m = dim.matrix({"批量查询": _full_module()})
    row = m["modules"][0]
    assert row["required"] == ["N", "B", "E"]    # 八维是上限不是门槛
    assert row["missing"] == []                  # N/B/E 全有
    assert m["pass"] is True


def test_matrix_hard_only_when_core_dims_missing():
    only_positive = [_case("【正向】上传模板并提交查询", "1、上传「模板」", prio="P0")]
    m = dim.matrix({"批量查询": only_positive})
    assert m["pass"] is False
    # 默认只把主干 N 与异常 E 当硬缺口，其余维度进「待补」。
    assert m["hard_missing"][0]["dims"] == ["E"]


def test_matrix_strict_mode_turns_every_missing_dim_hard():
    # 只有正向 + 异常 → 缺 B。默认硬缺口只认 N/E，strict 才把 B 也当硬缺口。
    partial = [
        _case("【正向】查询实时位置", prio="P2"),
        _case("【异常】查询报错提示失败", prio="P2"),
    ]
    assert [r["missing"] for r in dim.matrix({"车辆查询": partial})["modules"]] == [["B"]]
    assert dim.matrix({"车辆查询": partial})["pass"] is True      # B 属软缺口，不拦
    strict = dim.matrix({"车辆查询": partial}, strict=True)
    assert strict["pass"] is False
    assert [r["dims"] for r in strict["hard_missing"]] == [["B"]]


def test_matrix_read_module_needs_boundary_but_missing_normal_is_hard():
    read = [_case("【正向】查询实时位置", prio="P2")]
    m = dim.matrix({"车辆查询": read})
    row = m["modules"][0]
    assert row["required"] == ["N", "B"]
    assert row["missing"] == ["B"]
    assert m["pass"] is True                    # 缺边界只是待补，不拦

    only_exception = [_case("【异常】查询报错提示失败", prio="P2")]
    assert dim.matrix({"车辆查询": only_exception})["pass"] is False


def test_query_case_with_generation_word_in_expectation_is_read():
    """op_kind 标题优先：查询用例预期含「生成/更新」不再被全文误判成写
    （2026-10-30 实测 U2 四条 P2 低于口径 P1 全由此来）。"""
    c = _case("【边界】查询时段超过7天1分钟被拦截",
              "1、在「查询时段」输入「2026-01-01~2026-01-08 00:01」\n2、点击【查询】",
              "1、提示「查询时段不能超过7天」\n2、轨迹数据不生成", prio="P2")
    assert dim.op_kind(c) == "read"
    assert dim.policy_priority(c) == "P2"
    assert dim.priority_issues(c) == []


def test_title_positive_signal_infers_normal_dim_without_prefix():
    """模型漏写【正向】前缀时，标题「成功/正确/正常/有效」补 N 证据；
    异常用例标题（失败/被拦截）不受影响。"""
    ok = _case("车辆历史轨迹查询-车牌号与颜色均正确时查询成功",
               "1、点击【查询】", "1、提示「查询失败」时不符合")
    assert "N" in dim.infer_dims(ok)
    bad = _case("车辆历史轨迹查询-车牌号为空时提交被拦截",
                "1、点击【查询】", "1、提示「车牌号不能为空」")
    assert "N" not in dim.infer_dims(bad)


def test_expectation_only_keyword_is_not_a_core_write():
    """列头「创建时间」这类只出现在预期里的词不代表这条用例发起了写动作。

    2026-12-10 判例 UI-005/UI-029：纯查询用例因预期里的结果描述被抬成 P0，
    正向 P1 被判「低于口径」。全库同口径实测 1317 → 829（不再误判 488 条）。
    """
    read = _case("【正向】下载中心按任务创建时间降序展示导出文件",
                 "1、进入「下载中心」页面\n2、查看文件列表排序",
                 "1、记录按任务创建时间降序排列，列头含创建时间")
    assert not dim.is_core_write(read)
    assert dim.policy_priority(read) == "P1"      # 下载本身仍是写，只是不属关键写路径
    assert not [i for i in dim.priority_issues(read) if "P0" in i["detail"]]
    # 动作在标题/步骤里时照旧命中。
    assert dim.is_core_write(_case("【正向】提交并保存", "1、点击【保存】"))
    # 名词化的同一批词不算动作。
    assert not dim.is_core_write(_case("【正向】查看创建人与任务创建时间",
                                      "1、查看列表"))
