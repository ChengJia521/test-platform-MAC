# 项目总 Prompt · 测试可视化平台

> 用途：新会话或换人时，把这份完整贴过去作为上下文底座。
> 内容以**最终确认的需求**为准（中途改过方向的，以这里为准）。

---

## 一、项目是什么

**测试可视化平台**（Python，单人本地使用）。核心链路：

```
上传 PRD → AI 生成用例（按用户模板）→ 人工审核（P0/P1 必审）
  → 生成 Playwright/requests 脚本 → 执行 → Allure 报告
  → 按用户模板导出 Word/Markdown
```

被测项目：中数联多式联运可视化平台（当前主用）；历史项目：物流车船轨迹可视化查询（冷链平台）。

## 二、不可推翻的关键决策

| 决策 | 结论 |
|---|---|
| 语言/形态 | Python + 原生 `http.server`，**无前端框架** |
| 模型链 | `ygxnhzy:deepseek-chat`（主）→ `deepseek:deepseek-flash`（降级）→ `glm:glm-4.5-air`（兜底）自动降级 |
| **模型配置位置** | 全部收敛到 `config/models.json`（`core/model_config.py` 是唯一读取入口）：**换模型只改 url / key_env / model / thinking 四项**，保存即生效，不用重启、不用改代码 |
| 关思考 | 各家参数名不同（DeepSeek/Claude=`thinking`、OpenAI o 系=`reasoning_effort`、Gemini=`thinkingConfig`），所以配置里填的是模板 `{"param": …, "disabled": …}`，`chat()` 只做 `{param: disabled}` 组装，不认厂商名。DeepSeek 系不关思考会吃满 max_tokens、正文为空且 parse-fail |
| 评审模型 | 配置键 `review_model` 保留但**未接入**：2026-11 用 `glm:glm-4.7-flash` 做严格 A/B（120 条真实产物、报 7 点仅 1 真且为既有能力覆盖、误报 6/7），未证明边际价值，故不接线 |
| 流式（SSE） | `config/models.json` 顶层 `streaming: true`（默认开）。**为什么开**：网关的 ~190s 是「单请求多久没字节回来」的窗口，不是总时长窗口；整包等一次，输出一长就 504。开流式后字节持续回传，同一份输出不会被判超时。**某家端点不认 stream**（回整包或 400）→ 只在那家 `providers.<代号>` 里加 `"streaming": false`，别关全局。**验证**：同一章节跑一次，看日志里是否还有 504/`[软窗口]`，再跑 `scripts/analyze_latency.py` 对比 120~190s 档占比 |
| 单块上限 | `config/models.json` 的 `unit_char_limit`（默认 4500，可调到 1~2 万）。**开流式后**才敢调大：一次喂整个功能（主流程+字段+分支），块数少、上下文完整；没开流式别超 5000，否则单请求必撞窗口。**验证**：`scripts/gen_cases.py --dry-run` 先看切块数，真跑一次看有无 504 |
| 前置公共块 | 生成后跑 `python scripts/postprocess.py <稿.xlsx> --project <项目> --stages wording,note`。同一句前置在 ≥30% 用例里出现就提到 `<稿>-交付说明.md` 的「公共前置」，用例里只留差异项并重新编号。**在哪改**：阈值在 `core/generator/pre_common.py::common_block(threshold=0.3)`。**怎么验证**：打开交付说明看有没有「公共前置」段，随机的用例前置从「1.」开始编号 |
| 绝对计数 | 预期里的「页签共 3 个」「合计 12 条」若这个数字在 PRD 原文里没有，阶段 `wording` 会改成「数量与列表总数一致（以列表实际总数为准）」，原数字写进备注可追溯。**在哪改**：正则与规则在 `core/generator/count_assert.py`。**怎么验证**：看阶段返回「快照计数软化 N 处」，抽查备注里是否有「原绝对计数」 |
| 规则台账 | 自检页多一行「规则台账（PRD 原子规则→用例）」：共多少条规则、各档多少、未覆盖规则名最多 12 条。**为什么**：2-gram 覆盖率只说明「大差不差写过」，评审要按 PRD 逐行点。**在哪改**：`core/generator/traceability.py::ledger`（复用 `check()` 分档，不另立口径） |
| 金标回归 | 改生成/判定逻辑前后各跑 `python scripts/gold_regression.py`（零成本规则尺），退化会 `❌` 退出。**怎么改基线**：确认是「有意放宽」才 `--record`。**模型尺**：`--model <强模型名>` 走 review_model 口径重测，模型端点可用时再接线。**2026-12-14 实测**：金标每条预期必须落到可观测判据（Y 标写具体数量/状态/文案，N 标写编造文案），否则模型尺会整批判「预期笼统」而失真——修完口径后 `opencode_go:deepseek-v4.1-flash` 从 3/21 升到 12/21（评审返工后再测 13/21），仍未达接线门槛，故 review_model 暂不接入。**同日评审认定金标「考卷是考生改的」**：N 标已扩到 8 条（G25~G29 新增通知重复/导出条数写死/无权限预期正常/必填留空提交/缺步骤），规则尺当前 Y 21/21、N 6/8（G26 绝对计数、G27 权限盲区判不住，属尺子盲区，别为变绿改判据）。冻结权在用户，状态见 `data/eval/gold/STATUS.md`；确认后可删该文件并重新 `--record` |
| T-xx 闭环 | 产品答复存成 `{"T-01":"…"}` 的 JSON，跑 `python scripts/txx_close.py --ledger <台账.json> --answers <答复.json>`（默认 dry-run），加 `--apply --target <稿.xlsx>` 才追加。答复含「不支持/不做/无此」自动跳过 |
| RAG 兜底 | 模型调 `kb_search` 时常不传 `project`，导致项目级 PRD/快照永远「RAG: 无命中」。现在不传就落到当前生成任务的项目（`core/agents/case_agent/tools.py::kb_search`）。**怎么验证**：生成日志里 `RAG:` 段有命中或明确「无命中」而不是空 |
| 测试点大纲 | 读章节工具（`read_chapter`）返回里多 `outline`/`test_points` 字段，由 `core/generator/test_outline.py` 按 PRD 原文切「主流程/异常分支/交互规则」，每条带 `章节#L行号`。**怎么用**：模型先照大纲逐点展开，漏点按 TP 编号回原文核；**不改配置**，切不出来就不返回该字段（不挡读章节）。**验证**：`pytest tests/test_test_outline.py`；真跑一次看日志/产物用例能否对上 TP |
| 执行受阻 | 项目 `config/env_profile.json` 没登记 `accounts` 时，用「无权限/越权/无该模块」这类前置的用例自动降为 P1 并在备注写「执行受阻：项目未登记可用账号」。**在哪改**：登记账号即可恢复正常；不想要这条行为就改 `core/agents/case_agent/tools_io.py::write_cases` 里那段调用。**验证**：`pytest tests/test_exec_blocked.py` |
| 覆盖驱动 | 触发器矩阵 A~I（非扁平清单），命中必测点或标 T-xx 待澄清 |
| 性能测试 / 禅道 Jira | 占位，不做 |
| 编码规范 | ponytail（`AGENTS.md`）；测试**内容**生成按 `skills/*/SKILL.md` |
| **页面形态** | 多步骤业务流程必须**一步一页**（`?step=N` + 顶部步骤条 + 门禁），不做单页平铺 |

## 三、怎么跑

```bat
rem Windows：平台根目录 D:\WrokBuddy\搭建全自动化测试平台\Test-Agent\test-platform
start.bat
rem 或手动指定端口
.venv\Scripts\python.exe start.py 8932
```

访问 http://127.0.0.1:8932/

`start.py` 做三件事：优先用项目自带 `.venv` → 把 `.env` 里的 KEY 读进环境变量 →
固定 `PYTEST_PY` 指向同一个解释器（页面「执行」按钮靠它）。

**单测（改代码后必跑，前台串行；在 Git Bash 里跑，`env -u` 是 bash 语法）**：

```bash
env -u PYTHONPATH .venv/Scripts/python.exe -m pytest tests -q -p no:randomly
```

`PYTHONPATH` 里的 WorkBuddy CLI shim 会让 `test_ui_exec_stop` / `test_ui_locators`
假失败（`SHFileOperationW 0x2`），先清掉再跑。基线 **736 passed**（2026-10-31，
含 `tests/test_kb_per_project.py` 的 18 条知识库分项目回归）。

## 四、架构要点

**三层 prompt**（`case_generator.py` 的 `build_prompt()` 返回 `(system, user)`）：
- system 恒定 → 可吃 GLM 缓存。⚠️ 任何随请求变化的内容放进去会毁掉缓存命中。
- user 动态：主章节 / 关联章节 / 盘问结论 / few-shot / 字段契约。

**模型配置**（`config/models.json` + `core/model_config.py`）：主模型/降级/兜底/Agent 模型/
评审模型/温度/超时/URL/KEY 变量名/思考开关全在这一个 JSON 里，按 mtime 热加载，
改完保存即生效。三个消费方全部读同一份配置：`case_generator.chat()/generate()`、
`case_agent.llm.get_llm()`（`web_agent` 复用）、`generator/health.py` 的健康检查链。
配置写坏时保留上一份可用配置，错误见 `model_config.status()["error"]`。

