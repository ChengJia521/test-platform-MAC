# Agent 体系建设知识库（本项目长期基准）

> 用途：后续新增 / 改造 API、Web、安全等 Agent 模块前，先读本文件。所有新 Agent 必须沿用「测试用例 Agent」已跑通的统一骨架，不另起炉灶。
> 来源：原始 4-Agent 架构图 + 本项目已落地的 `core/agents/case_agent/` 真实代码。架构图是**理想目标形态**，本项目按单人本地做了裁剪，下文每处都标注「理想 / 现状」。

---

## 1. 一句话理解这套系统
用户在前端提需求 → 平台把需求交给对应 Agent → Agent 在自己的「思考-调工具-看结果-再思考」循环里干活 → 产出结果回前端。**每个 Agent 是一个独立的"AI 岗位"，各管一摊，不是一个大模型什么都自己做。**

## 2. 架构总览（原图）
```
用户/前端页面（提需求、传文档、看结果）
   → LangGraph SDK（调用 Agent / 传参）            [理想：独立 SDK 层；现状：进程内直接调用]
   → 自托管 LangGraph Server（Thread/Run/流式状态）  [理想：独立服务；现状：未起 Server，单例直连]
   → 按 graph_id 选择 Agent（按请求的 graph_id 调对应 Agent）[理想：路由层；现状：2026-11-13 已补「配置驱动注册表 + 统一任务入口」，见 §2.1]
   → 4 个正式 Agent（独立，非中央 Supervisor 自动路由）
```

### 2.1 第 ④ 环已落地：Agent 注册表 + 统一任务入口（2026-11-13）

**唯一真源**：`config/agents.json`（可用 `TESTPLATFORM_AGENTS_CONFIG` 覆盖），
读取与校验在 `core/agents/registry.py`，统一入口在 `web/agent_jobs.py`，
HTTP 端点在 `web/server2.py`：

| 端点 | 作用 |
|---|---|
| `GET /agent/list` | 列出全部 graph_id / 名称 / 状态 / 参数 / 页面（不暴露入口细节） |
| `POST /agent/start`（JSON） | `{"graph_id": "...", "params": {...}}` → 返回 jid |
| `GET /agent/progress?jid=` | 统一进度，复用 `job_store` 轮询契约 |
| `GET /agent/result?jid=` | 统一结果（结论 / 状态 / 步骤） |

**新增 Agent 只做两件事**，不改路由表、页面 view、jobs 模块：
1. 在 `config/agents.json` 加一条声明（`graph_id` / `label` / `status` /
   `call_style=runner` / `runner=模块:函数` / `params` / `page`）；
2. 实现一个纯函数 `runner(params: dict, on_step) -> dict`。
   建 job、起线程、写进度、收结果都由 `web/agent_jobs.py` 托管。

`status=planned` 可列举但**不可启动**（API 测试 / 安全测试 Agent 预留位），
避免未建成的 Agent 被误调。已建成的两个 Agent 用 `call_style=kwargs` / `dict`
转调各自现成的 `create`，**原链路零改动**；旧的 `/cases/*`、`/ui/agent/*`
端点全部保留，注册表是叠加层不是替换层。

契约举证：`tests/test_agent_registry.py` 用一份临时配置把合成 Agent 接进统一
入口并真跑完一轮 job（`6 passed`）——这就是「换个 Agent 还成不成立」的答案。
Server（第 ③ 环）仍未起：进程内 `job_store` 对单人本地够用，等需要
Thread/Run 持久化、多用户、断点续跑时再作为独立架构决策处理。

### 关键原则：4 个独立正式 Agent，**不是中央 Supervisor**
- 不设一个"总调度 Agent"去判断该派给谁；而是**前端/路由按 graph_id 直接选到对应 Agent**。
- 每个 Agent 自带独立的 System Prompt、工具集、内部循环，互不串扰。
- 分工：
  | Agent | graph_id（`config/agents.json`） | 职责 | 现状 |
  |---|---|---|---|
  | 测试用例 Agent | testcase_generator_agent | 需求文档解析、RAG 知识检索、生成/更新用例、导出 | ✅ 已建成 + 已注册（ready） |
  | API 测试 Agent | api_agent | OpenAPI 解析、测试计划与脚本、执行与结果、场景依赖编排 | ⬜ 待建（注册表已留位 planned，需先有真实 OpenAPI） |
  | Web 测试 Agent | web_agent | 用例→脚本生成、执行/诊断/修复、计划门禁+人工审批 | ✅ 已建成（2026-10-26）+ 已注册（ready） |
  | 安全测试 Agent | security_agent | 信息收集、漏洞扫描、结果存储、渗透测试报告 | ⬜ 待建（注册表已留位 planned，可选，默认关闭） |

## 3. 核心概念扫盲（当初架构图里那些词）

