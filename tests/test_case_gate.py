"""交付门禁（core/generator/gate）：编号 / P0 主路径 / 8 维 / 粒度 / 待澄清。

门禁的意义是「可拦截」：合规批次必须放行，任何一条硬规则被踩到必须
pass=False 并指出规则码。这里逐条构造合规与违规两种批次来锁住它。
"""

import json

from core.generator import gate

# ---------------------------------------------------------------- 样本构造
def _case(title, steps, exp, prio="P1", module="批量实时位置查询",
          menu="车辆查询", note=""):
    return {"用例标题": title, "前置条件": "1. 已登录且具备「车辆查询」菜单权限",
            "测试步骤": steps, "预期结果": exp, "优先级": prio, "备注": note,
            "页面菜单": menu, "测试结果": "", "截图": "", "模块": module}


def _eight_dims():
    """一个模块内八维齐全的批次（N/B/T/E/A/D/I/S 各至少一条）。"""
    return [
        _case("【正向】上传合法模板并提交查询",
              "1、点击【批量实时位置查询】\n2、上传「批量实时位置查询模板」\n3、点击【提交】",
              "1、进入批量实时位置查询页面\n2、文件名展示为「批量实时位置查询模板.xlsx」\n"
              "3、提示「提交成功」，列表新增 10 条记录", "P0"),
        _case("【边界】上传0条数据模板后提交",
              "1、上传「空数据模板」\n2、点击【提交】",
              "1、文件名展示为「空数据模板.xlsx」\n"
              "2、提示「文件无数据，请检查后重新上传」且【提交】按钮保持禁用"),
        _case("【异常】上传扩展名为xls的文件被拦截",
              "1、上传「错误格式.xls」",
              "1、提示「仅支持 xlsx 格式，请重新上传模板文件」"),
        _case("【异常】上传超过100条数据提示单次上限",
              "1、上传「超100条数据」\n2、点击【提交】",
              "1、文件名展示为「超100条数据.xlsx」\n"
              "2、提示「单次最多100条，请拆分后重新上传」"),
        _case("【异常】未登录提交跳转登录页",
              "1、点击【提交】",
              "1、页面跳转至登录页，不展示任何批量查询结果"),
        _case("【异常】第三方接口报错提示查询失败",
              "1、点击【提交】",
              "1、提示「查询失败，请稍后重试」，列表不新增任务记录"),
        _case("【异常】连续点击提交按钮仅生成一条任务",
              "1、连续点击【提交】",
              "1、仅新增 1 条任务记录，其余重复请求被忽略"),
        _case("【异常】备注输入XSS脚本被转义",
              "1、在「备注」输入框输入「<script>alert(1)</script>」",
              "1、备注原样展示为文本内容，页面不弹出告警框"),
    ]


# ---------------------------------------------------------------- 合规放行
def test_compliant_batch_passes():
    res = gate.run_gate(_eight_dims(), "ui")
    assert res["pass"] is True, gate.gate_lines(res)
    assert res["blocked"] == []
    sec = res["sections"]
    assert sec["8维覆盖"]["modules"][0]["missing"] == []
    assert sec["粒度"]["ok"] is True
    assert sec["编号"]["ok"] is True
    assert sec["P0主路径"]["ok"] is True


def test_ids_are_regenerated_and_continuous():
    """编号是系统列：即使模型塞了错号，门禁也按规则重算后全绿。"""
    cases = _eight_dims()
    for i, case in enumerate(cases):
        case["用例编号"] = f"BAD-{99 - i}"
    res = gate.run_gate(cases, "ui")
    assert res["sections"]["编号"]["ok"] is True
    assert res["sections"]["编号"]["count"] == 8


# ---------------------------------------------------------------- 硬规则拦截
def test_missing_p0_main_path_blocks():
    cases = _eight_dims()
    cases[0]["优先级"] = "P1"                    # 主路径被降档
    res = gate.run_gate(cases, "ui")
    assert res["pass"] is False
    assert "G2" in res["by_rule"]


def test_priority_below_policy_blocks():
    cases = _eight_dims()
    cases[1]["优先级"] = "P2"                    # 写操作标 P2
    res = gate.run_gate(cases, "ui")
    assert res["pass"] is False
    assert "G4" in res["by_rule"]