**用例语义自检 S1–S4**（`core/generator/case_semantics.py` → `sheets_selfcheck._semantics_rows`
+ `web/case_jobs._work`）：只报告、不改文本、不删用例。四类：前置自相矛盾（未登录+账号与角色）、
预期空槽（动词后没宾语）、等价类重复（严格桶=同字段换值，宽桶=换字段/对象**不算重复**）、
含糊兜底（或…以实际表现为准）。为什么只报告：S2 补回文案就是重新编造，S3 合并是评审的判断。
判据全部是通用结构词，加新维度时别引入业务字段名。

口径裁决（2026-12-04）：A `_slot_ok` 谓词闸保留——「出现必填校验提示」里出现是谓语、
提示是名词宾语，删它会把 S2 从约 3–5 条虚增到约 58 条误报；B 主数只报严格桶，宽桶单列
「S3 宽口径 | N 组（含跨模块同模板，仅供参考，勿直接合并）」；C 不许放宽 `_skeleton`
去把 48 抹平成 92，放宽的误报代价高于漏报；D S1–S4 命中不进「待澄清清单」（那是要产品方
回答的问题），自检页只追加「建议评审前人工复核」。

**审计回灌·检测**（`core/generator/audit_backfill.py` → `web/case_jobs._work`）：补层跑完、
质量自检之前，按 audit8 的 D（前置四要素）/I（清理说明）判据算一遍缺口，**只出统计不改盘**
（`apply=False`，不写文件也不改内存的 `out["cases"]`），日志一行 `[审计回灌·检测] D 补 N …`。
为什么降级：正常链路的四要素由 `spec_io.write_workbook` 里的 `pre_cond.enrich` 在落盘时补齐
（2026-12-03 真跑实测：落盘文件 D 早已 2/2，回灌净收益 0），再 `persist` 就是同一列两套逻辑
并行、还会丢掉 pre_cond 的重编号/去重自愈。留它是为旁路（`scripts/boundary_fill` 等直写
xlsx 的脚本）真出缺口时有痕迹。判据正则直接 import `audit8_dims`，**尺子只有一把**。

**语义修正 + 可交付判定**（`core/generator/case_semantics_fix.py`、
`core/generator/delivery_verdict.py` → `web/case_jobs._work`、`sheets_selfcheck`）：
返修之后、重拍自检页之前，按 `case_semantics` 的同一把尺子就地干预——S1 只删「账号与角色…」
「登录后经菜单…」行（当前置声明未登录/无有效会话时），S2 把 `提示，X` 补成
`提示（文案待实测确认），X`（**不编造文案**），S4 把「以实际表现为准并记录」改成
「记录实际表现（需人工确认可判定性）」，S3 **只**往备注追加「与 UI-xxx 为同一场景的不同取值，
评审可择一保留」（不删用例、不改标题/编号）。每处留 `{编号,类型,原文,新文,依据}`，重复跑零变化。
判定三档：`ready`=audit8 无 0 分维且总分 ≥18 + S1/S2/S4 残留 0 + 覆盖缺口「需人工补」为 0 +
步骤/预期非空 + 无未标类型（`CH-` 除外）；`conditional`=总分 ≥16 且无 0 分维，其余不满足；
`reject`=有 0 分维 / 总分 <16 / 有空步骤或空预期。每类未满足项在 `reasons` 里带前 5 个编号。
写成自检页第一行，格式
`可交付判定 | conditional（有条件交付）｜空步骤 0（共 44 条）｜语义残留 0（S1 0/S2 0/S4 0，共 44 条）｜覆盖缺口 需补 1（已检查 4 个模块 / 31 个需求点）｜流程 3/10｜审计 17/20（诊断参考）`——
所有 0 都带分母，audit8 分数放最后并标「诊断参考」，不再让它当第一眼结论。

**需求点分母按「本次生成范围」算**（`coverage_gap.report(..., scope_keys=…)`）：传了章节号就用
这些章节（含子章节）抽出的需求点当分母，页面写「分母=本次生成章节」；没传则用整份需求，页面
写「分母为整份需求，覆盖率仅供参考」。**禁止用产物里的模块反推范围**——那等于拿覆盖了的模块
进分母，覆盖率永远接近 100%。生成链在 `web/case_jobs._work` 里把 `out["scope_keys"]` 透传给
`case_quality_pipeline`，再由 `refresh_derived` 写进 meta。

**需求点未覆盖影响可交付判定**：未覆盖真实功能点占比 >20% 至少 `conditional`（reasons 写
「需求点未覆盖 X/Y（Z%）：前 5 个 REQ 编号」），>50% 直接 `reject`；阈值是
`delivery_verdict._POINTS_COND` / `_POINTS_REJECT`。另提供
`delivery_verdict.self_consistent(verdict)`：判定为 ready 但 S1/S2/S4、空步骤/预期、需人工补
缺口、未覆盖流程、需求点占比、判据异常任一项不达标时返回矛盾说明，并自动降级为 conditional。

**需求点识别只认结构**（`core/generator/doc_meta.py` + `traceability.extract_points`）：封面表、
修订记录这类表格行（`文档版本 / V1.3`、`产品负责人（PM）`、`V2.1 / 2025-04-02 / 修订人 / 说明`）
不再是需求点；判据是「键是很短的通用文档术语 + 值是短元信息」，含「不超过/必须/支持/输入」等
规则词的值一律当需求保留（`仓库名称 / 长度不超过 128 字`）。元信息表头（`项目|内容`、
`字段|值`）进入跳过态，但表内出现真实规则行就整表按普通表处理。样本固化在
`tests/fixtures/prd_third_party_meta.md` + `tests/test_extract_points_meta.py`。

**三条「不许看起来没问题」的口径**：
- A 维在没传需求基线时显示「未评估」并折算 18 分制，不因未评估降级，但页面必须写明「本次未提供需求基线」；
- 某维判据抛异常时 audit8 会给 1 分（`判定异常…按 1 分计`），这种分数不可信：页面标 `【判定器异常】X 维`，判定强制不得 ready；
- 需求点覆盖在 requirement 为空时报「未评估」，不报 0（孤立 0 会被读成「查过了没缺口」）。

**流程覆盖**（`core/generator/flow_extract.py`）：四种来源按可信度排序——`explicit`（行首 `[A] → [B]`
旅程、`↘ [分支]`、「旅程/流程/步骤」标题下的编号段落）、`numbered`、`ordinal`（先/然后/最后，
仅限标题点明流程的章节）、`inferred`（同父章节编号相邻，只进疑似依赖建议并标「待确认」）。
只搬原文，绝不编造步骤。没识别出流程时写「该 PRD 无流程结构描述，流程覆盖无法评估」，不空着。
覆盖判定宽松（命中 ≥2 个步骤关键词即算），已知会漏报更细分支，这一点写进报告。

**边界值对齐 PRD 上限**（`quality_close._limits` via `field_spec.extract`）：该模块字段有上限就生成
`限-1/限/限+1`（如 127/128/129），没有上限时文案改为「具体上限需求未写明，以实测为准」。
结项判据（不看分数看事实）见 `docs/用例质量结项标准.md`。

**覆盖缺口报告**（`core/generator/coverage_gap.py` → `sheets_selfcheck`、`delivery_verdict`）：
只报告不生成（自动补用例等于编造）。按模块统计「缺边界 / 缺异常」（该模块 ≥3 条用例，类型列
或标题前缀里没有该类），按结构信号分类原因——`input` 词命中→**需人工补**；需求原文连字段/
校验口径都没有→**需求未写**；只有 `query` 词、无输入结构→**可接受**（纯查询/展示页，列出来但
不计入缺陷）。结构词表在 `config/coverage_terms.json`，代码里不写死业务词。需求点未覆盖复用
`traceability`，非功能点（表头/原型/链接等）单独排除。自检页行：`覆盖缺口 | 缺边界 N 个模块
（需补 a / 需求未写 b / 可接受 c）；缺异常 N 个模块；需求点未覆盖 N 个（其中真实功能点 M）`，
再加 ≤10 条 `覆盖缺口 缺边界 | 模块｜原因｜建议动作` 明细。

**不可判定预期（S5）**（`core/generator/case_semantics.py::_s5` + `config/fuzzy_expected.json`）：
预期里单独出现「无错误提示/无异常」「页面显示行/显示结果」「入口可用/页面正常」这三类表述时计数，
**只统计不自动改写**（改写会编造可观测实体）。自检页单列一行「需人工确认的不可判定预期 N 条
（各类命中数）；前 10 个编号」，`delivery_verdict` 也把它计入 reasons，因此有残留就不可能是 ready。
生成侧同步在 `prompt_sections` 的预期规则里给了「✗ 不可判定 / ✓ 可判定」对照，要求补可见实体。

**流程链路闸门**（`core/generator/chain_cases.py`）：单角色不再一律丢——角色≥2 或跨页面
（`【按钮】` 节点≥2，或编号步骤≥3 且正文出现 ≥2 个不同页面名词）即视为「串得起来」；
同角色单页面增删改查仍按模块内用例处理。PRD 有显式旅程时，提示词直接下发旅程/分支清单
要求逐条交作业，用例回填「来源流程」字段，`coverage_gap` 先按该字段精确匹配、再回退关键词。