### 3.1 「封装成一个 Agent」到底是什么意思
不是把代码塞进一个函数那么简单。一个 Agent = **专属 System Prompt（岗位说明书）+ 一组它能调用的工具 + 一个 ReAct 循环 + 独立状态**。
类比：招一个员工，给他岗位手册（Prompt）、给他能用的工具（工具集）、让他自己反复"想一步做一步"（循环），而不是你手把手写死每一步。

### 3.2 Agent 内部执行循环（ReAct，五步法，每个 Agent 都一样）
```
模型判断(要不要调工具) → tool_call(决定调哪个工具、传什么参)
 → 工具执行(真实跑工具) → ToolMessage(把结果回填给模型) → 继续或结束
```
- 模型说"不用调工具了" → 走 END，输出最终结果。
- 代码落地：`StateGraph` 两个节点 `model` ↔ `tools`，`model` 条件路由（有 tool_call 去 tools，否则 END），`tools` 执行完回到 `model`。
- 设 `MAX_ITERATIONS` 上限（现状 8 轮），防止模型死循环；超限走 fallback 降级。

### 3.3 工具（Tool）与 ToolMessage
- 工具 = Agent 被允许做的具体动作（读文档、检索、过质量门、写库、导出）。模型只能从注册的 TOOLS 列表里选，不能凭空捏造动作。
- 工具执行结果以 ToolMessage 回填进上下文，模型据此决定下一步。

### 3.4 公共能力层（DeepAgents / LangGraph，所有 Agent 共享）
| 公共能力 | 作用 | 本项目现状 |
|---|---|---|
| System Prompt | 岗位说明书，定义职责/纪律/输出格式 | ✅ `prompt.py` |
| Skills | 可复用技能规则（如用例质量门） | ✅ `skills/` 目录 |
| Middleware | 横切拦截（日志/限流/审计） | ⬜ 暂未需要 |
| 受控文件 / Shell | 限定范围内读写文件、跑命令 | ✅ 仅受控写归档目录 |
| Todo 规划 | 复杂任务拆待办 | ⬜ 暂未需要 |
| 上下文压缩 | 长对话裁剪历史 | ⬜ 暂未需要（单轮任务为主） |
| 通用子 Agent | Agent 再派生子 Agent | ⬜ 暂不做 |

### 3.5 Provider 与 MCP、数据外发边界
- **Provider**：底层大模型从哪来（理想图：Azure OpenAI GPT-5.5 主模型、豆包兼容接口供图片/多模态）。**现状：只用 GLM + DeepSeek，主模型 deepseek-flash，temperature 0.2，失败走 CHAIN 降级链。**
- **MCP**：外部工具协议（理想图：LightRAG 本地知识、GitNexus 代码、AntV Chart）。**现状：不引入 MCP/向量库，知识检索用本地关键词召回（search_prd/kb_search）。**
- **数据外发边界（安全红线）**：理想图明确「文本→Azure、图片→豆包、知识查询→LightRAG」。本项目同理：只把必要文本发给已配置模型，不上传敏感内网信息，不新增外发通道。

## 4. 统一 Agent 骨架规范（新 Agent 照此复制）
目录 `core/agents/<agent_name>/`，固定 6 个文件：

| 文件 | 职责 | 样板（case_agent） |
|---|---|---|
| `graph.py` | StateGraph 装配、model/tools 节点、条件路由、max_iterations、单例导出、对外 `run()` | ✅ |
| `llm.py` | 绑定带工具的模型客户端、温度、降级 | ✅ |
| `prompt.py` | System Prompt（职责/纪律/输出格式/禁止项） | ✅ |
| `state.py` | Agent 状态结构（messages、待写字段、run_id） | ✅ |
| `tools.py` | `@tool` 工具集 + 落库/归档/导出 | ✅ |
| `spec.py` | 输出格式规范 + 落库前结构校验（如标准列） | ✅ |

### 硬性要求（每个新 Agent 都遵守）
1. `StateGraph(State)`，`add_node("model")`、`add_node("tools")`，`add_conditional_edges("model", route, {"tools":"tools", END:END})`，`add_edge("tools","model")`，`compile()`。
2. `ToolNode(TOOLS, handle_tool_errors=True)`，工具异常不崩整个 Agent。
3. `MAX_ITERATIONS` 显式设上限，超限走 `_fallback_node` 降级到非 Agent 直连链。
4. 导出单例 `xxx_agent = build_agent()`，对外只暴露 `run(...)`，内部细节不外露。
5. **质量门 / 审批门禁**：能代码校验的（格式/必填/规则）落工具里自动过；高风险动作（如 Web 自动改页面、安全扫描）设人工审批门禁，不全自动。
6. 失败可降级、可重试，不留半成品写库。

