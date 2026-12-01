"""B-1 口径统一：两条用例生成路径（case_agent LangGraph / case_generator 直连）
必须携带同一份 8 维覆盖矩阵与优先级口径，否则换一条路径生成就绕过覆盖约束。

- 路径① core/agents/case_agent/prompt.py（Agent 主链）
- 路径② core/generator/case_generator.py（web/app2 主链 + Agent 兜底）

2026-11-01 起路径①的正文拆到 prompt_sections.py，所以断言改为读渲染后的
系统提示词——比读某个源文件更贴近「模型实际收到什么」，也不会因为再拆文件而误报。
"""

from core.generator.case_generator import build_prompt

# 两条路径共用的口径锚点（与 dimensions.REQUIRED_BY_PRIORITY 一致）。
# 2026-11-17：路径②（case_generator 直连）跟上路径①的上界口径——「P0 八维全覆盖」
# 是 3876 条的直接来源，两条链路必须同时不许再出现它，否则换个入口就绕过上界。
_ANCHORS = ("矩阵是评审尺子", "每模块每类 ≤2 条", "N/B/E", "写操作禁止标 P2",
            "不要求八维全铺")
# 只许消失、不能回来的旧口径（八维全铺 / P0 要求 T·D·I·S）。
_DEAD = ("八维全覆盖", "N/B/T/E/A/D/I/S")


def test_case_agent_prompt_carries_dim_policy():
    """路径①：Agent 提示词带维度编码、优先级与生成上界口径。"""
    from core.agents.case_agent.prompt import SYSTEM_PROMPT
    for a in _ANCHORS:
        assert a in SYSTEM_PROMPT, f"case_agent 系统提示词缺口径「{a}」"
    for a in _DEAD:
        assert a not in SYSTEM_PROMPT, f"case_agent 提示词又出现旧口径「{a}」"


def test_case_generator_prompt_carries_dim_policy():
    """路径②：直连生成链的系统提示词同样带 8 维编码与优先级口径。"""
    system, _ = build_prompt(
        ".Options", "车辆查询支持按车牌查询实时位置。",
        related=[], recalled=[], columns=["用例标题"], enum_constraints={})
    for a in _ANCHORS:
        assert a in system, f"case_generator 系统提示词缺口径「{a}」"
    for a in _DEAD:
        assert a not in system, f"case_generator 提示词又出现旧口径「{a}」"


def test_two_paths_share_one_policy_wording():
    """两条链路的档位口径必须逐字同源：改一处必须改到真源，不是各写一份。"""
    from core.agents.case_agent.prompt import SYSTEM_PROMPT
    from core.generator import dimensions as dim
    system, _ = build_prompt(
        ".甲", "需求", related=[], recalled=[], columns=["用例标题"], enum_constraints={})
    for line in ("不要求八维全铺", "矩阵是评审尺子"):
        assert line in SYSTEM_PROMPT and line in system, line
    # 口径值本身只在 dimensions 里定义一次，提示词只引用不复述。
    # 2026-11-17：P0 也跟着改成 N/B/E——真源、两处提示词、门禁必须是同一个值。
    assert dim.required_dims("P0") == ("N", "B", "E")
    assert dim.required_dims("P1") == ("N", "B", "E")
    assert dim.required_dims("P2") == ("N", "B")


# ---- 检查点三问：两条链路都要带，才不会换入口就绕过 V3.2 写作纪律
def test_two_paths_carry_three_question_selfcheck():
    from core.agents.case_agent.prompt import SYSTEM_PROMPT
    system, _ = build_prompt(
        ".甲", "需求", related=[], recalled=[], columns=["用例标题"], enum_constraints={})
    for anchor in ("三问", "换执行人能照做"):
        assert anchor in SYSTEM_PROMPT, f"Agent 提示词缺三问锚点「{anchor}」"
        assert anchor in system, f"直连提示词缺三问锚点「{anchor}」"


# ---- 设计方法：两条链路同一份（内容真源在 core/generator/design_methods）
# 紧凑行格式（`- 方法｜触发条件 → 产出`）：表格版光表头就多占 300 字符，而这段常驻。
_METHOD_ANCHORS = ("- 等价类｜", "- 边界值｜", "- 决策表｜", "- 状态转换｜",
                   "- 正交｜", "- 场景法｜", "- 错误推测｜",
                   "必做边界值", "必做决策表", "必做状态转换")