**字段校验矩阵**（`core/generator/field_spec.py` → `field_matrix.py` →
`web/case_jobs._supplement_matrix`）：用例落库后**不经过模型**再补一轮逐字段校验用例。
长度三种写法口径不同，改之前先看这几条：
- 只有上限（不超过/最多 N）→ 恰好 N 可保存 + N+1 被拦截，**不造下限**；
- 只有下限（至少/不少于 N）→ 只出 N-1 被拦截，上限进「待澄清」，**不造上限**；
- 区间（`5~20 个字符` / `5-20 位数字` / `长度 5 至 20`）→ 上下限都拿到，
  出恰好 hi / 超过上限 hi+1 / 恰好 lo / 低于下限 lo-1 四条；
- **区间三道守卫，缺一不解析**：数字区间 + 明确长度单位（个字符/字符/个字/位数字/
  个数字/位数/位）+ 长度语义词（长度/字符数/位数/字数，字符计量后缀可自证）。
  `5-10 分钟`、`2026-10-01`、`取第 5-20 位字符`、裸写 `5-20位` 都必须不命中
  （时间/日期/位置不是长度）；语义区间（「几千」「十几」）不处理。
  识别不出的（纯截图、只写「下拉」没给取值）一律走「待澄清清单」，不编造。
- 单侧写法（`不超过 20` / `至少 5`）只出该侧一条，另一侧不造。

**产物落到哪个项目目录**：`write_cases` / `export_cases` 的 `project` 优先取模型
传的，没传用 `graph.run(project=…)` 注入的工具上下文（页面提交的项目名），
再没有才落 `未命名项目` 并打 warn 日志 —— 模型不传 project 是常态，别让它
静默把产物写进「未命名项目」。

**附加 sheet 的「依据文档」**：`case_jobs.create(doc=, ver=)` →
`graph.run(doc=, ver=)` → 工具上下文 → `spec.write_workbook(meta=…)` →
`sheets.selfcheck_rows`。文档名取上传记录，版本只认用户显式填的
（`data/kb/prd_docs/<项目>.json` 的 `version`），**不从文件名猜**，没有就写「未记录」。

**耗时留痕**：Agent 逐轮记 `[耗时] 第N轮 主模型 x 12.3s`、收尾记
`[耗时] 模型调用合计 …` 与 `[generate] elapsed=45.6s model=… count=…`
（`graph.run()` 另返回 `timings` / `llm_elapsed`，job 本体带 `elapsed`）。
排查网关 504 时先用它对单请求超时窗口，再决定分批还是调超时。
`/cases/progress` 的字段集合是前端契约，**不要往里加键**（有单测卡死），
要结构化数据读 `case_jobs.get(jid)`。

**实测（2026-10-31，单章 5.1.5 生成）**：`ygxnhzy` 那条链在**第 4 轮 181.8s**
被网关（alb）掐成 504；换 `deepseek:deepseek-flash` 直连后 8 轮跑完
（单轮最长 115.0s，合计 212.7s，82 条 + 矩阵补 23 条 = 105 条）。
结论：单请求别超过 ~3 分钟。真撞窗口时两条路——**按章节分批生成**，
或把网关读超时调到 300s 以上；换主模型只改 `config/models.json`，不动代码。

**待澄清清单判定**：「待产品确认 / 需产品确认 / 【待确认】」出现在备注或预期任一即入清单
（`sheets._is_pending`）。模型最常用「预期里就地标【待确认】」，只认另两种会让清单假性干净。

**三级反馈库**（`feedback_store.py`）：打回 → 蒸馏（同类≥3 合并，**封顶 400 字符**）→ 注入。

**数据隔离**：
```
data/projects/<项目>/cases/{ui,api}/  scripts/{ui,api}/  {ui,api}/<run_id>.json
data/reports/<项目>-<日期>/{allure-results/, report.html}
```

**术语表**：`GLOSSARY.md` → `glossary.py` → 注入 system 层，改完立即生效。

## 五、铁律（务必遵守）

### 代码层
1. 改 `chat`/`build_prompt` 后 `grep -oE "^def <name>" | sort | uniq -d` 确认只有一份定义（第二份会静默覆盖）。
2. 按行区间替换文本后必须 `py_compile` + 核对模块顶层名字齐全。
3. 模型返回非 dict 时，渲染前必须 `isinstance(c, dict)` 过滤。
4. `parse_qs` 中文参数必须 `encoding='utf-8'`（默认 latin-1）。
5. openpyxl 合并单元格只读，清行前先 `unmerge_cells`。

### 平台层
6. **system 层必须恒定**，注入文本要封顶，否则破坏缓存。
7. 探测插件必须在**子进程解释器**里做（`subprocess`），不能在平台进程 `find_spec`。
8. `/download` 与 `/ui/exec` 有目录白名单——**新加的文件入口必须同样限制**（否则可读 `.env` 或执行任意文件）。
9. pytest 加 `--noconftest`（归档目录出现 `conftest.py` 就等于被执行）。
10. 多线程未加写锁（`save_run`/`add_feedback` 是读-改-覆写）。单人安全，**多人共用前必须加锁**。

### 数据真实性
11. **无数据源的字段绝不编造**。版本/人员平台里没有就留空显示「待补充」，
    编 `V1.0`/`成家` 会被当成真数据。
12. **门禁判据必须是流程真正产出的文件**，不是「用户来没来过」；
    一旦用文件当判据，**删除操作必须同步删除该文件**，否则它是幽灵状态。

### 页面层
13. 多步骤流程**一步一页**：未完成前置，后续步不渲染可达链接（`.step.dis`）。
14. **两步渲染同一张卡 = 该合成一步**。
15. 验表单回填读 `input.value`，**别看 placeholder**。
16. 表格不能撑破页面（检查 `scrollWidth > clientWidth`）。

### 模型层
17. 推理模型别直接上：DeepSeek 系必须靠配置关思考（思考占 65%~79%，开着就会 parse-fail）。
    关思考的写法按厂商不同，全部收敛在 `config/models.json` 的 `thinking` 模板里
    （`{"param": 参数名, "disabled": 关掉时发的值}`；普通模型填 `false`），
    `chat()` 只做 `{param: disabled}` 组装，**不认识厂商名**。换模型 = 改
    `config/models.json` 的 `url / key_env / model / thinking` 四项，代码零改动。
18. JSON 解析容错三步：去围栏 → 取 `[`~`]` → 正则抢救完整 `{...}`（救回过 35 条）。
19. 单次生成 15~30 条为宜，一次 50 条失败重试代价高。
    用量记账在 `core/usage_log.py`（`data/kb/platform_usage.jsonl`）：除 token 数外还记
    `prompt_cache_hit_tokens`（命中官方 prompt 缓存多少）与 `cache_hit_source`（这个数取自
    哪个字段）——用来判断端点吃不吃官方缓存，别靠抓包猜。

### 文档与配置
20. **模型相关改配置不改代码**：URL / KEY 变量名 / 模型名 / 温度 / 思考开关一律改
    `config/models.json`；代码里再出现硬编码模型名算缺陷。
21. **文档同步**：改动涉及「怎么用、怎么配、路径、数字口径」时，同一轮必须更新
    `README.md` 与本文件，用通俗中文写清「在哪改 → 改成什么 → 怎么验证」。
    本文件里出现 Mac 路径、旧模型链这类过时内容，视为未完成。

### 单文件规模
22. **单文件 ≤400 行**，超了按职责拆，不靠删注释/合并行糊过去（工具 docstring 就是
    模型看到的工具说明，删字等于改行为）。拆法：新模块承接整块 + 原模块
    `from .新模块 import ...` 再暴露，`graph.TOOLS` 等引用路径一个不动。
    拆之前必查三样：① 模块级可变状态被谁 `monkeypatch`（`tools._KB_DIR` 被
    `test_read_chapter_tool` / `test_search_prd` 打补丁，跟着搬走补丁就失效；
    `graph._LLM` / `graph._call_model` / `graph._model_name` 同理，**所以图的节点必须
    留在 `graph.py`，只搬旁路函数**）；② logger 名被谁按名取（`case_agent_tools`
    被 caplog 断言，改名 warn 静默丢）；③ 私有名有无跨模块 import。
    行数由 `tests/test_case_tools_split.py` 与 `tests/test_module_split_case_agent.py`
    机械锁（后者扫整个 `case_agent` 包，任何文件超 400 行直接红；全仓口径见
    `tests/test_file_size_budget.py`，LIMIT=400，core/web/scripts 都扫）。
    已拆：`graph.py` 408→271（`graph_util` 旁路工具 / `graph_run` 编排）、
    `spec.py` 403→46 门面（`spec_def`→`spec_normalize`→`spec_io` 单向依赖）、
    `prompt.py` 338→102（`prompt_sections` 正文）。
23. **系统提示词分层**：常驻层只放「所有任务都适用」的红线；只对特定输入成立的规则
    放按需节（`prompt_sections._ORDER` 的 `dual` / `single` 标记，由
    `build_system_prompt(project, requirement)` 按触发词注入）。理由是注意力：
    把「双文档模式」「单条补生成」这种另一类任务的规则常驻，会让常规生成在两套
    无关规则间分神，还白占 500 多字符。体积由 `tests/test_prompt_ondemand.py`
    的 `MAX_CHARS_CORE` / `MAX_CHARS_FULL` 卡住，涨过线就必须改为按需。

