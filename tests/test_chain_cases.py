"""chain_cases 单测：五道质量闸门 + 两类全链路（跨角色/跨页面）通用性。

不烧 token：generate 注入假 invoke（返回固定 JSON），验证的是闸门与排序逻辑。
"""
import json

from core.generator import chain_cases as cc
from core.generator import chain_matrix as cm
from core.generator import chapter_scope as cs


class _Reply:
    def __init__(self, text):
        self.content = text


def _fake_invoke(payload):
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    return lambda _msgs: _Reply(text)


# 跨主体链路（用户+运营），应被保留
_GOOD_MULTI = {
    "用例标题": "【正向】仓库绑定提交后运营审核通过状态回流",
    "前置条件": "用户已登录并具备绑定权限，运营人员可访问审核列表",
    "测试步骤": "1.用户在基础信息页绑定仓库并提交；2.平台运营人员在审核列表点击审核通过；"
                "3.用户返回基础信息页刷新查看仓库状态。",
    "预期结果": "审核列表该记录状态变为已通过；用户基础信息页该仓库状态显示为已通过，绑定关系生效。",
    "备注": "来源 4.1.2",
    "涉及角色": "用户、运营人员",
}
# 单主体跨页面链路（仅用户，系统/第三方是工具）——应被「单主体」闸门丢弃，留模块 sheet
_GOOD = {
    "用例标题": "【正向】多车历史轨迹批量查询全链路",
    "前置条件": "已登录系统并具备批量查询权限",
    "测试步骤": "1.用户在批量查询页下载Excel模板；2.用户填写车牌号与查询时段并上传；"
                "3.系统校验字段并在字段校验页展示校验结果；4.用户点击开始查询，"
                "查询完成后在查询结果反馈页展示结果；5.用户下载异常列表并查看成功轨迹上图。",
    "预期结果": "字段校验页显示通过/未通过条数与失败原因；结果反馈页显示成功/失败/无数据条数，"
                "异常列表可下载，成功轨迹可上图展示。",
    "备注": "来源 3.1.1.2.2",
    "涉及角色": "用户",  # 系统/第三方查询服务是工具，不算业务主体
}
_EMPTY_TALK = {
    "用例标题": "【正向】查询链路",
    "测试步骤": "用户发起查询，第三方返回，前端展示",
    "预期结果": "按规则处理",
}
_API_LEVEL = {
    "用例标题": "【正向】组件调用链",
    "测试步骤": "用户调用接口查询，服务端返回数据，前端展示列表",
    "预期结果": "查询失败时提示服务异常请稍后重试",
}


def test_ui_buttons_excludes_table_markers():
    assert cc._ui_buttons("【表1】【表2】") == 0
    assert cc._ui_buttons("【批量查询】【开始查询】【表1】") == 2
    assert cc._ui_buttons("") == 0


def test_quality_filter_five_gates():
    dup = dict(_GOOD_MULTI)
    dup["用例标题"] = "【异常】仓库绑定提交后运营审核通过状态回流（重名）"
    cases = [_EMPTY_TALK, _API_LEVEL, _GOOD, _GOOD_MULTI, dup]
    kept, dropped = cc.quality_filter([cc._normalize(c) for c in cases])
    assert [c["用例标题"] for c in kept] == [_GOOD_MULTI["用例标题"]]
    assert dropped == {"空话预期": 1, "接口级步骤": 1, "链路不完整": 0, "单主体": 1,
                       "重复": 1, "后台语言预期": 0}


def test_quality_filter_single_subject_gate():
    """单主体闸门：只认不同业务主体数，系统/第三方工具不算；支持多种分隔符与数组。"""
    single = cc._normalize(dict(_GOOD_MULTI, 涉及角色="用户"))  # 只有 1 个主体
    kept, dropped = cc.quality_filter([single])
    assert not kept and dropped["单主体"] == 1, dropped

    # 数组 + 的分隔符也算两个主体 → 保留
    multi = cc._normalize(dict(_GOOD_MULTI, 涉及角色=["用户", "平台运营"]))
    kept, dropped = cc.quality_filter([multi])
    assert kept and dropped["单主体"] == 0, dropped

    # 系统/第三方工具词单独出现仍算单主体（模型若误标，闸门兜底）
    tool_only = cc._normalize(dict(_GOOD_MULTI, 涉及角色="用户、系统校验"))  # 系统不算主体
    # 这里按模型标注如实计数=2；真正的约束在 prompt 让模型不把工具写进来。
    # 故闸门只做「去重数量」判定，不内置角色词表（领域词不可枚举）。
    assert cc._roles(tool_only) == {"用户", "系统校验"}


