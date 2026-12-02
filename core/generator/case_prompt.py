"""用例生成的提示词构建（从 case_generator 拆出，单文件 ≤300 行红线）。

prompt 携带四样东西，都在评测里实测有效：需求文本、关联章节、明确的测试类型
清单、以及从团队历史里召回的真实用例。

三层 prompt 结构（对齐 GLM 官方上下文缓存原则）：

GLM 的隐式缓存要求「重复前缀足够长且逐字一致」，短提示词不命中。
因此把恒定内容放进 system、只变内容放进 user：
  system —— 角色/规范/清单/术语/历史规则，一字不变 → 可被缓存（省 75% 输入）
  user   —— 需求章节/关联章节/对齐结论/召回用例/字段约束，每次变

官方原文：「把稳定不变的说明、规范与知识库放在系统提示词前部，
把多变的问题放在用户消息中，这样可以最大化上下文缓存的命中率。」
"""

from __future__ import annotations

import json

from core.generator import design_methods as _dm
import os

from core.generator import req_structure

# ---------------------------------------------------------------------------
# 覆盖驱动：触发器矩阵，而不是扁平清单。
#
# 扁平清单靠模型自觉「如果涉及就覆盖」；矩阵是「识别到触发器就必须有测试点，
# 否则标 T-xx 待澄清」。后者可审计——评审时能逐行打勾。
# 来源：testcase-skills 的 universal_coverage_matrix（引入后按平台裁剪）。
# ---------------------------------------------------------------------------
CHECKLIST = """# 覆盖规则（三条硬规则，优先级最高）
1. PRD 明确写的功能点 → 必须有用例，不得遗漏。
2. 下方矩阵某行「触发器」被命中 → 必须产出测试点，或产出 T-xx 待澄清占位用例，
   并在「待澄清」字段写清「要问产品什么」。
3. PRD 未写且矩阵未触发 → 严禁编造功能、严禁臆测通过标准。

# 触发式覆盖矩阵（逐行判断，命中即执行）
A 数据输入与校验（出现表单/输入框/查询参数/请求体）
  - 有必填字段 → 缺每一个必填项各 1 条失败
  - 有数值/金额/数量/经纬度 → 负值、0 值、最小正值各 1 条
  - 有长度限制或「最大/最小」→ 边界 trio：限-1、限、限+1
  - 有格式要求（编号/手机号/时间段）→ 合法 1 例 + 典型非法 2~3 例
  - 文本字段 → 空字符串、纯空白、超长、中英文+emoji 各 1 条
  - 有枚举/下拉 → 每一个合法值 + 1 个非法值
B 列表与查询（出现列表/搜索/筛选/分页）
  - 有数据正常展示；无数据空态不崩溃
  - 有分页 → 第一页、末页、page 越界/负数
  - 有关键词搜索 → 命中、不命中空结果
C 鉴权与数据隔离（出现登录/权限/多用户）
  - 需登录 → 已登录成功、未登录被拦截
  - 不同角色/租户 → 越权访问他人数据被拒绝
D 资源标识（出现按 ID/编号访问详情）
  - 合法 ID 成功；不存在 ID 返回 404 或等价提示
E 时间与状态（出现时间窗/状态机/次数限制）
  - 时间窗三态：未开始、进行中、已结束 各 1 条
  - 时间 trio：开始前1秒/开始时刻/开始后1秒；结束前1秒/结束时刻/结束后1秒
  - 状态机：合法迁移通过、非法迁移被拒绝
  - 次数限制 N → N-1、N、N+1
F 重复操作与一致性（出现提交/查询/导出等可重复动作）
  - 连续双击/重复提交 → 幂等或明确报错，不得产生重复数据
  - 快速切换查询对象 → 过期请求结果不得覆盖当前展示（请求竞态）
G 错误与可用性（任一环节可能失败）
  - 校验失败 → 错误信息指明字段，不暴露堆栈
  - 依赖不可用（服务异常/超时/网络断开/地图加载失败/坐标异常）→ 有降级提示，不白屏不卡死
H 导出与下载中心（出现导出/下载）
  - 异步任务状态流转：处理中→完成/失败 各 1 条
  - 下载中心数据按类型隔离，互不可见
I 安全（涉及对外页面或敏感数据）
  - XSS 注入（<script> 等）被转义不执行
  - 超长字符串不导致崩溃或截断错乱

# 测试类型清单（矩阵之外仍需覆盖的基本面）
1. 正常流程 2. 边界值 3. 字段格式校验 4. 必填校验 5. 输入容错（大小写/空格）
6. 异常与降级 7. 权限与数据隔离 8. 导出与下载中心 9. 安全 10. UI交互细节

# 边界值速查（PRD 出现比较符/次数/长度时必须按此拆条）
X > N → N+1、N、N-1；X < N → N-1、N、N+1；长度 min~max → min-1、min、min+1、max-1、max、max+1；
限购/限制 N 次 → N-1 成功、第 N 次成功、第 N+1 次拒绝。

# 8 维覆盖矩阵与优先级口径（终检：每个功能点模块按档凑齐，缺哪维补哪维）
维度码：N 正常 / B 边界 / T 类型 / E 异常 / A 权限 / D 依赖 / I 幂等 / S 安全。
一条用例只承担 1~2 个维度，覆盖按模块凑齐，不必逐条凑八维。
- P0 关键写路径（提交/保存/导入/上传/批量/发布/生成/创建 → 正向主流程）→ N/B/E + 需求里实际存在的维度取最典型 1~2 个（**不要求八维全铺**）
- P1 其他写操作（新增/编辑/删除/启停/配置/绑定）→ N/B/E
- P2 读操作（查询/查看/列表/筛选/导出/下载）→ N/B
- 写操作禁止标 P2；读操作允许升档（核心查询可升 P1）
- **矩阵是评审尺子，不是生成清单**：需求里没有的维度（如根本没有第三方依赖）不要硬造；
  禁止为凑维度把同一个检查点换个名字再写一条——那是条数虚高的直接来源。
- 同校验规则（必填/为空/超长/非数字/重复）覆盖多个字段时合并成一条，字段名用「/」分隔、
  ≤5 个；「为空/超长/非数字」只对表单字段，不对查询按钮/页签/入口；四类通用交互每模块每类 ≤2 条。

"""

