# -*- coding: utf-8 -*-
"""用例成立性判据（case_validity）单测。

背景：平台 8 维审计只查句子质量，46 条「步骤：核对呈现内容；预期：<需求说明栏
原文>」的伪用例全量过闸。本模块给布尔结论（成立/不成立），判据必须满足：
人工基线 78 条零误报、平台旧稿 57~65% 命中。这里的用例固化两侧的代表性样本。
"""
from core.generator.case_validity import (
    _strip_enum,
    judge,
    judge_batch,
)


def _case(**kw) -> dict:
    base = {
        "用例编号": "UI-001",
        "用例标题": "【正向】默认条件查询",
        "前置条件": "1. 账号：user_001（查询权限）\n2. 数据：至少 1 个有轨迹的车辆\n3. 环境：1022 发版环境\n4. 入口：车辆查询菜单",
        "测试步骤": "1、输入车牌「云F03786D」\n2、点击【查询】",
        "预期结果": "1、条件区显示所填车牌号\n2、结果区显示 1 条记录，页面无报错提示",
        "优先级": "P0",
        "备注": "改动 2-(1)",
        "页面菜单": "车辆查询",
    }
    base.update(kw)
    return base


# ------------------------------------------------------------ 单规则
def test_v1_steps_expected_count_mismatch():
    c = _case(预期结果="1、条件区显示所填车牌号")
    assert "V1" in judge(c)


def test_v2_step_without_action():
    c = _case(测试步骤="1、车牌号为合法值\n2、点击【查询】")
    assert "V2" in judge(c)


def test_v2_clear_is_an_action():
    """「清空输入框」是可执行动作（点控件自带清空图标），不算缺 HOW。"""
    c = _case(测试步骤="1、清空「车牌号」\n2、点击【查询】")
    assert "V2" not in judge(c)


def test_v3_expectation_without_landing_point():
    c = _case(预期结果="1、车牌号处理完毕")
    assert "V3" in judge(c)


def test_v3_icon_movement_is_landing():
    """「图标沿轨迹移动」「指针停在中段」是眼睛能核的行为，不算无落点。"""
    c = _case(预期结果="1、车辆图标位于轨迹起点并沿轨迹移动\n2、车辆图标停在轨迹中点")
    assert "V3" not in judge(c)


def test_v4_undecidable_or():
    c = _case(预期结果="1、被引导至登录页或返回未授权提示")
    assert "V4" in judge(c)


def test_v6_condition_as_step():
    c = _case(测试步骤="1、若列表为空则结束\n2、查看结果")
    assert "V6" in judge(c)


def test_wait_step_is_valid_action():
    """「等待任务处理完成」是异步测试里真实要做的步骤，既非缺动作也非条件当操作。"""
    c = _case(测试步骤="1、提交导出任务\n2、等待任务处理完成\n3、查看下载结果")
    assert "V2" not in judge(c)
    assert "V6" not in judge(c)


def test_v3_accepted_and_validated_is_landing():
    c = _case(预期结果="1、数据被受理并开始校验，未直接抛出系统错误")
    assert "V3" not in judge(c)


def test_v3_sorted_descending_is_landing():
    c = _case(预期结果="1、列表按创建时间降序排列，最新任务在最上面")
    assert "V3" not in judge(c)


def test_v3_generated_file_is_landing():
    c = _case(预期结果="1、只生成一份 csv 文件，不生成停留数据文件")
    assert "V3" not in judge(c)


def test_v3_incomplete_becomes_still_flagged():
    """「记录状态变为」后面没写目标状态 = 真空洞断言，仍必须被 V3 抓住。"""
    c = _case(预期结果="1、记录状态变为")
    assert "V3" in judge(c)


def test_v10_dangling_assertion_flagged():
    """悬空断言（变更动词收尾无目标态）必须被 V10 精确标出，与 E5 同尺子。"""
    c = _case(预期结果="1、记录状态变为")
    assert "V10" in judge(c)
    c2 = _case(预期结果="1、类型变更为")
    assert "V10" in judge(c2)
    # 与质量闸口径一致：E5 也认同一处
    from core.generator.quality_check import check_case as _qc
    assert "E5" in _qc(c)