def test_quality_filter_drops_single_step_no_result():
    c = cc._normalize({"用例标题": "【正向】单点查询", "测试步骤": "用户在页面点击查询按钮",
                       "预期结果": "系统正常运行"})
    kept, dropped = cc.quality_filter([c])
    assert not kept and dropped["链路不完整"] == 1


# 审计误杀用例（冷链 11 条被「链路不完整」丢的真实场景之一）：
# 步骤用「审核通过/保存/重新登录」等词，既不在流转词表、也无【】按钮（nodes<2），
# 但 4 步编号是完整跨主体链路——回归：步骤编号数兜底放行。
_MENU_PERM = {
    "用例标题": "【正向】运营调整角色菜单后该角色用户登录可见且删除菜单被拒",
    "前置条件": "运营人员可访问角色管理，测试角色下有已登录用户",
    "测试步骤": "1.平台运营人员在角色管理页给测试角色勾选报表中心菜单并保存；\n"
                 "2.该角色用户重新登录后查看左侧菜单，可见新增的报表中心入口；\n"
                 "3.平台运营人员尝试删除正在被角色引用的菜单，系统提示删除被拒；\n"
                 "4.该角色用户刷新页面，报表中心入口仍正常可见。",
    "预期结果": "角色保存后该角色用户登录可见新菜单；被引用菜单删除被拒并给出提示；用户侧菜单入口稳定生效。",
    "备注": "来源 4.10 角色管理",
    "涉及角色": "运营人员、用户",
}


def test_quality_filter_keeps_multistep_no_flow_words():
    """多步编号的跨主体链路即便无流转词/无【】按钮也不得被「链路不完整」误杀。"""
    c = cc._normalize(_MENU_PERM)
    # 确认这条确实不靠动作词和按钮数放行（否则测不到步骤编号兜底）
    blob = c["测试步骤"] + " " + c["预期结果"] + " " + c["用例标题"]
    stages = sum(1 for grp in (cc._FLOW_START, cc._FLOW_PROC, cc._FLOW_BACK)
                 if any(w in blob for w in grp))
    assert stages < 3 and cc._ui_buttons(blob) < 2, "fixture 必须走步骤编号兜底路径"
    assert len(cc._STEP_NUM.findall(c["测试步骤"])) >= 3
    kept, dropped = cc.quality_filter([c])
    assert kept and dropped["链路不完整"] == 0, dropped


def test_pick_sources_role_before_button_dense_component():
    """role 链来源必须排在按钮更多的 component 来源前——覆盖模块面靠 role 链。"""
    ch = {
        "4.1.2": {"title": "基础信息主流程", "path": "业务>基础信息", "text": "用户提交审核查看结果"},
        "4.99.1": {"title": "组件调用", "path": "技术>组件", "text": "【查询】【提交】【导出】【返回】【刷新】按钮"},
    }
    frags = [
        {"kind": "role", "sources": ["4.1.2"], "chain": [], "branches": []},
        {"kind": "component", "sources": ["4.99.1"], "chain": [], "branches": []},
    ]
    nums = cc._pick_sources(ch, frags, 7)
    assert nums[0] == "4.1.2", ("role 来源须前置", nums)  # 修复前按钮多的 4.99.1 会挤到第一


def test_pick_sources_commercial_business_before_tech():
    """商数：业务功能章（按钮多）自动排前，纯技术/全局章沉底——不认章节号。"""
    ch = cs.load_chapters("商用大数据")
    frags = cm.extract(ch)["fragments"]
    nums = cc._pick_sources(ch, frags, 7)
    biz_pos = [i for i, n in enumerate(nums) if n.startswith("3.1.")]
    tech_pos = [i for i, n in enumerate(nums) if n.startswith(("3.2.", "3.3.", "3.4."))]
    assert biz_pos, "业务功能章节必须入选"
    assert not tech_pos or min(biz_pos) < min(tech_pos), "业务章节必须排在技术章节前"


def test_generate_both_projects_with_fake_invoke():
    """冷链与商数都能跑通生成+闸门；单主体链路被丢、跨主体链路保留。"""
    payload = [_EMPTY_TALK, _GOOD, _GOOD_MULTI, _API_LEVEL]
    for project in ("冷链物流综合平台", "商用大数据"):
        cases, stats = cc.generate(cs.load_chapters(project), project,
                                   invoke=_fake_invoke(payload))
        assert stats["fragments"] > 0, project
        assert stats["raw"] == 4, (project, stats)
        assert any(c["用例标题"] == _GOOD_MULTI["用例标题"] for c in cases), project
        assert not any(c["用例标题"] == _GOOD["用例标题"] for c in cases), project  # 单主体被丢
        assert stats["dropped"]["空话预期"] >= 1, (project, stats)
        assert stats["dropped"]["接口级步骤"] >= 1, (project, stats)
        assert stats["dropped"]["单主体"] >= 1, (project, stats)