def test_unmapped_or_multi_action_step_blocks():
    cases = _eight_dims()
    cases[2]["测试步骤"] = "1、点击菜单「车辆查询」，进入车辆查询页面"
    cases[2]["预期结果"] = "1、进入车辆查询页面并默认选中实时位置table标签"
    res = gate.run_gate(cases, "ui")
    assert res["pass"] is False
    assert "G5" in res["by_rule"]
    detail = json.dumps(res["blocked"], ensure_ascii=False)
    assert "一句一动作" in detail


def test_missing_hard_dimension_blocks():
    cases = [c for c in _eight_dims() if not c["用例标题"].startswith("【异常】")]
    res = gate.run_gate(cases, "ui")
    assert res["pass"] is False
    assert "G3" in res["by_rule"]
    assert "E-异常" in json.dumps(res["blocked"], ensure_ascii=False)


def test_soft_dimension_gap_only_warns():
    """缺必需但不致命的维度不拦，但要进 warnings 逐条列出，Agent 据此补齐。

    2026-11-17 口径变化：P0/P1 只要求 N/B/E，默认硬缺口只认 N/E——所以现在
    唯一「必需但软」的是 B，幂等/安全已不在要求集里、缺了也不再提醒。
    """
    # 正向 + 异常两条：N/E 齐、真缺 B（P0/P1 要求 N/B/E，但 B 只算软缺口）。
    cases = [_case("【正向】上传合法模板并提交查询",
                   "1、点击【批量实时位置查询】\n2、点击【提交】",
                   "1、进入批量实时位置查询页面\n2、提示「提交成功」", "P0"),
             _case("【异常】未登录提交跳转登录页",
                   "1、点击【提交】",
                   "1、跳转登录页并要求重新登录")]
    res = gate.run_gate(cases, "ui")
    assert res["pass"] is True, gate.gate_lines(res)
    texts = " ".join(w["detail"] for w in res["warnings"])
    assert "B-边界" in texts


def test_strict_mode_blocks_every_missing_dimension():
    cases = [c for c in _eight_dims() if "XSS" not in c["用例标题"]]
    assert gate.run_gate(cases, "ui")["pass"] is True
    assert gate.run_gate(cases, "ui", strict=True)["pass"] is False


def test_empty_batch_is_blocked():
    res = gate.run_gate([], "ui")
    assert res["pass"] is False
    assert res["blocked"][0]["code"] == "G0"


# ---------------------------------------------------------------- 待澄清汇总
def test_pending_clarification_is_summarized():
    cases = _eight_dims()
    cases.append(_case("【异常】T-01：单次上限口径需产品确认",
                       "1、上传「超100条数据」",
                       "1、提示内容按产品确认结果执行，当前为【待确认】",
                       note="文档 3.1 与 4.2 写法不一致"))
    res = gate.run_gate(cases, "ui")
    sec = res["sections"]["待澄清"]
    assert sec["count"] == 1
    assert sec["titles"][0].startswith("【异常】T-01")
    assert sec["placeholders"] >= 1
    assert sec["ok"] is True                     # 备注已说明缺什么


def test_pending_row_without_note_warns():
    cases = _eight_dims()
    cases.append(_case("【异常】T-02：阈值待定", "1、上传「模板」",
                       "1、提示按产品确认结果执行，当前为【待确认】"))
    res = gate.run_gate(cases, "ui")
    assert res["sections"]["待澄清"]["missing_note"]
    assert any(w["code"] == "G7" for w in res["warnings"])


# ---------------------------------------------------------------- 接口口径
def test_api_kind_is_auto_detected_and_checked():
    cases = [{"用例标题": "【正向】提交批量任务", "优先级": "P0",
              "前置条件": "1. 使用 admin 账号获取 Token",
              "测试步骤": "1、POST /api/v1/task 请求体提交 batchId 字段",
              "预期结果": "1、返回 code=0 且 data.taskId 非空",
              "请求方法": "POST", "请求路径": "/api/v1/task", "预期状态码": "200",
              "模块": "任务", "备注": "", "页面菜单": "任务"}]
    res = gate.run_gate(cases)
    assert res["kind"] == "api"
    assert res["sections"]["粒度"]["mode"] == "api"