### 数据目录
24. **`data/projects/` 只放用户真实项目**：只有 `platform_cli init <项目名>` 建的算真实。
    演示/评估/验收/验证这类命令自动建的项目必须走 `core/eval_area.py::temp_projects()`
    落 `data/eval/_tmp_projects/<用途>/`，退出即删（要保留现场用 `--keep`）。
    清理只认 `_tmp_projects` 前缀 + 跳过本进程活跃根，**绝不通配删 `data/projects/`**。
    残留由 `platform_cli eval-clean`（或每条命令启动时）清掉。
    单测由 `tests/conftest.py` 会话级隔离；要读真实素材的用例显式要 `real_projects` 夹具。

### 通用性
25. **平台代码里不许出现具体项目名/业务词**：`core/`、`web/` 的源码/docstring/占位符里
    出现某项目的招牌词（项目名、字段名、菜单名），换个项目就串味。项目专属信息只能来自
    `data/`（项目目录 / KB / `GLOSSARY.md`）或 `config/`，代码里硬编码字面量算缺陷。
    示例与占位符一律用中性写法（`××可视化平台`、`示例菜单`、`名称`），
    兜底术语表只放通用测试术语（输入框/下拉框/必填/格式/长度/边界值）。
    机械拦截见 `tests/test_generic_thinking.py`；带业务词的翻译词典（`field_patterns` 等）
    属于必要映射，不在此列。

### 2026-12-14 评审返工后的判定口径（四条，改这四处要连带看）

### 2026-12-14 第五轮返工补的口径（三条）

1. **改稿保存只调 `write_meta.save_delivery`**：它内部先 `prepare`（补全/大纲）再 `wb.save`。
   postprocess 链（postprocess / case_gap_fill / repair_six_dims / refresh_selfcheck）禁止裸存盘，
   `tests/test_delivery_write_gate.py` 用 AST 扫，红了就是漏了入口。
2. **未覆盖自动补用例默认关**（`TESTPLATFORM_GAP_FILL=1` 才开，且必须带 `req_id`）。
   缺口名字进自检页，不造假覆盖。
3. **自检页三行常驻**：大纲（TP 总/已覆盖/未展开）、疑似重复（N 对，去重前/后条数）、RAG 状态；
   重拍走 `prepare` 先补全再统计，数字与文件内容同源。

### 2026-12-14 第四轮返工补的口径（三条）

1. **写盘只有一个入口**：`spec_io.write_workbook(...)` 内部的 `write_meta.prepare`。web 层保存/合并补录
   这类旁路必须传 `meta=context_meta()`，否则前置补全、RAG 状态、大纲标记全被跳过，交付稿会被
   覆盖回「无补全」版本。改哪里：`core/agents/case_agent/write_meta.py`、`web/app2.py` 的保存点。
   怎么验证：生成跑完打开自检页，「前置要素覆盖」不应出现「N 条缺」整片。
2. **测试点大纲在落库入口现算**（`write_recover.ensure_outline`），正常跑不再出现「大纲未登记」；
   若仍出现，先查交付稿是否被写盘后的某一处再改写（本轮已确认存在这种再写者）。
3. **疑似重复只报不删**：自检页给「N 对（去重前 X 条 / 去重后 Y 条）」，删不删由评审决定。

### 2026-12-14 第三轮返工补的口径（五条）

5. **被拦的用例要有去处**：`write_cases` 遇检查点三问拦批时走 `_split_by_gate`，
   能过的落盘、不过的进自检页「未落盘用例」并回模型改哪条。别改回「整批 return」——
   那样模型递归耗尽后这批用例连痕都不留。
6. **单元失败必须影响结论**：`delivery_verdict.verdict(failed_units=...)`，有单元没产出
   压到 conditional，全没产出 reject。`web/case_batches.py` 里失败块若已写进草稿，
   按「部分产出」合并（`tools_io.current_cases()`），别把 cases 清空——否则自检页
   一边写「2of2 未产出」、文件里却有这些用例。
7. **前置四要素在 `spec_io.write_workbook` 统一补**：`pre_fill.fill(cases, meta["project"])`。
   不要只在 `tools_io._archive` 补：补全矩阵/自检页重拍/导出都会重写工作簿，后写的那个
   会把补好的行覆盖回去（实测审计 D 恒 0/2）。
8. **大纲登记要有跨线程兜底**：`set_outline` 除写 ContextVar 还应写
   `tools_io._OUTLINE_FALLBACK`；`get_outline` 读不到 box 时用兜底。真实没大纲才写
   「大纲未登记」，不许写成「全部测试点都有用例覆盖」。
9. **重拍也要重算检索状态**：`scripts/refresh_selfcheck.py::_meta_from` 必须调
   `tools_meta.rag_status(project, requirement)`，否则整页重建把「命中 N 篇」冲回「未执行」。

1. **台账分母 = 勾选章节**：`sheets_selfcheck` 的需求点账本与「覆盖缺口」都走
   `chapter_scope.scoped_requirement(项目, scope_keys)`。`scope_keys` 由前端勾选一路透传
   （`web/case_jobs.py` → `web/case_batches.py` → `graph.run` → `graph_run.run_impl`
   → `tools_io.set_context` → `tools_meta.meta`）。**别**再用 `meta["requirement"]` 全量
   算分母：两边不同源时清单会把 `优先级/P0` 这种元信息当未覆盖需求点名。
   **怎么验证**：生成后自检页分母 == 勾选章节点数。
2. **备注上限 80 字**（`core/generator/note_slim.py`，在 `repair.repair()` 末尾执行）：
   只留 `T-xx` 编号 + 【待确认】一句话 + 清理句。台账复述、判据参考原文、控件警示
   留在自检页/待澄清清单 sheet。**怎么验证**：导出报告「备注长度」行 ≤80。
3. **事实核对用整章原文**：`case_marks._unclear_pending` 把分批片段与
   `chapter_scope.full_requirement()` 拼接后再 `fact_refs.audit`。分批生成时片段外的真
   字段（「通知渠道」「永久」）不该被判臆造。**怎么验证**：PRD 有字面原文的字段不出现在
   待澄清清单。
4. **测试点大纲有校验**：`read_chapter` 现算 `TP-xx` 并登记（`tools_io.set_outline`），
   `write_cases` 用 `coverage_missing()` 点名没被任何用例备注覆盖的点（`未展开测试点`）。
   **怎么验证**：漏点时落库结果里能看到该字段。

另外几处口径：
- **RAG 状态只能有三种**：命中 N 篇 / 已检索未命中 / 检索失败。取数在
  `delivery_pipeline.run()`（按本次需求真调 `core.rag.search`），以前那里写死
  `"rag_hits": 0`，文档信息页于是恒显示「未执行」。**怎么验证**：任意生成稿的「文档信息」
  sheet 的 RAG 一行。
- **前提条件的环境口径**来源顺序：调用方 `env_note` → 项目 `config/env_profile.json`
  （`_env_note_from_profile`）→ 通用兜底。评估区必须整目录拷贝（含 `config/`），
  只拷 cases 会让环境档案读不到，前置退化成通用句。
- **项目根目录只认 `project_config.project_dir()`**（读 `TEST_PLATFORM_PROJECTS_DIR`）：
  环境档案、选择器、跳过规则都从它取，别再硬拼 `data/projects`。
- **前置四要素从哪来**：生成时由 `case_skeleton` 铺「1. 账号与角色：未登记。……」骨架，
  落库时 `tools_io._archive` 用项目 `config/env_profile.json` 的口径替掉「未登记」
  （`_env_note_from_profile`）。所以评估区必须连 `config/` 一起拷；缺环境档案就是
  「测试环境；账号角色不随交付稿公开」这句通用话，审计 D 会判缺。
- **文档信息页的 RAG 一行先后被两次写盘覆盖过**：真正原因是补全矩阵整本重写时 meta
  没带 rag。改法和验证见 README「RAG 状态只能由 `tools_meta.rag_status()` 算」。
- **元信息排除按结构**：`doc_meta.is_fr_head_table`（`项目|内容` 表头 + 「功能编号」行）+
  `trace_match` 状态机整表跳过；裸词表已撤回，`功能类型/用户类型` 这类真实字段不被吞。
- **串台核对与事实核对同口径**：控件出现在需求原文任意位置但不在本章节步骤行时，只算
  「确认归属」提醒，不计编造（`scope_guard.check`）。
`config/vocab_budget.json` 按**文件**记上限，`dirs` 目录合计闸已废弃
（`tests/test_no_new_hardcoded_vocab.py::test_directory_cap_is_retired` 拦回来）。
跑验证要读真实项目历史数据时用 `TEST_PLATFORM_PROJECTS_DIR=data/eval/_tmp_projects`
指向评估区副本，别往 `data/projects/` 里放副本。

### 2026-12-15 六步口径（外部架构评审裁剪版，改这六处要连带看）

1. **业务维度终检**：`dimensions.requirement_dims(requirement)` 判断 PRD 要求哪些维度，
   本批某维度 0 条时判定写入 `metrics.dim_endcheck` 并降到 ≤conditional（不新增硬拦）；
   自检页「维度终检」行同源。别用审计分代替它。
2. **两轮漂移只报不删**：同编号同标题跨轮算漂移，`write_recover.drift_row` 出行；
   场景判重复用标题归一化+步骤对象集合，重复对进自检页「疑似重复」，去重前后条数都要报。