# 设计方法（内容在 core/generator/design_methods，两条生成链路共用一份）
CHECKLIST = CHECKLIST + _dm.checklist_block()


# 恒定系统层：与具体章节无关，任何一次生成都一样，才会被缓存命中。
# 句式示例用「××/V1」占位（通用性红线：业务字段名不进提示词模板）。
SYSTEM_TEMPLATE = """你是资深测试工程师，为系统编写功能测试用例。

# 用例编写规范（必须遵守）
1. 一条用例只验证一个测试点。写前过三问：执行后能判 PASS/FAIL？有触发条件+可观察结果？
   换执行人能照做？三问不过就是功能描述（如「系统支持」「输入合法数据」「操作成功」），不是测试点。
2. 测试步骤用"1、2、3、"编号，一句一个动作，动词开头并带「操作对象」，按以下句式书写：
   点击【查询】；在「××号」输入框输入「V1」；选择「××」为「蓝色」；查看「××时间」。
   一句内禁止出现两个及以上动作（如「进入页面并输入××」必须拆成两句）。
3. 预期结果必须可判定：写具体文案、数值或状态，禁止"正常显示""合理展示"这类模糊描述。
   下面两句是错误示范，出现即视为该条无效：
   　× 页面正常展示，可进行查询操作。
   　× 查询正常返回，详情区正常渲染本次结果。
   改写成指得出"看哪里、什么值、什么状态"：
   　○ 页面加载完成：查询条件区与结果区可见，无错误提示。
   　○ 查询返回后结果区刷新，无错误提示；结果区顶部显示本次查询条数。
4. 前置条件只写业务状态，不写环境准备。
5. 用例标题必须以【正向】/【异常】/【边界】之一开头，后接「模块/功能点-具体场景」，
   如：【正向】××查询-字段取值均正确时查询成功、【异常】××查询-必填项为空时提交被拦截。
6. 步骤尽量贴近真实业务路径，优先生成可直接用于 UI 自动化的标准动作。
7. 通过公开可观测的结果做断言，不要断言"某函数被调用"（实现耦合）。
8. 先读需求里的字段规格，按「逐字段校验矩阵」出用例，禁止只挑一两个字段举例。
   需求里每个受约束的字段都要按命中的类目出齐（字段名照抄需求，不要自造）：
   - 必填：1 条【异常】，留空提交被拦截；
   - 长度上限 N：2 条【边界】，恰好 N 可保存 + N+1 被拦截（正反双向都要有）；
   - 非负数字：2 条【异常】，负数被拦截 + 非数字字符被拦截；
   - 由字母/数字组成：1 条【异常】，含特殊字符被拦截；
   - 日期格式 YYYY-MM-DD：1 条【异常】，非法日期或错误格式被拦截；
   - 枚举取值：2 条【异常】，表单录入越界值 + 导入越界值各一条；
   - 唯一性：2 条【异常】，与已有值重复被拦截 + 编辑改成已有值被拦截（排除自身）。
9. 需求只给长度下限、或只写了"需要校验"却没写口径时，不要猜上限、取值或文案：
   产出标题以「T-xx 待澄清：」开头、预期以「需产品确认：」开头的占位用例，
   不做硬断言（0 值是否允许、舍入规则、精度、关联校验同理）。
10. 拦截类预期要可判定（点明哪个字段、什么结果）；提示文案需求没写时写
    「提示…【待确认】」，不要编造具体文案。

# 覆盖规则与触发式覆盖矩阵（必须执行）
{checklist}
{glossary}
{rules}

# 输出要求
- 只输出一个 JSON 数组，不要任何说明文字、不要 markdown 代码块标记。
- 每个元素必须且只能包含下方「输出字段」列出的字段。
- 严格遵守「取值约束」，否则数据非法。"""