## 5. 已建成样板：测试用例 Agent（参考实现）
- 职责：上传完整需求(基线)+本次变更 → 章节解析/精读/跨章检索 → 生成用例 → 质量门 → 归档 → 导出 xlsx。
- 工具集：`parse_prd_chapters`（列章节）、`read_chapter`（按节精读）、`search_prd`（基线整本关键词召回）、`kb_search`（历史/金标准检索）、`quality_gate`（格式质量门）、`write_cases`（落库归档）、`export_cases`（导出）。
- 质量门分流：P2 全自动过；干净 P1 自动过；仅 P0 + 存疑 + T-占位进人工队列。
- 双文档模式：只 A=单文档主体；A+B=背景+重点；只 B=主体；都空则阻止。

## 6. 待建 Agent 蓝图（满足前置条件才建，不提前过度工程）

### 6.1 API 测试 Agent（api_agent）
- 前置：**先有真实 OpenAPI/Swagger 文档 + 鉴权 + baseUrl**；没有就不建、不臆造接口。
- 工具建议：`parse_openapi`（解析 method/path/参数/响应）、`plan_api_cases`（设计接口用例）、`write_api_cases`、`export_api_cases`；脚本执行走 `skills/api-test-E10`（pytest+requests），本 Agent 只管设计。
- 分工边界：本 Agent 管用例设计，E10 管脚本编写。

### 6.2 Web 测试 Agent（web_agent）— 已建成 2026-10-26
- 目录 `core/agents/web_agent/`（六文件）。工具：`list_cases_to_automate`、`gen_ui_script`、
  `plan_gate`、`run_pytest`、`diagnose_failure`、`repair_script`。
- 复用边界：脚本只由 `core.ui.script_generator.generate()` 产出；执行只走 `web/app2.py`
  的 `_run_pytest()`（同一 venv 解释器与 allure 链路）；不改 `step_patterns.py / data_files.py`。
- 门禁实现：`plan_gate` 生成随机确认令牌，令牌**只回页面**（`run()` 的 `confirm_token`），
  不进模型上下文；`run_pytest` 校验 `_PENDING["approved"]`——模型无法自我放行。
- 失败三分法（`spec.classify`）：脚本问题 / 产品缺陷 / 环境或数据问题；
  `repair_script` 有确定性红线（不改断言期望、不改 `# 预期`、不引系统调用/外网请求），
  产品缺陷只报不修。
- 入口：`/ui/agent`（GET 表单 / POST 提交任务），失败结果页有「让 Agent 诊断/修复」按钮。
- **异步执行（2026-10-26）**：一次 Agent 要真起浏览器、真跑 pytest（最长 30 分钟），
  同步等会把页面挂死。POST 只创建 job 立刻返回进度页，前端轮询
  `/ui/agent/progress?jid=`（与用例生成共用 `web/case_jobs.py` 的同一份 `_JOBS`/`progress`），
  跑完自动跳 `/ui/agent/result?jid=` 出结果。任务串行执行（Agent 中间状态是进程级单例）。

### 6.3 安全测试 Agent（security_agent）
- 默认关闭、可选；工具：信息收集、漏洞扫描、结果存储、渗透报告；仅对授权目标，遵守合规红线。

## 7. 新 Agent 落地 Checklist
- [ ] 前置条件是否具备（无真实输入就不建）
- [ ] `config/agents.json` 加一条声明（planned → 实现后改 ready），**不再改 web 路由 / 页面 / jobs 模块**（见 §2.1）
- [ ] 实现 `runner(params, on_step) -> dict` 或转调已有 `create`；复制 6 文件骨架只用于 Agent 内部实现
- [ ] 工具只从注册列表选，越权动作进审批门禁
- [ ] max_iterations + fallback 降级 + 工具错误处理
- [ ] 输出格式 spec 校验 + 落库前质量门
- [ ] 数据不外发、不引入未用依赖（Azure/向量库/MCP/XMind 均不引入）
- [ ] 自验证：正常流程 / 工具失败 / 超迭代 / 降级 四条路径

## 8. 给编码 AI 的「新建 Agent」标准指令模板（复制即用）
```
按本项目 core/agents/case_agent 的统一骨架，新建 <agent_name> Agent（graph_id=<xxx>）。
要求：
0. 先在 config/agents.json 把该 graph_id 从 planned 改为 ready、填上 runner 与 params；
   实现 runner(params, on_step) -> dict。不要改 web/server2.py、app2.py 或任何 jobs 模块（§2.1）。
1. 目录 core/agents/<agent_name>/，含 graph.py/llm.py/prompt.py/state.py/tools.py/spec.py 六文件；
2. StateGraph 双节点 model↔tools 条件路由，ToolNode(handle_tool_errors=True)，
   MAX_ITERATIONS 显式上限，超限走 fallback 降级，导出单例并暴露 run()；
3. 工具集只含 <列出的工具>，高风险动作设人工审批门禁；
4. System Prompt 写清职责/纪律/输出格式/禁止项；输出走 spec 校验后再落库；
5. 不引入新依赖、不碰其他 Agent、不改既有逻辑；数据不外发；
6. 自验证正常/工具失败/超迭代/降级四路径，贴 PASS/FAIL。
```