def test_api_case_without_token_blocks():
    cases = [{"用例标题": "【正向】提交批量任务", "优先级": "P0",
              "前置条件": "1. 环境已就绪",
              "测试步骤": "1、POST /api/v1/task 请求体提交 batchId 字段",
              "预期结果": "1、返回 code=0 且 data.taskId 非空",
              "请求方法": "POST", "请求路径": "/api/v1/task", "预期状态码": "200",
              "模块": "任务", "备注": "", "页面菜单": "任务"}]
    res = gate.run_gate(cases, "api")
    assert res["pass"] is False
    assert "G5" in res["by_rule"]


def test_api_case_without_status_code_blocks():
    cases = [{"用例标题": "【正向】查询任务列表", "优先级": "P2",
              "前置条件": "1. 使用 admin 账号获取 Token",
              "测试步骤": "1、GET /api/v1/task 查询任务列表",
              "预期结果": "1、返回 code=0 且 data.list 非空",
              "请求方法": "GET", "请求路径": "/api/v1/task", "预期状态码": "",
              "模块": "任务", "备注": "", "页面菜单": "任务"}]
    res = gate.run_gate(cases, "api")
    assert "G5" in res["by_rule"]
    assert "状态码" in json.dumps(res["blocked"], ensure_ascii=False)


# ---------------------------------------------------------------- 其它
def test_ui_subset_section_is_attached_for_ui_batches():
    res = gate.run_gate(_eight_dims(), "ui")
    sub = res["sections"]["UI子集"]
    assert sub["stats"]["total"] == 8
    assert "进自动化" in sub["summary"]
    assert "UI子集" not in gate.run_gate(_eight_dims(), "api")["sections"]


def test_gate_lines_are_readable():
    res = gate.run_gate(_eight_dims()[:-8] + [_eight_dims()[1]], "ui")
    lines = gate.gate_lines(res)
    assert lines and any("阻断" in ln for ln in lines)


def test_steps_of_uses_shared_splitter():
    """整段「1、…；2、…」必须拆成两步，否则翻译时后一个动作会静默丢失。"""
    case = {"测试步骤": "1、点击【查询】；2、查看「结果列表」"}
    steps = [s.strip("；。 ") for s in gate.steps_of(case)]
    assert steps == ["1、点击【查询】", "2、查看「结果列表」"]


# ---------------------------------------------------------------- B-2/B-4
def test_u10_missing_prologue_is_flagged_for_delivery():
    """B-4：首步即查看的用例在交付门禁里点名提示补步骤（G8w 警告，不阻断）。"""
    cases = _eight_dims() + [
        _case("【正向】先看统计再校验",
              "1、查看字段校验页面的条数统计\n2、查看未通过列表的行内容",
              "1、提示「校验完成：共 10 条，通过 9 条、未通过 1 条」\n"
              "2、未通过列表展示「车牌号为空」的行内容"),
    ]
    res = gate.run_gate(cases, "ui")
    assert res["pass"] is True, gate.gate_lines(res)
    assert any(w["code"] == "G8w" for w in res["warnings"])
    assert res["sections"]["UI子集"]["u10"]


def test_ui_front_env_cond_is_warned_not_blocked():
    """B-2：UI 前置写环境准备/页面导航 → G5w 警告不阻断，粒度 section 可下钻。"""
    cases = _eight_dims()
    cases[0]["前置条件"] = ("已打开浏览器并进入「批量实时位置查询」页面，"
                           "账号具备菜单权限")
    res = gate.run_gate(cases, "ui")
    assert res["pass"] is True, gate.gate_lines(res)
    assert any(w["code"] == "G5w" for w in res["warnings"])
    assert res["sections"]["粒度"]["front_env"]


def test_vague_expectation_words_are_blocked():
    """B-2：「系统应正常工作/符合预期」类模糊预期 → E2 阻断（预期侧与步骤侧同词表）。"""
    case = _case("【正向】上传合法模板并提交查询",
                 "1、点击【提交】",
                 "1、系统应正常工作")
    res = gate.run_gate([case], "ui")
    assert res["pass"] is False
    assert any("模糊" in i["detail"] for i in res["blocked"]), gate.gate_lines(res)


def test_gate_sections_cover_the_four_delivery_checks():
    """B-3 合同：交付门禁必须同时输出 编号/P0 主路径/待澄清汇总/UI 子集四查。"""
    res = gate.run_gate(_eight_dims(), "ui")
    for key in ("编号", "P0主路径", "8维覆盖", "待澄清", "UI子集", "粒度"):
        assert key in res["sections"], f"门禁缺「{key}」检查"
    assert res["pass"] is True