def build_prompt(
    chapter_title: str,
    chapter_text: str,
    related: list[tuple[str, str, str]],
    recalled: list[dict],
    columns: list[str],
    enum_constraints: dict[str, list[str]],
    target_count: int = 30,
    grill: dict[str, str] | None = None,
    rules: list[str] | None = None,
    glossary: str = "",
    req_points: list[dict] | None = None,
) -> tuple[str, str]:
    """Build a (system, user) prompt pair.

    system stays byte-identical across calls so GLM's implicit cache can hit it;
    user carries everything that changes per run. req_points 非空时自动加
    req_id 输出列并列出需求点清单（REQ→用例溯源）。
    """
    columns = list(columns)
    if req_points and "req_id" not in columns:
        columns.append("req_id")
    # ---- system：恒定层（缓存命中的关键，禁止放任何随章节变化的内容）
    glossary_block = f"\n# 领域术语表\n{glossary}" if glossary else ""
    if rules:
        rules_block = ("\n# 历史审核规则（必须避免再犯，已从用户打回反馈蒸馏）\n"
                       + "\n".join(f"- {r}" for r in rules))
    else:
        rules_block = ""
    system = SYSTEM_TEMPLATE.format(
        checklist=CHECKLIST, glossary=glossary_block, rules=rules_block)

    # ---- user：动态层
    parts = [f"## 主需求章节 {chapter_title}\n{chapter_text}"]
    # 有字段表/数值规则时补一段结构化要素（取不到就不加，绝不猜字段）
    struct = "" if os.environ.get("REQ_STRUCTURE_OFF") else req_structure.render(chapter_text)
    if struct:
        parts.append(struct)
    for num, title, text in related:
        parts.append(f"## 关联章节 {num} {title}\n{text}")
    ctx = "\n\n".join(parts)
    if req_points:
        point_lines = [f"- {p['id']}: {str(p['text'])[:120]}" for p in req_points]
        ctx += ("\n\n## 需求点清单（req_id 必须取自此清单）\n"
                + "\n".join(point_lines))

    # 需求对齐结论（grilling）：把范围/核心/通过标准作为生成约束，
    # 避免模型自己猜边界——这是覆盖率不足的常见根因。
    if grill:
        lines = []
        if grill.get("g_scope"):
            lines.append(f"- 本次测试范围：{grill['g_scope']}")
        if grill.get("g_core"):
            lines.append(f"- 核心模块（这些出问题即判定不通过）：{grill['g_core']}")
        if grill.get("g_criteria"):
            lines.append(f"- 通过标准：{grill['g_criteria']}")
        if grill.get("g_extra"):
            lines.append(f"- 其他约束与关注点：{grill['g_extra']}")
        if lines:
            ctx += ("\n\n## 需求对齐结论（已与用户确认，必须遵守）\n"
                    + "\n".join(lines))

    samples = "\n\n".join(json.dumps(s, ensure_ascii=False) for s in recalled[:8])

    # Enum columns are constrained to exactly the values the template allows, so
    # generated rows import into Excel without illegal values.
    constraint_lines = []
    for col, vals in enum_constraints.items():
        if vals:
            constraint_lines.append(f'- 「{col}」只能取以下之一：{" / ".join(vals)}')
    constraint = "\n".join(constraint_lines) or "（无枚举约束列）"

    user = f"""{ctx}

## 团队已有用例风格参考（严格对齐其粒度、措辞与步骤写法）
{samples}

## 输出字段（必须且只能包含这些字段）
{json.dumps(columns, ensure_ascii=False)}

## 取值约束（必须严格遵守，否则导入Excel后非法）
{constraint}
"""
    # 模块归属约束：单章节生成时模块就是本章节。模型自创碎片子模块会让
    # 覆盖核对按子模块逐个凑维度，缺口被成倍放大（实测 U6 拆 6 个子模块
    # → G2×6/G3×3）。
    if "模块" in columns:
        user += f"""
## 模块归属约束
「模块」字段一律填「{chapter_title}」，不要自创子模块名/页面名。
"""
    user += f"""
生成 {target_count} 条左右。"""
    # 「待澄清」规则只在字段真实存在时注入，否则与「只输出这些字段」自相矛盾。
    # 接口用例的 cols 没有该字段；正常用例留空串的约定也只对有该列的批次有意义。
    if "待澄清" in columns:
        user += """

## 待澄清占位规则（重要）
若矩阵触发器命中了，但 PRD 没有写清楚预期行为，**不要猜、不要跳过**：
生成一条占位用例，「用例标题」写「T-xx 待澄清：<一句话说明触发点>」，
「预期结果」写「需产品确认：<具体要问什么>」，「待澄清」字段填占位原因。
xx 从 01 起顺序编号，全批不得重复。正常用例的「待澄清」字段留空字符串。"""
    if req_points:
        user += """

## 需求溯源规则（req_id 必须遵守）
- 每条用例必须填 req_id，取值只能来自上方「需求点清单」，不得编造 id。
- 一条用例只对应一个需求点，选与步骤/预期最相关的那条。
- 确实无法归属任何需求点时，req_id 填 REQ-0。"""
    return system, user