def test_v10_dangling_with_target_not_flagged():
    """补上目标态后不再是悬空断言，V10 不得误报。"""
    c = _case(预期结果="1、记录状态变为「已归还」")
    assert "V10" not in judge(c)
    c2 = _case(预期结果="1、页面跳转至登录页")
    assert "V10" not in judge(c2)
    # 「行为/人为」以「为」收尾但属合法词，不得被当成悬空
    c3 = _case(预期结果="1、系统记录用户操作行为")
    assert "V10" not in judge(c3)



def test_v7_precondition_missing_elements():
    c = _case(前置条件="已登录系统")
    assert "V7" in judge(c)


def test_v8_duplicate_title():
    a = _case()
    b = _case(用例编号="UI-002")
    res = judge_batch([a, b])
    ids = {d["id"]: d["rules"] for d in res["details"]}
    assert "V8" in ids["UI-001"] and "V8" in ids["UI-002"]


# ------------------------------------------------------------ V9 抄本判定
def test_v9_flags_paragraph_copy():
    req = "功能说明：车牌颜色：蓝色/黄色/黄绿色；其余均为错误车牌颜色，系统给出校验提示"
    c = _case(预期结果="1、车牌颜色页面上应看到：车牌颜色：蓝色/黄色/黄绿色；其余均为错误车牌颜色")
    assert "V9" in judge(c, req)


def test_v9_allows_quoted_texts():
    """需求明写的提示文案用「」按原文引用，是合法预期。"""
    req = "校验提示：请输入车牌号"
    c = _case(预期结果="1、页面提示「请输入车牌号」")
    assert "V9" not in judge(c, req)


def test_v9_allows_field_checklist():
    """清单式断言（字段罗列）剥掉枚举项后只剩骨架，不算抄本。"""
    req = "内容区显示车辆最后定位（经纬度）、当前位置、速度、方向、在线状态、定位时间"
    c = _case(预期结果="1、内容区显示车辆最后定位（经纬度）、当前位置、速度、方向、在线状态、定位时间")
    assert "V9" not in judge(c, req)


def test_v9_allows_single_behavior_sentence():
    """单句行为描述照需求写进预期是合法做法；整段搬运才是抄本。"""
    req = "拖动时间轴时显示当前拖动的日期时间节点"
    c = _case(预期结果="1、拖动时显示当前拖动的日期时间节点")
    assert "V9" not in judge(c, req)


def test_strip_enum_collapses_short_items():
    assert _strip_enum("显示甲、乙、丙、丁") == "显示甲、"
    assert _strip_enum("显示甲，这句话很长不算枚举项") == "显示甲，这句话很长不算枚举项"


# ------------------------------------------------------------ 整批
def test_judge_batch_summary_counts():
    good = _case()
    bad = _case(用例编号="UI-002", 用例标题="【正向】修改条件后查询",
                测试步骤="1、车牌号为合法值")
    res = judge_batch([good, bad])
    assert res["total"] == 2 and res["invalid"] == 1
    assert res["by_rule"].get("V2") == 1


def test_valid_case_passes_all_rules():
    assert judge(_case()) == []


# ------------------------------------------------------------ 接入自检页
def test_selfcheck_rows_report_validity():
    """交付自检页必须给成立性结论：无效用例要能看到规则码与样例。"""
    from core.agents.case_agent import sheets
    bad = _case(用例标题="【正向】坏例",
                测试步骤="1、车牌号为合法值",
                预期结果="1、条件区显示所填车牌号\n2、页面无报错提示")
    rows = dict(sheets.selfcheck_rows({"M": [bad]}, [bad]))
    assert "成立性核对（V1-V10）" in rows
    assert "成立 0/1" in rows["成立性核对（V1-V10）"] or "V2" in str(rows)


def test_selfcheck_rows_validity_all_pass():
    from core.agents.case_agent import sheets
    good = _case()
    rows = dict(sheets.selfcheck_rows({"M": [good]}, [good]))
    assert "四问全部通过" in rows["成立性核对（V1-V10）"]


def test_v11_只有访问URL的用例不成立():
    """UI-510/534 形态：1 步、只有「访问 URL」、1 条预期，V1/V2 全放行。"""
    c = _case(**{
        "测试步骤": "1、访问「https://zsl-dev.example.com/operationmanagement/coldchain/goodsCategory」",
        "预期结果": "1、页面显示「商品分类」列表页",
    })
    assert "V11" in judge(c)