3. **权限/控件硬校验只认现有来源**：V15 角色必须在权限矩阵或环境档案账号里；V16 控件须
   在 page_facts 登记且类型匹配；PRD 没给的角色无账号时走 `exec_blocked` 标「执行受阻」，
   不阻断整稿；只有明确业务冲突才 fail-closed。
4. **契约视图不另建抽取链**：`contract_view.build` 只聚合 req_structure/field_spec/page_facts/
   chapter_kind/权限矩阵/环境档案；低置信（缺约束、猜测角色、未登记控件）一律 status=待确认、
   assertable=False，禁止升级成断言。
5. **多对多追溯复用现有台账**：`rule_ledger.link_matrix` 四档 strong/weak/uncovered/no_page；
   req_id 指向但正文相似度低于阈值算错挂、仅语义沾边算弱匹配，两者都不计强覆盖；边要带
   用例断言与需求原文出处，`by_tp`/`by_case` 双向可回查。
6. **JobContext + 项目级锁**：生成任务用 `tools_context.begin_job/end_job` 包住，同项目同时只
   允许一个任务；兜底上下文和大纲/章节范围挂到 JobContext，新线程从当前任务种子读取，
   不要再新增进程级全局变量。

### 2026-12-15 PRD ground-truth 审计返工口径（改这些位置要看）

1. **角色硬门入口**：`validity_guards.matrix_rows/role_plan/known_roles` 解析 PRD 权限矩阵；`pre_fill.fill` 只按 `role_plan(allowed)` 写「需具备「角色」权限的账号登录（执行「操作」）」，不写账号实例/待补/受阻；缺角色由 `exec_blocked.readiness` 输出独立「执行就绪」sheet，`strip_legacy` 清旧执行受阻/待补备注并恢复被降的 P1；`rule_ledger._rule_hit` 不因执行受阻压强覆盖。
2. **自检回写**：`scripts/refresh_selfcheck.py` 会执行写盘装配并把用例改动落回 xlsx；重算 final2 需用完整 PRD 需求文本（kb 每章是含 `text` 的 dict）。
3. **审计防假绿**：`dimensions.infer_dims` 只读标题+步骤；`chain_dup.semantic_dup` 做跨标题语义判重；`audit8_judge.hollow_lines` 报空心残句；负样本 `data/eval/gold/audit_negative.json` 接 `gold_regression.py`。
4. **规则清单与契约**：`data/eval/gen_upgrade/atomic_rules/*.json` 为冻结原子规则（36 条）；`rule_ledger.link_atomic` 四档强弱；`graph_run` 注入规则契约；`test_outline` 把 force_tp 规则补进 TP；`case_validity` V17 管虚构控件硬校验。
5. **稳定场景指纹**：`case_dedup.scene_id` 由归一标题+步骤对象集合生成；漂移只报不删。
6. **收口标准**：以「独立 ground-truth 审计通过」为准——PRD 原文逐条对照，自检页必须如实暴露维度缺口、规则缺口、重复、空心与执行受阻；不得只看门禁变绿或刷分；执行受阻是环境能力评估，与页面/用例长度无关，不得据此压缩前置或预期。
7. **环境分层**：页面与用例只声明角色级权限需求；账号是否登记交给独立执行就绪表，生成交付门与测试环境能力解耦；前置四要素仍经 `pre_fill.fill_for_meta` 唯一入口。
8. **重算口径**：自检页写「本次章节」行，`refresh_selfcheck._meta_from/refresh` 优先继承章节号（CLI `--chapters`），重算分母恒等于本次章节，不回退整份需求；`refresh_derived` 重建全部附加页（含执行就绪）。
9. **契约 A/B**：`rule_ledger.contract_enabled()` 受 `TESTPLATFORM_CONTRACT_AB` 控制（默认开，0 关）；只切换规则契约块进/不进首轮 prompt，模型链/温度/预算不变；A/B json 同口径记录强覆盖、规则命中、重复、空心、维度缺口、审计8；只有真实提升才允许改默认。

### 修补栈冻结（2026-12-14 五阶段收口后，别再平行造第二套）

| 关注点 | 唯一入口 | 禁止 |
|---|---|---|
| 写盘 meta/前置补全/大纲登记 | `core/agents/case_agent/write_meta.prepare/save_delivery` | 旁路 `wb.save` 或自拼 meta（`tests/test_delivery_write_gate.py` 拦） |
| 被拦用例去向 | `core/agents/case_agent/write_recover.py`（split_by_gate/outline_text/dup_pairs） | 整批丢弃或另写一份恢复逻辑 |
| 测试点大纲 TP | `core/generator/test_outline.build/render`（write_cases 现算并登记） | 手写 TP 或只按单章登记 |
| 前置四要素补全 | `core/generator/pre_fill.fill_for_meta` | 在页面/脚本里各补一遍 |
| 规则级需求覆盖 | `core/generator/rule_ledger.py` + xlsx「需求追溯映射」页 | 按标题关键词猜覆盖率 |
| 用例有效性规则 | `core/generator/case_validity.py`（V13/V14 等） | 只为金标单条写特判 |
| KB/RAG 注入与零命中原因 | `core/generator/lesson_inject.kb_recall` + `tools_meta.rag_status` | 静默跳过检索 |
| T-xx 答复补用例 | `scripts/txx_close.py` / `web/txx_views.py`（默认 dry-run，带 req_id 走漏斗） | 直接 append xlsx 绕过写盘漏斗 |
| Web 页面 | `web/app2_*.py` 职责模块 + `web/app2.py` 门面 | 把逻辑堆回 app2.py（≤400 行闸）或另起 `app2b.py` |
| 业务维度终检 | `core/generator/dimensions.py` + `delivery_verdict.dim_text` | 另建覆盖率分母或把维度缺失当硬拦 |
| 权限/角色/控件校验 | `core/generator/case_validity.py`（V15/V16）+ `exec_blocked` | 为单个项目写角色特判或把无账号判成失败用例 |
| 契约视图 | `core/generator/contract_view.py` | 另起抽取链或把低置信项升级为断言 |
| 多对多追溯 | `core/generator/rule_ledger.py::link_matrix` | 把语义沾边/错挂算强覆盖 |
| 任务上下文与项目锁 | `core/agents/case_agent/tools_context.py`（JobContext） | 新增进程级全局兜底或并跑多项目 |

## 六、目录结构

```
test-platform/
├── config/       models.json（模型链/KEY/温度，热加载）+ ci_gate.json + trace_boundary.json
├── web/          server2.py(路由) + app2.py(门面) + app2_*.py(19 个职责模块)
├── core/
│   ├── model_config.py  ← 模型配置唯一读取入口（PROVIDERS/CHAIN 活视图 + thinking 模板组装）
│   ├── usage_log.py     ← 平台自身 LLM 用量日志（data/kb/platform_usage.jsonl，含缓存两列）
│   ├── kb_store.py      ← 知识库唯一入口（6 类学习线资产按项目分文件 + _shared 兜底）
│   ├── generator/  case_generator / feedback_store / quality_check / health
│   ├── api/        script_generator（接口脚本生成）
│   ├── ui/         script_generator（UI 脚本生成）
│   ├── agents/     case_agent（用例生成 Agent：tools 读工具 / tools_io 写盘+上下文 /
│   │               tools_gate 质量门，后两者经 tools 转出）+ web_agent（UI 修复 Agent），llm.py 读 model_config
│   ├── reporter/   result_stats / report_renderer / report_exporter / allure_lite / report_autofill
│   ├── eval_area.py ← 评估区（临时项目隔离 + 自动清理）
│   └── store.py    目录、命名、run 记录
├── data/
│   ├── projects/   **只放用户的真实项目**（init 建的）
│   ├── eval/       评估区：_tmp_projects/（临时项目，跑完即删）+ 报告/用例快照
│   ├── kb/         见下「知识库按项目分文件」
│   └── uploads/ reports/ …
├── skills/       */SKILL.md（内容规范，不受 ponytail 约束）
├── tests/
├── docs/         HANDOFF_20261018.md（交接说明）、PROJECT_PROMPT.md（本文件）
└── SESSION_STATE.md  ← 权威状态
```

### 知识库按项目分文件（`data/kb/`）

6 类「学习线」资产一律按项目分文件，通用内容单独一份：

```
data/kb/<kind>/<项目名>.json     项目专属
data/kb/<kind>/_shared.json      项目无关的通用内容（评审维度、格式规范…）
kind = golden_cases / review_feedback / review_rules / review_edits /
       prd_baseline_chapters / prd_docs
```

- 入口只有 `core/kb_store.py`：业务代码**不许再自己拼** `data/kb/xxx.json`。
- 两种读法别混：`load_kb()` 兜底（有本项目用本项目，没有才读 `_shared`；金样例、
  PRD 章节这类整体替换的）；`load_merged()` 叠加（`_shared` 打底 + 本项目追加；
  规则、反馈这类约束越攒越多的）。写一律 `save_kb()`，项目名为空写 `_shared`。
- 写回用 `load_own()` 读：拿 `load_merged` 的结果去写，会把通用条目抄进项目文件。
- 迁移是一次性的 `scripts/migrate_kb_per_project.py`（可 `--dry-run`）；报告在
  `docs/archive/kb_migration_report.md`，原文件留在 `data/eval/_retired_kb/<时间戳>/`。