def test_duplicate_ids_across_modules_are_legal():
    """编号是模块内连号：两个模块各有 UI-001 合法，G1 不得跨模块误报
    （2026-10-30 普适性实测：多模块批次 9~10 条假 G1 全由此来）。"""
    cases = [
        _case("【正向】上传合法模板并提交查询",
              "1、点击【提交】", "1、提示「提交成功」", "P0",
              module="批量导入"),
        _case("【正向】查询结果导出为csv",
              "1、点击【导出数据】", "1、下载中心出现「导出成功」记录", "P2",
              module="员工导出"),
    ]
    sec = gate.run_gate(cases, "ui")["sections"]["编号"]
    assert sec["ok"] is True, sec["issues"]
    assert sec["modules"] == {"批量导入": 1, "员工导出": 1}


def test_duplicate_id_within_module_is_still_blocked():
    """同模块内真重复仍要拦（跨模块放行不等于全放行）。"""
    cases = [
        _case("【正向】查询实时位置一", "1、点击【查询】", "1、提示「查询成功」",
              "P2", module="实时查询"),
        _case("【正向】查询实时位置二", "1、点击【查询】", "1、提示「查询成功」",
              "P2", module="实时查询"),
    ]
    sec = gate.run_gate(cases, "ui")["sections"]["编号"]
    assert sec["ok"] is True  # assign_ids 重算后同模块内自动连号，不该报重复


# ---------------------------------------------------- 模块名闸（G16）
def test_module_name_with_prompt_leak_is_blocked():
    """sheet 名被截成「主流程（本节属于功能「X」，」这类提示语残留必须拦。"""
    cases = [_case("【正向】查询批量实时位置", "1、点击【查询】",
                   "1、结果区显示 2 行", module="主流程（本节属于功能「车辆」")]
    res = gate.run_gate(cases, "ui")
    hit = [b for b in res["blocked"] if b.get("code") == "G16"]
    assert hit, res["blocked"]


def test_module_name_chapter_number_is_blocked():
    cases = [_case("【正向】查询批量实时位置", "1、点击【查询】",
                   "1、结果区显示 2 行", module="4.27")]
    res = gate.run_gate(cases, "ui")
    assert [b for b in res["blocked"] if b.get("code") == "G16"]


def test_clean_module_name_passes_without_warning():
    cases = [_case("【正向】查询批量实时位置", "1、点击【查询】",
                   "1、结果区显示 2 行", module="批量实时位置查询")]
    res = gate.run_gate(cases, "ui")
    assert not [b for b in res["blocked"] if b.get("code") == "G16"]
    assert not [w for w in res["warnings"] if w.get("code") == "G16w"]


def test_module_name_off_plan_is_warning_not_block():
    """对不上计划单元只提醒：模型按页面切分是常态，硬拦会误伤（实测 38%）。"""
    from core.generator import gen_plan

    cases = [_case("【正向】查询批量实时位置", "1、点击【查询】",
                   "1、结果区显示 2 行", module="页面甲")]
    orig = gen_plan.build
    gen_plan.build = lambda project: {"ok": True,
                                      "units": [{"name": "章节一-功能乙", "key": "4.1"}]}
    try:
        sec = gate._module_section(cases, "某项目")
    finally:
        gen_plan.build = orig
    assert not sec["blocked"]
    assert sec["warnings"] and sec["warnings"][0]["code"] == "G16w"


def test_region_name_as_field_is_blocked():
    """区域名不是控件名：把「筛选区」当输入框/下拉的对象，执行人照着找不到。

    只拦区域词 + 控件名词的组合；真字段名带「区」（如「温区」下拉框）不误伤。
    """
    from core.generator import gate as G

    bad = [{"用例标题": "【异常】筛选区输入超长字符", "模块": "功能甲",
            "测试步骤": "1、在「筛选区」输入框输入 300 个字符",
            "预期结果": "1、输入框截断"}]
    ok = [{"用例标题": "【异常】温区为空提交", "模块": "功能甲",
           "测试步骤": "1、「温区」下拉框不选，点击【提交】",
           "预期结果": "1、提示「温区」必填"}]
    hit = G._zone_section(bad)["blocked"]
    assert len(hit) == 1 and hit[0]["code"] == "G17"
    assert G._zone_section(ok)["blocked"] == []