def test_v11_URL写在前置不算违规():
    """把入口 URL 挪进前置、步骤里真点，是合法形态。"""
    c = _case(**{
        "前置条件": "1. 账号：运营（权限）\n2. 数据：已配置 1 个分类\n"
                    "3. 环境：测试环境 Chrome\n4. 入口：https://zsl-dev.example.com/x",
        "测试步骤": "1、点击【新增】\n2、输入名称「冷链分类A」",
        "预期结果": "1、弹出「新增分类」弹窗\n2、输入框显示「冷链分类A」",
    })
    assert "V11" not in judge(c)


def test_v11_URL步骤后再操作不算违规():
    c = _case(**{
        "测试步骤": "1、访问「https://zsl-dev.example.com/x」\n2、点击【查询】",
        "预期结果": "1、进入「商品分类」页\n2、列表显示 1 条记录",
    })
    assert "V11" not in judge(c)


def test_V8_跨模块同名幂等用例不算重复覆盖():
    """同一句"连续两次点击只生效一次"在企业管理、操作日志上各测一遍，测的是两个页面对象。"""
    from core.generator.case_validity import _key
    a = {"模块": "企业管理", "用例标题": "【异常】幂等-连续两次点击【导出】只生效一次"}
    b = {"模块": "操作日志", "用例标题": "【异常】幂等-连续两次点击【导出】只生效一次"}
    c = {"模块": "企业管理", "用例标题": "【异常】幂等-连续两次点击【导出】只生效一次"}
    assert _key(a) != _key(b)
    assert _key(a) == _key(c)


def test_V9_引号内的产品原文不算照抄需求():
    """预期里必须按原文引用产品提示文案；引号内的字是需求给的，不能算"抄说明栏"。"""
    from core.generator.case_validity import judge
    req = "行内点击停用并确认后，该部门及其全部子部门显示为停用，确认文案提示停用后该部门及其下级部门一并停用且无法进入冷链平台"
    case = {"测试步骤": "1、点击「停用」并确认。",
            "预期结果": "1、确认框文案为\"停用后该部门及其下级部门一并停用且无法进入冷链平台\"，该行状态为停用"}
    assert "V9" not in judge(case, req)


def test_v12_预期自相矛盾_有既有记录又断言0条():
    """V12：同一份预期既断言列表有既有记录、又断言列表 0 条，且步骤无移除动作。

    判例来源：2026-12-10 利用率验证 UI-020（前置「已有绑定车辆」，预期「列表显示 0 条」）。
    全库标定 25081 条 0 误报。
    """
    c = _case(预期结果="1、车辆列表展示已绑定车辆\n2、列表显示 0 条记录并展示空态提示")
    assert "V12" in judge(c)


def test_v12_先有后无的列表变化不判():
    """移除类步骤让「先有后无」合法：删除/解绑后列表变 0 条不是矛盾。"""
    c = _case(测试步骤="1、点击该行【删除】并确认",
              预期结果="1、列表展示 1 条记录\n2、列表显示 0 条")
    assert "V12" not in judge(c)


def test_v12_只有单侧断言不判():
    """只有 0 条、或只有既有记录，都不构成自相矛盾。"""
    assert "V12" not in judge(_case(预期结果="1、列表显示 0 条记录"))
    assert "V12" not in judge(_case(预期结果="1、列表展示已绑定车辆"))


# ------------------------------------------------------------------ Round3 PRD 字段守卫
from datetime import date, timedelta

_REQ_FIELDS = """| 字段名 | 类型 | 必填 | 长度/范围 | 默认值 | 校验规则 | 说明 |
|---|---|---|---|---|---|---|
| 授权类型 | 枚举 | 是 | 轨迹授权/整车授权 | 轨迹授权 | 二选一 | 轨迹授权=授权查询某段轨迹；整车授权=授权查询任意轨迹和定位 |
| 车牌号 | 多选 | 是 | 模糊搜索已绑定车辆，可多选 | — | 每车生成一条授权 | — |
| 轨迹时间范围 | 日期时间 | 轨迹授权必填 | 开始≥当前-6个日历月；跨度≤168小时 | — | 结束晚于开始；整车授权不填 | — |
| 是否授权温度数据 | 是/否 | 是 | 是/否 | 否 | 为否时不得展示授权温度数据 | — |
| 授权对象类型 | 枚举 | 是 | 个人/企业/政务机构/事业单位/个体工商户/农民专业合作社/其他 | 企业 | 二选一 | — |
| 被授权对象 | 单选 | 是 | 按关键字搜索社会主体 | — | 排除当前主体 | — |
| 提醒用户 | 多选 | 是 | 所选被授权主体的启用用户 | — | 至少选择1位有效用户 | — |
| 授权开始时间 | 日期时间 | 是 | — | 当前时间，不可修改 | — | — |
| 授权截止时间 | 日期时间 | 否 | 晚于开始时间 | — | 可留空表示永久；快捷效期3/7/30/90天自动带出 | — |
| 授权状态 | 枚举 | 系统 | 生效中/已失效/已解除/待生效 | 生效中 | 按效期、解除及来源绑定有效性确定 | — |
"""