def test_case_agent_prompt_carries_design_methods():
    """路径①：8 维矩阵之后紧跟「设计方法选择」，七种方法与三条硬纪律都在。"""
    from core.agents.case_agent.prompt import SYSTEM_PROMPT
    assert "3.2 设计方法" in SYSTEM_PROMPT
    for a in _METHOD_ANCHORS:
        assert a in SYSTEM_PROMPT, f"Agent 提示词缺方法锚点「{a}」"


def test_case_generator_prompt_carries_design_methods():
    """路径②：直连兜底也要带方法表，否则换入口生成就绕过方法约束。"""
    system, _ = build_prompt(
        ".Options", "车辆查询支持按车牌查询实时位置。",
        related=[], recalled=[], columns=["用例标题"], enum_constraints={})
    for a in _METHOD_ANCHORS:
        assert a in system, f"直连提示词缺方法锚点「{a}」"


def test_design_method_table_is_single_source():
    """两条链路的方法表逐字相同：改一处必须改到真源，不是各写一份。"""
    from core.agents.case_agent import prompt_methods
    from core.generator import design_methods as dm
    from core.generator.case_generator import build_prompt
    assert prompt_methods.S3_DESIGN_METHODS == dm.section()
    system, _ = build_prompt(".甲", "需求", related=[], recalled=[],
                             columns=["用例标题"], enum_constraints={})
    assert dm.checklist_block() in system


def test_design_methods_are_domain_free():
    """方法表只讲语言模式（上下限/多条件/状态流转），不得夹带任何业务名词。"""
    from core.generator import design_methods as dm
    text = dm.section() + dm.checklist_block()
    for bad in ("车牌", "轨迹", "车辆", "订单", "支付", "货物"):
        assert bad not in text, f"方法表混入业务词「{bad}」"
    assert len(dm.TABLE) == 7 and all(len(row) == 4 for row in dm.TABLE)


def test_hard_discipline_bullets_each_on_own_line():
    """硬性纪律必须逐条独立成行，黏在上一句尾巴上会被模型当补充解释放过。

    2026-11-13：「前置条件与预期结果写状态/结果，不写操作过程」曾被拼在
    「【待确认】是最后手段」那条 bullet 的续行里，事实上没作为独立约束生效。
    改提示词时最容易再次黏回去，这里锁住形态。
    """
    from core.agents.case_agent.prompt_sections import S7_DISCIPLINE
    lines = [ln for ln in S7_DISCIPLINE.splitlines() if ln.strip()]
    assert not any("。- " in ln or "；- " in ln for ln in lines), lines
    bullets = [ln for ln in lines if ln.startswith("- ")]
    assert len(bullets) >= 6, bullets
    assert any("前置条件与预期结果写" in ln for ln in bullets), bullets
    assert "才算真缺" in S7_DISCIPLINE


def test_menu_column_only_takes_declared_entrance():
    """「页面菜单」列只收需求声明过的入口，页面区块不许拼进去（2026-12-01）。

    实测模型把章节名 + 页面区块拼成入口（`资源可视 > 筛选区`），执行的人照这条
    点不进去，判据只能记成编造。约束写进提示词，并在判据侧同口径（见
    case_marks._menu_guard）。
    """
    from core.agents.case_agent.prompt_sections import S1_FIELDS
    assert "触发方式（入口）" in S1_FIELDS
    assert "页面区块" in S1_FIELDS and "不算入口" in S1_FIELDS
    assert "没声明就留空" in S1_FIELDS


def test_expectation_states_observation_and_quotes_copied_text():
    """预期结果只收「观察动作 + 界面文案用「」括起」，禁整句照抄需求（2026-12-01）。

    实测 V9（预期照抄需求原文）71 条只能事后返修，每轮 15 分钟且降幅递减
    （71→43→33）。根因是提示词没约束，事后补不划算，挪到生成侧。
    """
    from core.agents.case_agent.prompt_sections import S1_FIELDS
    assert "观察动作" in S1_FIELDS
    assert "「」" in S1_FIELDS
    assert "照抄需求" in S1_FIELDS