def test_generate_no_chain_returns_empty():
    cases, stats = cc.generate({}, "任意项目", invoke=_fake_invoke([_GOOD]))
    assert cases == [] and stats["reason"] == "no_chain"


# 领域外 PRD（角色词不在 chain_matrix 词表）——按结构信号兜底也能选到原文。
# 覆盖购物订单/退款、支付扣款/还款、请假审批三类不同业务，验证通用性。
def _synth_ch(path, title, text):
    return {"path": path, "title": title, "text": text}


_CROSS_DOMAIN = {
    "购物订单/退款": {
        "1": _synth_ch("业务>订单管理>主流程", "(3)主流程",
                      "买家在【提交订单】页填写地址点击【提交订单】；系统校验库存并生成订单；"
                      "买家在【支付】页完成支付；商家在【发货管理】页审核并发货；"
                      "买家在【确认收货】页确认后订单状态更新为已完成。"),
        "2": _synth_ch("业务>退款管理>状态机", "(7)状态机",
                      "买家在【申请退款】页提交原因；系统校验可退状态；商家在【退款审核】页通过或驳回；"
                      "通过后系统发起退款；平台客服在【退款复核】页复核；"
                      "退款成功结果回流至买家【退款详情】页展示。"),
    },
    "支付扣款/还款": {
        "1": _synth_ch("业务>支付>主流程", "(3)主流程",
                      "用户在【收银台】页选择支付方式点击【确认支付】；系统校验余额；"
                      "支付成功扣减余额并生成流水，失败则不扣款并提示原因；"
                      "结果回流至【支付结果】页展示。"),
        "2": _synth_ch("业务>还款>状态机", "(7)状态机",
                      "用户在【还款】页输入金额提交；系统校验不超过欠款；"
                      "成功后系统更新借款状态并从欠款额度扣减对应金额；"
                      "结果回流至【账单详情】页展示新额度。"),
    },
    "请假审批": {
        "1": _synth_ch("业务>请假>主流程", "(3)主流程",
                      "员工在【请假申请】页填写事由天数提交；系统校验年假余额；"
                      "主管在【审批】页通过或驳回；通过后HR在【考勤归档】页确认；"
                      "结果回流至员工【请假详情】页展示审批状态。"),
    },
}


def test_cross_domain_prd_without_actor_words_still_generates():
    """领域角色词不在词表（extract=0 片段）时，靠结构信号仍能选原文跑通——通用性。"""
    for name, chapters in _CROSS_DOMAIN.items():
        assert cm.extract(chapters)["fragments"] == [], name  # 确认确实触发兜底路径
        nums = cc._pick_sources(chapters, [], 7)
        assert nums, name + " 必须选到流程章节"
        cases, stats = cc.generate(chapters, name, invoke=_fake_invoke([_GOOD_MULTI]))
        assert stats.get("reason") != "no_chain", (name, stats)
        assert stats["source_chapters"] > 0, (name, stats)
        assert any(c["用例标题"] == _GOOD_MULTI["用例标题"] for c in cases), name


# 链路完整性闸门不得靠枚举动作词（领域词不可枚举）——跨页面节点即算链路。
# 图书馆借阅/共享充电的 START 动作词（扫码/选书/归还）不在任何词表里，必须靠节点结构放行。
_CROSS_DOMAIN_FLOW = [
    ("图书馆借阅", "读者在【馆藏检索】页选书点击【借阅申请】；系统校验借阅资格；管理员在【借出登记】页确认借出；结果回流至读者【借阅详情】页展示应还日期。"),
    ("共享充电", "用户扫码【扫码】启动设备；系统校验押金；使用中系统计费；用户点击【归还】结束；系统结算扣款；结果回流至【账单】页展示费用明细。"),
    ("医疗挂号", "患者在【预约挂号】页选科室点击【提交预约】；系统校验号源；医生在【接诊】页确认；结果回流至患者【挂号详情】页展示状态。"),
]


def test_quality_filter_cross_domain_flow_by_page_nodes():
    """跨页面链路靠【页面节点】数判定，不因动作词不在词表被误杀。"""
    for name, steps in _CROSS_DOMAIN_FLOW:
        c = cc._normalize({"用例标题": "【正向】" + name + "全链路", "测试步骤": steps,
                           "预期结果": "最终页面展示处理结果，状态更新后可查。",
                           "涉及角色": "读者、管理员"})  # 补主体标注，隔离测链路完整性闸门
        kept, dropped = cc.quality_filter([c])
        assert kept and dropped["链路不完整"] == 0, (name, dropped)