def _future_case(title="【正向】新增授权", steps=None, expects=None, pre=None):
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    base = [
        "选择「授权类型」为轨迹授权",
        "选择「车牌号」为车辆A",
        "输入「轨迹时间范围」为%s 至 %s" % (tomorrow, (date.today() + timedelta(days=2)).isoformat()),
        "选择「是否授权温度数据」为是",
        "选择「授权对象类型」为企业",
        "选择「被授权对象」为企业A",
        "选择「提醒用户」为用户A",
        "输入「授权开始时间」为%s" % tomorrow,
    ]
    return {"用例标题": title, "前置条件": pre or "前置条件：已登录具备授权操作权限的账号，已选择有效车辆",
            "测试步骤": "；".join(steps if steps is not None else base),
            "预期结果": expects or "保存成功，授权状态显示为「生效中」"}


def test_invalid_enum_value_blocks_ready():
    from core.generator.case_validity import judge
    c = _future_case(steps=[
        "选择「授权类型」为轨迹授权", "选择「车牌号」为车辆A",
        "输入「轨迹时间范围」为%s 至 %s" % ((date.today() + timedelta(days=1)).isoformat(),
                                        (date.today() + timedelta(days=2)).isoformat()),
        "选择「是否授权温度数据」为是", "选择「授权对象类型」为社会主体",
        "选择「被授权对象」为企业A", "选择「提醒用户」为用户A",
        "输入「授权开始时间」为%s" % (date.today() + timedelta(days=1)).isoformat(),
    ])
    assert "V16" in judge(c, _REQ_FIELDS)


def test_success_case_missing_required_field_blocks_ready():
    from core.generator.case_validity import judge
    c = _future_case(steps=[
        "选择「授权类型」为轨迹授权", "选择「车牌号」为车辆A",
        "输入「轨迹时间范围」为%s 至 %s" % ((date.today() + timedelta(days=1)).isoformat(),
                                        (date.today() + timedelta(days=2)).isoformat()),
        "选择「是否授权温度数据」为是", "选择「授权对象类型」为企业",
        "输入「授权开始时间」为%s" % (date.today() + timedelta(days=1)).isoformat(),
    ])
    assert "V15" in judge(c, _REQ_FIELDS)


def test_expired_date_success_case_blocks_ready():
    from core.generator.case_validity import judge
    c = _future_case(steps=[
        "选择「授权类型」为轨迹授权", "选择「车牌号」为车辆A",
        "输入「轨迹时间范围」为2020-01-01 至 2020-01-02",
        "选择「是否授权温度数据」为是", "选择「授权对象类型」为企业",
        "选择「被授权对象」为企业A", "选择「提醒用户」为用户A",
        "输入「授权开始时间」为2020-01-01",
    ])
    assert "V15" in judge(c, _REQ_FIELDS)


def test_state_precondition_conflict_blocks_ready():
    from core.generator.case_validity import judge
    c = {"用例标题": "【正向】查询已失效授权", "前置条件": "授权状态为已失效，前置数据已准备",
         "测试步骤": "点击【查询】", "预期结果": "授权状态显示为「生效中」"}
    assert "V15" in judge(c, _REQ_FIELDS)


def test_enum_field_rejects_free_text_operation():
    from core.generator.case_validity import judge
    c = _future_case(steps=[
        "在「授权对象类型」输入框输入「社会主体」",
    ])
    assert "V16" in judge(c, _REQ_FIELDS)
    c2 = _future_case(steps=[
        "清空「授权类型」",
    ])
    assert "V16" in judge(c2, _REQ_FIELDS)


def test_unknown_control_name_blocks_ready():
    from core.generator.case_validity import judge
    c = _future_case(steps=[
        "在「授权列表/页签数量查询输入框」输入「abc」",
    ], expects="查询成功，页面展示查询结果")
    assert "V16" in judge(c, _REQ_FIELDS)