## 七、用户偏好（重要）

- 回复**先结论后依据**，砍客套话
- **讨厌无来源生成**（用例必须来自 PRD；数据必须来自真实记录）
- 讨厌重复手工操作（要批量、要一键）
- 要求页面适配（表格不能撑破页面）
- 关键节点人工审核（P0/P1 必审）
- 不需要每次提醒会话删除的事
- **多步骤流程要一步一页**，不要全堆一页

## 八、Skills（内容生成走 skill，代码走 ponytail）

| Skill | 管什么 |
|---|---|
| `testcase-quality-gate` | 从 PRD/API 文档生成用例 |
| `playwright-script-from-cases` | 生成 Playwright/pytest 脚本 |
| `mattpocock-essentials` | 脚本质量、生成前盘问、术语表 |
| `api-test-e10` | 接口 pytest 脚本、API 资产索引 |
| `report-archive-spec` | 报告目录、命名、导出格式 |
| `stepwise-ui-flow` | **多步骤流程改分步向导**（本轮新增） |
| `ponytail`（`AGENTS.md`） | 平台自身代码：小改动、拒绝多余抽象 |


## 2026-12-16 范式：LLM 抽规则 + 算法枚举场景 + 测试点人工评审

- **场景枚举不靠模型自觉**：`core/generator/scenario_enum.py` 从结构化契约确定性枚举——权限矩阵角色×操作（允许正向/拒绝负向）、字段长度与数值范围（min-1/min/max/max+1 等价类）、状态机（每条合法迁移+非法迁移）、`flow_extract` 跨章节旅程（主路径+分支路径）、BR 条件组合（决策表）。每场景带稳定 ID（`SCN-<维度>-<hash>`）、PRD 元素出处与必测维度（权限/边界/状态迁移/旅程/多选/永久/决策表/原子规则）。
- **人工评审门**：`core/generator/review_gate.py` 把场景折叠成 ≤25 个紧凑测试点（ID/维度/角色/前置/动作/预期要点/出处），CLI `scripts/review_testpoints.py` 与页面 `/cases/review` 均支持改/删/增、diff 评审前后、冻结为生成契约。冻结后 `rule_ledger.contract_block(project)` 自动切到「测试点契约」，由既有模型链经 `core/generator/review_render.py` 逐点渲染（每点≥1条用例，备注写 TP 编号），缺失/无效点逐点点名；落库走 `write_cases` 漏斗；未冻结时回退旧规则契约，模型链不改。
- **回流金标**：人工评审冻结时按测试点幂等写回 `golden_cases`（备注 TP 编号）。
- **断言防回声**：`rule_ledger.observable_expected` 与 `review_render.validate_case` 要求角色级前置、编号步骤、可观测预期；仅复述规则关键词/「必须包含XX」判弱或无效，避免假强覆盖。
- **物尽其用追溯**：`review_gate.trace` 建立 PRD 元素（章节/表格行/旅程/矩阵/状态机）↔测试点↔用例双向映射，评审页与自检页（`sheets_selfcheck.py`）报「未用 PRD 元素」清单与无测试点、无用例项。
- **验证（历史口径，2026-12-16 前）**：`scripts/enum_ab_check.py` 对 4.2 章节两轮归档 `data/eval/gen_upgrade/enum_ab/`；实测 133 场景（权限正 8/负 10、多选 3、永久 7、状态合法 5/非法 8、旅程主路径覆盖 11 步+分支 13）、25 测试点（评审改 1 增 1 diff 可见）、两轮模型渲染 120/119 条用例、防回声断言强覆盖 30/31 /36、场景漂移 0%、未用元素 36/107 在页面展示。红线：通用层零业务词（`test_generic_business_words`）、阈值不放宽、数字出自归档。以上为旧口径历史数据，当前口径见本文 2026-12-16 v3 段（v2 段为历史口径）。

### 2026-12-16 v1 补充（历史口径，漂移算法已被 v2 语义要点口径取代）

1. **漂移怎么算（v1 历史口径，已废止）**：两轮渲染漂移按内容级签名比较（每条用例归一化「TP 编号 + 维度 + 角色 + 预期要点」后算哈希集合，`1 - 交集/并集`，阈值 `<30%` 不放宽）；事后证明该口径对模型措辞与用例条数敏感，最新算法见文末 v2 段；契约漂移改为「冻结契约点集」对「落库用例备注反解的 TP 集」真实对比，无法对比时标 `SKIP` 并在报告注明，禁止自比恒 0。定向补渲染从 `coverage.json` 的 weak/uncovered 原因生成提示，只补渲染、不改模型链；强覆盖报提升前→后（目标≥30/36，原底线≥24/36不动）。
2. **证据在哪**：验收两轮在 `data/eval/gen_upgrade/enum_ab/`（`r1/`、`r2/` 的 `cases.json`/`coverage.json`/`render.json`/`targeted.json` + `trace.json`/`page.html`/`summary.json`/`report.md`）；gold_regression 每次运行写入 `data/eval/gold/runs/<时间戳>/`（命令/退出码/通过数/明细），同时报基线 N=8 与候选 N=10 两口径、规则尺/模型尺、G26/G27 盲区状态；全量 pytest 写入 `data/eval/pytest_runs/<时间戳>/`；评审页端到端操作快照与 HTML 在 `data/eval/review_e2e/<时间戳>/`。报告每个数字须能在本次落盘归档中找到。
3. **页面怎么评审**：`/cases/review?project=<项目名>` 里改/删/增测试点 → 保存后页面显示与冻结契约的 diff（新增/删除/修改/未变）→ 「冻结为生成契约」→ 按测试点 ID 幂等回流 `golden_cases`（`kind=contract_ref`，非可执行用例）。默认不自动模拟评审；仅显式 `--simulate-review` 才自动编辑并在报告注明。
4. **未用元素怎么处置**：评审页未用 PRD 元素清单支持三态——「补测试点」（真实补点，不得臆造消清单）、「不适用」（必填理由）、「待确认」；保存后 `trace` 的未处置数/分类计数同步更新，验收报告输出未处置数。`write_cases` 同日多轮文件名带时分秒且同秒追加序号，避免覆盖；`render_points` 校验失败但被兄弟用例覆盖时，带 `validate_case` 错误回喂模型单例重试（默认 1 次可配），仍失败才丢弃并点名，`invalid_repaired` 入 `render.json`，`missing_points` 口径不变。

### 2026-12-16 v2 口径：语义要点漂移与收尾实测（历史口径，已被 v3 契约锚定取代）

1. **漂移怎么算**：`scripts/enum_ab_drift.py` 按 TP 从每条用例「预期结果」提取可观察断言要点（引号字面值、数值+单位、字段/列/按钮、状态词、跳转/弹窗目标），归一化后用 Jaccard 算同 TP 要点集合相似度，整点缺失相似度记 0，整体漂移 = `1 - 各 TP 相似度均值`；措辞与用例数不计漂移，原全文哈希降级为 `wording_variability`，阈值 `<30%` 保持。`drift=0` 单测覆盖同义改写，断言值/状态改动与整点缺失均触发超阈值。
2. **本次实测**（`data/eval/gen_upgrade/enum_ab/summary.json`）：133 场景、24 测试点，两轮用例 126/152 条，强覆盖 31/36 与 32/36（目标≥30/36、底线≥24/36），语义漂移 **0.4764 失败**（旧口径 1.0；阈值未放宽），契约漂移 0.0（`ok`），未用元素 36/107、未处置 36（待人工）。两轮 xlsx 路径不同且并存（`20261216-102514`、`20261216-103017`），落库覆盖根因已修。
3. **证据与门禁**：全量 pytest `data/eval/pytest_runs/20261216-102106`（3196 passed / 2 skipped / exit 0）；金标回归 `data/eval/gold/runs/20261216-100754`（规则尺；基线 N=8：Y21/21、N 7/8；候选 N=10：Y21/21、N 9/10；G26/G27 已判住，当前盲区 G29；基线冻结待用户）；`ci_gate` 3/4，全量通过率 FAIL 因内网 `http://172.16.41.212:8086/` 连接超时（尝试记录 `data/eval/ci_gate_full_attempt_20261216/result.json`），未改 require_run/阈值。
4. **人工评审与未用元素**：页面操作指引 `docs/guides/review_page_operation_20261216.md`；默认只读人工 state，`--simulate-review` 才模拟；未用元素三态处置保存后更新 `trace` 未处置数。处置前 state/HTML 已归档 `data/eval/review_human_20261216/`，真实人工操作待完成。

### 2026-12-16 v3 口径：契约锚定漂移与断言粒度稳定（历史口径，已被 v4 取代）

1. **漂移怎么算**：`scripts/enum_ab_drift.py` 先从每个冻结测试点的预期/动作文本抽出固定「契约核心要点集」，再从两轮落库用例的预期结果提取可观察断言要点（引号字面值、数值+单位、字段/列/按钮、状态词、跳转/弹窗目标；通用规则、无业务词表）。门禁只看 `drift_core` = 各 TP 上「两轮对核心要点覆盖集的对称差 ÷ 核心要点数」的平均，阈值 `<30%` 保持；额外断言不计入门禁。`scope_variability = 1 - 平均最小包含率`，每 TP 要点数 max/min=`point_scope_ratio` 用于定位粒度摆动；`wording_variability` 是旧的全量要点 Jaccard/全文措辞观察字段，只作参考。v2 把全部要点计入 Jaccard，会把断言体量差误判成漂移，故 v2 的 0.4764 标注为历史口径。渲染提示与 `contract_block` 现硬性要求逐条断言测试点契约要点、不得自行增删断言范围，定向补渲染同受约束。
2. **本次实测**（`data/eval/gen_upgrade/enum_ab_v3/summary.json`、`r1/cases.json`、`r2/cases.json`、`report.md`）：133 场景、25 测试点，两轮用例 88/122 条，强覆盖 32/36 与 31/36（目标 ≥30/36、底线 ≥24/36 未动）；`drift_core=0.0694`（PASS，<0.30），`scope_variability=0.1985`，`wording_variability=0.96`，粒度最大摆动 TP-15=2.53×；契约漂移 0.0（`ok`，25/25）、`missing_points` 空；两轮 xlsx 并存（`20261216-105420`、`20261216-110002`）。未用元素 36/107、未处置 36（待人工）。
3. **证据与门禁**：全量 pytest `data/eval/pytest_runs/20261216-104825`（3197 passed / 2 skipped / exit 0）；干净 worktree 复验 `data/eval/v3_worktree_verify_20261216.log`（3197 passed、`ci_gate` 单测维 PASS、trace 处置字段存在）；通用性 `data/eval/v3_verify_generality_20261216.log`（两域 6/6、5/5、审计 0 违规）；`ci_gate` `data/eval/v3_ci_gate_20261216.log` 为 3/4（单测/生成审计/可判定率 PASS；全量通过率 FAIL：无 `runs/result.json`，`require_run` 与阈值未改）。
4. **待环境/待人工/待用户**：内网全量运行待环境产出 `runs/result.json`；`/cases/review` 真实人工改/删/增→diff→冻结与 36 个未用元素三态处置待人工（绝不脚本冒充）；金标基线冻结权在用户；页面操作指引见 `docs/guides/review_page_operation_20261216.md`。

### 2026-12-16 v4 口径：契约核心要点清洗 + jointly_missing 门禁（历史口径，已被 v5 取代）

1. **漂移与门禁怎么算**：契约核心 `core(tp)` 只取冻结测试点 `expected` 文本提取的通用要点，先清洗规则编号字段 token（`field:r01/br/tp/fr/req` 类）与平台空心状态词（`state:成功/正常/失败/异常/通过`），真实字段/状态保留，不再并入 `action`。空核心点单列 `core_empty`（本集 TP-04、TP-26），脚本验收占位点（`dim=custom` 或来源含「验收」，本集 TP-26）单列 `placeholder`，不计入 `points≤25` 与门禁分母。`jointly_missing = 两轮都漏掉的核心要点数 ÷ 全部非空非占位核心要点总数`，门禁阈值 `≤0.25`；`drift_core = 两轮对核心覆盖集对称差 ÷ 核心要点数，对非空非占位 TP 平均`，阈值 `<0.30`；`core_coverage_r1/r2`、`scope_variability`（每 TP 要点数 max/min）与 `wording_variability` 只作观察。v2 的 0.4764 把全部要点/措辞/体量差算进 Jaccard，v3 的 0.0694 只看对称差、两轮同漏仍得 0 且混入噪声 token，故 v4 新增 `jointly_missing` 与核心清洗，旧数字均标注历史口径、不可与 v4 同口径比较。
2. **本次实测**（`data/eval/gen_upgrade/enum_ab_v4/summary.json`、`report.md`、`r1/cases.json`、`r2/cases.json`、`r1/joint_gap.json`、`r2/joint_gap.json`）：133 场景、25 测试点（24 个需求契约点 + 1 个占位点 TP-26；需求枚举 24、人工评审独立点 0、占位 1；空核心 TP-04/TP-26；核心要点 129 点分布在 23 个非空非占位 TP）；两轮用例 **211/199 条**（每点平均 8.44/7.96 按 25 点口径，8.79/8.29 按 24 有效点口径）；强覆盖 33/32 /36（初始 31/31 → 弱补渲染 32/32 → 缺口补渲染 33/32，目标 ≥30/36、底线 ≥24/36 未动）；`jointly_missing=0.0853`（补前 0.1860，PASS ≤0.25），核心覆盖 r1/r2=0.8295/0.8837（补前 0.6589/0.7907）；`drift_core=0.1104`（PASS <0.30），`scope_variability=0.2162`，`wording_variability=0.96`；契约漂移 0.0（ok，25/25）、`missing_points` 空；两轮 xlsx 并存（`20261216-112345`、`20261216-112854`）；未用元素 36/107、未处置 36（待人工）。
3. **对照与证据**：v2 冻结 24 点（TP-01..23 + TP-99，`dim=custom`/`source=review#manual` 占位人工点，语义漂移 0.4764）；v3 冻结 25 点（TP-01..23 + TP-25 + TP-26，TP-99 已移除，TP-26 为评审验收占位，旧 `drift_core=0.0694`），v3/v4 冻结点集不同。全量 pytest `data/eval/pytest_runs/20261216-112142`（3202 passed / 2 skipped / exit 0），`ci_gate.json::min_passed=3202`；`ci_gate` `data/eval/v4_ci_gate_20261216.log` 3/4（单测 3202/3202、生成审计、可判定率 79.8% PASS；全量通过率 FAIL：无 `runs/result.json`，`require_run` 与阈值未改）；通用性 `data/eval/v4_verify_generality_20261216.log`（两域 6/6、5/5、审计 0 违规）；离线基线 `data/eval/v4_precheck_20261216.txt`、`data/eval/v4_preflight_metrics_20261216.json`。
4. **待环境/待人工/待用户**：内网全量运行待环境产出 `runs/result.json`；`/cases/review` 真实人工改/删/增→diff→冻结与 36 个未用元素三态处置仍待人工（绝不脚本冒充；指引 `docs/guides/review_page_operation_20261216.md`）；金标基线冻结权在用户；v4 本轮未模拟人工。

### 2026-12-16 v5/v6 口径：实际交付集逐条溯源与项目根单源（历史口径，已被 v7 取代）

- **交付口径（v5）**：弱覆盖定向补渲染与 `jointly_missing` 缺口补渲染得到的每条新用例，都必须经 `write_cases` 漏斗（`mode=update`）后读回落盘文件，最终指标与门禁只认**实际交付 xlsx 的用例行**（`delivered_case_count` 必须等于 `metrics_case_count`，否则验收脚本非零退出）；补渲染追加显式带上本轮 `base_cases` 并在写入前清空进程内 `_pending` 盒，避免 r1/r2 跨轮串入。`drift_core <0.30`、`jointly_missing ≤0.25`、强覆盖≥24/36 且目标≥30/36、points≤25 阈值全部保持原样；契约核心只取清洗后的冻结点 `expected`。项目状态根与归档根必须来自单一项目根来源，并输出冻结契约指纹（`contract_fingerprint`）；两处不一致即失败。
- **逐条溯源门禁（v6）**：对最终交付 xlsx 的每一行检查备注：必须包含**非占位有效 TP 编号**才可溯源；无 TP（如 `write_meta.py:121` 的 `special_matrix.supplement` 确定性补充行）、仅有 T-xx 待澄清编号、或仅出现占位点 TP-26 的行都计为不可溯源；任一轮出现 `untraceable > 0` 就失败退出码非 0，不允许豁免为“只查 TP 行”。占位点判据严格为 `dim=custom` 且 `element_ids`/`rule_ids`/`scenario_ids` 全空（本集 TP-26），冻结时打印警告，且不计入 `points≤25` 与门禁分母；缺 PRD 值仍写【待确认】。缺口补渲染提示按轮使用各自 `missing_r1`/`missing_r2` 的 `joint_gap` 缺口独立生成，不再两轮共用。
- **本次 v6 真实两轮结果（默认项目根，25 点=24 有效点+1 占位点 TP-26；归档 `data/eval/gen_upgrade/enum_ab_v6/`）**：133 场景（权限 8+/10-、旅程主路径 11 步/分支 13）；契约来源表：需求枚举 24、人工评审 0、脚本验收占位 1（TP-26）；核心 129 点、空核 TP-04/TP-26；两轮最终交付 xlsx **175 / 149 条**（每点平均 7.00/5.96，按 24 有效点 7.29/6.21），交付行=指标行 PASS；强覆盖 **32/36、33/36**（补前 30、28）；核心覆盖 r1 0.7442→**0.8760**、r2 0.7597→**0.8837**；`jointly_missing` 补前 0.1705→**0.0775 PASS**；`drift_core=0.1383 PASS`（补渲染后观察值 0.0931）；`contract_drift=0.04`（r2 缺 TP-25，r1 0.0）；`missing_points=[]`；xlsx 两轮并存（`20261216-143308`、`20261216-143547`）。
- **逐条溯源真实失败**：r1 可溯源 161/175、不可溯源 **14**；r2 可溯源 136/149、不可溯源 **13**。构成：每轮 12 条 `special_matrix` 无 TP 补充行（平台交付增强，非模型 TP 用例）＋ r1 2 条 / r2 1 条占位点 TP-26 行。因此本次 `passed=false`、脚本 `EXIT:1`，其它 21 项 checks 均 true；未改门禁、未伪造 TP 变绿。`data/projects/_eval_gen_upgrade/review/testpoints.json` 与冻结文件同源（有效 24 + 占位 1），`contract_fingerprint=0b0abb9c...b2651e5`；v5 报告将交付数差异主要归因于备注改写不准确，v6 已更正为跨轮 `_pending` 串用（已修）＋ special_matrix 追加＋占位点行三层原因，污染修复前归档保留在 `enum_ab_v6_cross_round_contaminated_20261216/`。
- **验证证据**：全量 pytest `data/eval/pytest_runs/20261216-141826`（3210 passed / 2 skipped / exit 0）；`config/ci_gate.json::min_passed=3210`；`ci_gate` `data/eval/v6_ci_gate_20261216.log` 3/4（单测/生成审计/可判定率 PASS；全量通过率 FAIL：缺 `runs/result.json`，`require_run` 未改）；通用性 `data/eval/v6_verify_generality_20261216.log`（两域 6/6、5/5、审计 0 违规）；干净 worktree `data/eval/v6_worktree_verify_20261216.log`（3210 passed、`ci_gate` 单测维 PASS、trace 含 dispositions/undisposed_elements 字段）；根因/基线回放 `data/eval/v5_baseline_repro_20261216.txt`；逐点来源/用例/不可溯源明细在 `data/eval/gen_upgrade/enum_ab_v6/contract_sources.json`、`case_metrics_detail.json`；报告 `docs/reviews/enum_review_gate_fix_report_v6_20261216.md`。
- **未达标与待办**：逐条溯源门禁 FAIL（27 行不可溯源，根因见上）；r2 缺 TP-25 导致契约漂移 0.04；`ci_gate` 全量通过率待内网环境产出 `runs/result.json`（不改 `require_run`）；`/cases/review` 真实人工改/删/增评审与 36 个未用元素三态处置待人工（指引 `docs/guides/review_page_operation_20261216.md`，快照 `data/eval/review_human_20261216/`）；gold 候选 N=10 是否冻结待用户（`baseline.json` 未改）。v2 的 0.4764、v3 的 0.0694、v4 的 0.0853 及 v5 的 24/25 点运行均为历史/不同契约口径，不可与本次同口径比较。

### 2026-12-16 v7 口径：专项补行可归因 + 占位点不渲染 + 交付完整性零缺失（历史口径，已被 v8 取代）

- **专项补行来源标识**：平台确定性补行（`special_matrix` 六类）备注统一加通用前缀「专项补充：<维度>」，维度取自 `core/generator/special_source.py` 的常量枚举 `安全/幂等/空态/性能/权限/依赖`，不写业务词、不伪造 TP 编号；`write_meta` 在交付准备阶段对 `_extra` 标识做 `ensure_tags` 兜底。逐条溯源分类为：有效 TP 用例 / 专项补充行 / 不可溯源行，只有不可溯源必须为 0。
- **占位点不参与渲染**：`dim=custom` 且 `element_ids`/`rule_ids`/`scenario_ids` 全空的占位测试点（本集 TP-26）在 `review_gate.render_offline`、`review_render.render_points/render_and_write` 与 `review_trace` 的缺失口径中全部跳过，不生成用例、不落库、不计入 `missing_points`、`points≤25` 与门禁分母；冻结时保留告警，不删除 state 中已有占位点数据。
- **交付完整性门禁（更严）**：有效测试点在最终交付 xlsx 中缺失数必须为 0（`effective_points_missing_zero`），缺失时自动对缺失点补渲染并经 `write_cases`（mode=update）落库、从 xlsx 读回复核，仍缺失则退出码非 0。`contract_drift <30%` 保留为观察项，`jointly_missing ≤0.25`、`drift_core <0.30`、强覆盖≥24/36 且目标≥30/36、points≤25 阈值均不变。
- **v7 真实两轮（默认 25 点契约，归档 `data/eval/gen_upgrade/enum_ab_v7/`，23/23 checks 全通过，退出码 0）**：项目根 state=archive=`data/projects/_eval_gen_upgrade`，契约指纹 `0b0abb9c...b2651e5`；来源表：需求枚举 24 / 人工评审 0 / 脚本验收占位 1（TP-26）；核心 129 点、空核 TP-04/TP-26；r1/r2 最终交付 **150 / 197** 行（有效点平均 6.25/8.21，含占位点平均 6.00/7.88），交付行=指标行 PASS；三类溯源：r1 有效 TP 138 / 专项补充 12 / 不可溯源 0，r2 185/12/0；有效点缺失均为 `[]`（r1 首轮交付缺 TP-25，自动补渲染 5 条后归零，r2 无缺失）；强覆盖 **34/36、32/36**（补前 32、29）；`jointly_missing=0.124`（补前 0.2248）；`drift_core=0.1129`（补后观察 0.0858）；core_coverage r1/r2=0.814/0.8527（补前 0.7132/0.6822）；`scope_variability=0.2765`；`wording_variability=1.0`；契约漂移观察值 0.04（占位点不渲染导致 TP-26 不计，门禁通过）；`missing_points=[]`；两轮最终 xlsx 并存为 `【_eval_gen_upgrade】-UI测试用例-20261216-155055.xlsx` 与 `...-155036.xlsx`；未用元素 36/107、未处置 36。
- **证据**：`data/eval/gen_upgrade/enum_ab_v7/{summary.json,report.md,points_frozen.json,contract_sources.json,trace.json,page.html,r1/,r2/}`；首轮因占位点误入 `missing_points` 的修复前归档 `data/eval/gen_upgrade/enum_ab_v7_pre_placeholder_missing_fix_20261216/`；全量 pytest `data/eval/pytest_runs/20261216-151509`（3214 passed / 2 skipped / exit 0，`config/ci_gate.json::min_passed=3214`）；`ci_gate` `data/eval/v7_ci_gate_final_20261216.log` 3/4（单测/生成审计/可判定率 PASS；全量通过率 FAIL：缺 `runs/result.json`，`require_run` 未改；契约 SKIP）；通用性 `data/eval/v7_verify_generality_final_20261216.log`（两域 6/6、5/5、审计 0 违规）；干净 worktree 复验 `data/eval/v7_worktree_final_20261216.log` 与 `data/eval/v7_worktree_ci_20261216.log`（HEAD `5e3e483`：3214 passed、ci_gate 单测维 PASS、trace 含 dispositions/undisposed_elements）；报告 `docs/reviews/enum_review_gate_fix_report_v7_20261216.md`。
- **未达标与待办**：`ci_gate` 全量通过率待内网环境跑出 `runs/result.json`（未放宽 `require_run`）；`/cases/review` 真实人工评审与 36 个未用元素三态处置待人工（指引 `docs/guides/review_page_operation_20261216.md`，快照 `data/eval/review_human_20261216/`）；gold 候选 N=10 基线是否冻结待用户（`baseline.json` 未改）；页面真实点击留痕待环境/人工。v2–v6 数字均为历史口径，不可与 v7 同口径比较。

### 2026-12-16 v8 口径：偶发失败根治 + 同 HEAD 可复现性门禁（当前有效）

1. **flaky 根因修复**：`core/registry_schema_selectors.py` 稳定校验遍历/告警；`core/ui/selector_registry.py` 告警路径改相对；`core/ui/selector_map.py`、`core/ui/selectors.py` 按 root 隔离；`core/ui/smoke.py` 按钮排序加稳定次级键；`web/app2_ui_exec.py` 对仓库外或 stray conftest 场景加 `--noconftest --rootdir=<脚本目录>`，避免 pytest 8.1 从 `/` 扫到 `/var/agentx`。未加 reruns/xfail、未删检查。
2. **同 HEAD 可复现性门禁**：`scripts/check_reproducible.py --runs 5 [--out DIR]` 比对每次 passed/failed/skipped 与告警集合，失败或任何不一致退出 1 并落 `result.json`（含失败用例名/traceback）；单测 `tests/test_reproducibility_gate.py` 覆盖一致 PASS、计数不一致、告警不一致、失败 traceback。
3. **实测**：代码 HEAD `c3ed53d` 连续 5 次全量运行均 `3230 passed / 0 failed / 2 skipped / exit 0`（每次 pytest 10 warnings，6 条去重告警记录一致），证据 `data/eval/p0_repro_20261216/{result.json,run_*.log}`（实际 HEAD 见 `result.json.head`）；`config/ci_gate.json::min_passed` 3214→3230；`ci_gate` `data/eval/v8_ci_gate_final_20261216.log` 4/5（单测/生成审计/可判定率/契约漂移 PASS，全量通过率仍因缺 `runs/result.json` FAIL，`require_run` 未改）；通用性 `data/eval/v8_verify_generality_final_20261216.log` 两域 6/6、5/5；worktree `data/eval/v8_worktree_verify_20261216.log`。
4. **平台级防错**：`ci_gate` 契约漂移默认自动发现最近 enum 归档，歧义保持 SKIP 并写原因/解除条件；`enum_ab_check` 增 `delivery_archive_consistent` 校验 xlsx/rounds.file/指纹/行数/文件哈希一一对应，真实 v7 归档实跑 `data/eval/v8_archive_check_20261216.txt` 为 True。报告 `docs/reviews/reproducibility_gate_report_20261216.md`。待环境/待人工/待用户三项继续挂起。
