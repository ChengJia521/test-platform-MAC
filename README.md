# Test-Platform · 全自动测试平台

> **声明式用例（xlsx）→ AI 审核 → pytest + Playwright 脚本 → 执行 → Allure 报告**的全链路平台。
> Python 3.11 / Playwright / pytest / Allure；全部代码自有原创（合规声明见
> `docs/开源合规说明.md`）。

## 架构（一条用例的旅程）

```
cases/ui/*.xlsx（真源，固定 10 列）
   │  ① 需求解析 + 章节精读 + 质量门（LangGraph case_agent，LLM 可选）
   ▼
人工审核（P2/干净 P1 自动过；P0/存疑进人工；打回=重写）
   │  ② 声明式翻译层（core/ui/*，纯规则、可解释）
   │     step_patterns → field_patterns → 断言三级（确定性→缓存→TODO）
   │     定位：侦察映射表（data/kb/selectors/<项目>/）→ 语义降级链 → TODO
   ▼
script.py（pytest + Playwright，带断言与留痕）
   │  ③ 执行（POST /ui/exec 异步 job，进度页轮询，Allure 结果）
   ▼
runs/<时间戳>/（input.xlsx + script.py + report/ + result.json，纯文件归档）
   │  ④ 失败分类（failure_taxonomy）→ 缺陷推送（dry-run 白名单）→ CI 门禁
   ▼
report_tool.html 报告（五章 + Excel 统计）
```

关键设计：
- **声明式**：每条步骤按白名单句式翻译（`core/ui/step_vocabulary.py`），翻不出就
  留 TODO，绝不臆造断言；断言必须有页面证据（`evidence` 字段，schema 强制）。
- **可解释**：定位走「侦察表 → 同义词 → 开闸 → 图标 CSS → 降级链」，每层 warn 留痕。
- **可复用**：项目配置/词表全部外置 JSON（见下），代码只留内置默认。

## 能力一览

| 能力 | 入口 | 状态 |
|---|---|---|
| 用例生成 Agent（双文档解析/跨章检索/质量门/xlsx 导出） | `core/agents/case_agent/` | ✅ |
| 功能用例生成定论（18/18 全量验收/平均84.2/req_id 溯源/覆盖可审计） | `docs/archive/history_20261031/功能用例生成_可用性定论_20261030.md` | ✅ |
| UI 自动化（翻译层 17 模块；V3.2 冷链真机 449 条脚本，首轮 21 通过 / 397 失败，失败已归因三类：断言口径、下拉选值、元素定位） | `core/ui/` | ⚠️ 已暂停（`web/app2.py: UI_AUTOMATION_PAUSED = True`），入口开关已实现，见 `docs/使用说明.md` |
| PRD 资料库检索（章节级入索引、标题带模块路径、上传即懒重建） | `core/rag.py` | ✅ |
| 缺陷推送（三红线：默认 dry-run/只推产品缺陷/指纹幂等） | `core/defect_push.py` | ✅ |
| 意图路由（长词加权/置信度门/三层词表） | `core/intent_router.py` | ✅ |
| 模型配置（单文件热加载，改完即生效、不用改代码） | `config/models.json` + `core/model_config.py` | ✅ |
| 流式调用（SSE，避免长输出撞网关 ~190s 504；`streaming` 开关，provider 级可单独关） | `core/generator/case_generator.py` + `core/agents/case_agent/llm.py` | ✅ |
| 两段式生成（先按 PRD 原文切测试点大纲带 `章节#L行号`，读章节时一并返回，再逐点展开用例） | `core/generator/test_outline.py` + `core/agents/case_agent/tools.py::read_chapter` | ✅ |
| 执行就绪（权限角色缺账号 → 独立「执行就绪」sheet；前置只写角色需求，不改预期/备注/优先级） | `core/generator/pre_fill.py` + `core/generator/exec_blocked.py::readiness` + `core/agents/case_agent/write_meta.py` | ✅ |
| 前置条件公共块抽离（重复 ≥30% 的行提到交付说明，用例里只留差异项并重新编号） | `core/generator/pre_common.py` + `scripts/postprocess.py` 阶段 `wording`/`note` | ✅ |
| 快照绝对计数改一致性断言（PRD 没写的「共 N 条」→「数量与列表总数一致」，原数字留备注） | `core/generator/count_assert.py` + `scripts/postprocess.py` 阶段 `wording` | ✅ |
| 规则级追溯台账（PRD 原子规则→用例号，自检页按规则名列未覆盖；2-gram 仅作诊断） | `core/generator/traceability.py::ledger` + `core/agents/case_agent/sheets_selfcheck.py` | ✅ |
| 跨领域人工金标回归（24 条 8 领域，Y 标通过率 + N 标判住数双闸，退化即红） | `data/eval/gold/` + `scripts/gold_regression.py` |；模型尺需 `--model` 且金标预期写具体判据，弱模型实测 12/21 未达接线门槛 |
| T-xx 答复闭环（产品答复→自动补用例，否定答复跳过，dry-run 默认） | `scripts/txx_close.py` | ✅ |
| CI 门禁（单测条数/审计/可判定率/通过率，采不到数必红） | `scripts/ci_gate.py` | ✅ |
| 数据工厂（声明式造数：车牌池/场景词/一案一模板） | `core/data_factory/` | ✅ |
| 字段校验矩阵（生成后确定性补逐字段正反校验，长度区间双向） | `core/generator/field_spec.py` + `field_matrix.py` | ✅ |

## 快速开始

```bash
# 0. 环境（macOS / Linux）
python3 -m venv .venv && .venv/bin/python -m pip install -r requirements-platform.txt
#    Windows 把路径换成 .venv\Scripts\python
#    依赖分三份：requirements-platform.txt（平台本体）/ -test.txt（自测）/ -lock.txt（锁定版本）

# 1. 一键建项目（目录 + config 模板 + 默认词表 + README）
python scripts/platform_cli.py init 我的项目

# 2. 放用例：data/projects/我的项目/cases/ui/<项目名>-UI测试用例.xlsx
#    （一模块一 sheet，10 列规范，模板见 data/projects/商用大数据/cases/）

# 3. 侦察（登录一次，产出选择器映射表；也可手工补 data/kb/selectors/<项目>/）
python scripts/platform_cli.py recon --project 我的项目

# 4. 生成（离线）→ 子集 → 全量
python scripts/platform_cli.py generate --project 我的项目
python scripts/platform_cli.py full     --project 我的项目

# 5. 配置校验（离线，任意 JSON）
python scripts/platform_cli.py validate data/projects/我的项目/config/precondition.json
```

离线冒烟（不需要任何真实环境）：`pytest tests/test_platform_generic.py::test_demo_project_init_generate_smoke`。


## 生成与质量机制（深潜）

字段校验矩阵、按需查询、提示词常驻口径、格式自愈、待确认标记、结构类断言、
幂等/依赖补全、质量基准台、耗时留痕、打回反哺、生成提速、熔断、P0 体检、
句式规则、UI 子集、模型配置——全部机制细节见 **`docs/生成与质量深潜.md`**
（2026-11-04 自 README 原文搬迁，README 从此不再重复维护它们）。
**语义修正与可交付判定**（`core/generator/case_semantics_fix.py` + `delivery_verdict.py`）：
生成收尾按 S1（前置自相矛盾）/S2（预期空槽）/S4（含糊兜底）就地补或改、S3（同模板换值）只往
备注加评审标注——不改标题、不改编号、不删用例；随后按 audit8 分数 + 语义残留 + 空步骤/空预期
打三档（`ready` / `conditional` / `reject`），写进「说明与覆盖自检」页第一行 `可交付判定`。
需求点分母默认按本次生成章节（`scope_keys`）算，页面写「分母=本次生成章节」；没传范围时
退化为整份需求并注明「仅供参考」。未覆盖真实功能点 >20% 至少 conditional，>50% reject；
`delivery_verdict.self_consistent()` 会把「判 ready 但缺口没归零」的矛盾自动降级。
文档元信息（封面/修订记录表格行）不再被算成需求点，判据只认结构：`core/generator/doc_meta.py`。
覆盖缺口由 `core/generator/coverage_gap.py` 统计：按模块报「缺边界/缺异常」并区分
**需人工补 / 需求未写 / 可接受**（纯查询页不计入缺陷），另报需求点未覆盖数；需人工补 >0
的稿子**不给 ready**。自检页紧随其后有一行「覆盖缺口」汇总 + ≤10 条明细。

**章节取舍：黑名单判文档、默认保留**（`core/generator/chapter_kind.py` + `config/chapter_kind.json`）：
生成前只排「确定没有测试点」的文档内容——文档管理类标题（修订记录/背景与问题/项目目标/里程碑/
上线检查…）、封面与版本表这类元信息表格、自述「本功能不涉及…」且整章无页面信号、正文很短功能
在子章节里的汇总章。反过来，有可测结构的章节优先救回：条目标题（验收标准/验收条件/判定标准）、
正文里的状态迁移箭头、埋点上报采集、`必须/不得/不超过/至少` 这类规范句。判不出来的一律保留，
并在日志里点名（`[gen] 未判定章节 N 个（已保留）：…`）；保留章节里的可测内容也会记一行
`[gen] 已纳入可测内容：条目标题类 N 章、规范句 M 章`，证明它们真的进了生成。页面/字段类词表
降级为辅助信号，不单独构成排除理由。词表全在 `config/`，换 PRD 只改配置。

**流程覆盖**（`core/generator/flow_extract.py` → `coverage_gap.flow_gap`）：按「旅程/流程」标题
把 PRD 的 `[A] → [B]`、`↘ [分支]` 切成流程，只搬原文不编步骤；编号相邻的章节只进「疑似依赖」
建议（`inferred`/待确认），不当流程用。用例命中流程中 ≥2 个步骤关键词算覆盖，分支缺失单列。
没有流程章节的 PRD 一律写「流程覆盖：未评估」而不是 0。

**边界值对齐 PRD 上限**（`quality_close.boundary_cases`）：需求写明「≤128 字」就生成
127/128/129 三条边界值；没写上限时写「具体上限需求未写明，以实测为准」，不再写死「50 个字符」。
结项判据见 `docs/用例质量结项标准.md`。
判据与干预边界见 `docs/PROJECT_PROMPT.md` §四。

**2026-12-14 评审返工（口径有变，看这四条）**：

**2026-12-14 第五轮返工（收口；数字在 `data/eval/gen_upgrade/rework6/`，三次全达标）**：
- **交付稿写盘只有一个出口**：`core/agents/case_agent/write_meta.py::save_delivery(wb, path, cases, meta)`，
  存盘前必过 `prepare`（meta 装配 + 前置补全 + 大纲登记）。返修/补录/重拍四处原来自行
  `wb.save(path)`，把写盘前那一步整条跳过，交付稿于是退回「无补全、大纲未登记」
  （第四轮实测：生成器自报 27 条、文件 33 行、补全 0 条）。**要加新的改稿保存点，调它，别自己存盘**——
  门禁测试 `tests/test_delivery_write_gate.py` 用 AST 扫 postprocess 链，出现裸 `wb.save` 直接红。
- **「未覆盖自动补用例」默认关闭**：`TESTPLATFORM_GAP_FILL=1` 才开（backlog F1 决策）。默认下缺口
  如实点名进自检页，不把「未覆盖」抹成 0；开启时补的用例必须带 `req_id` 映射，无映射的追加不接受。
  改哪里：`scripts/postprocess.py::_gapfill_on`；验证：`python scripts/postprocess.py <xlsx> --project <项目>`
  看 gapfill 阶段日志写「跳过：…」。
- **自检页常驻三行**：「测试点大纲 TP 总 N / 已覆盖 M / 未展开清单」「疑似重复 N 对（去重前 X / 去重后 Y）」
  「RAG 检索状态」；重拍（`refresh_selfcheck.refresh`）先 `prepare` 再统计再存盘，三行不会被冲掉。
  改哪里：`core/agents/case_agent/write_recover.py::outline_text/dup_pairs`、`sheets_selfcheck.py`。
- **公共前置块去重后补回四要素行**：`pre_common.common_block` 收走重复描述后，审计 D 逐行读前置
  会恒 0/2（实测 0/27）；现由 `pre_fill.fill` 把那四项补回。改哪里：`scripts/postprocess.py`。

**2026-12-14 第四轮评审返工（写盘漏斗 / 大纲 / 判重；数字在 `data/eval/gen_upgrade/rework5/`，未达标）**：
- **所有写盘只走一个入口**：`core/agents/case_agent/spec_io.py::write_workbook` 里 `meta = _prepare(cases, meta)`
  （`write_meta.prepare` = 装配 meta + 前置补全 + 大纲标记）。要加新的保存点，别自己拼 meta、
  别自己 `wb.save`——直接调 `write_workbook(..., meta=context_meta())`。改哪里：`write_meta.py`；
  验证：`tests/test_rework3_20261214.py`、任一生成跑出来的自检页「前置要素覆盖」行。
- **大纲不再依赖调用顺序**：`write_cases` 落库前 `ensure_outline(project, scope_keys)` 现算 TP。
  改哪里：`core/agents/case_agent/write_recover.py`；验证：自检页「测试点大纲」行不再是「未登记」。
- **跨批疑似重复进自检页**：标题归一化同题或操作对象重合 ≥2 记一对，只报不删，同页给去重前后条数。
  改哪里：`write_recover.py::dup_pairs`；验证：自检页「疑似重复」行。
- **状态**：本轮代码单测全绿（3011 passed），但三次连跑验收 0/3 达标，原因与下一步见
  `docs/reviews/gen_upgrade_20261214_评审返工说明_第四轮.md`。

**2026-12-14 第三轮评审返工（五条，数字都在 `data/eval/gen_upgrade/rework4/`）**：

- **整批被拦不再整批丢失**：`write_cases` 遇到「V3.2 检查点三问」拦全批时，先按
  `checkpoint_lint.check_one` 逐条分拣——能过的照常落盘，不过的记进自检页「未落盘用例」
  （编号 + 规则 + 原因），并回给模型一段「改哪几条」。以前直接 `return`，一批用例随
  graph 递归上限一起消失（r3g 现场：8/8 被拦 → RecursionError → 整批蒸发）。
  **在哪改**：`core/agents/case_agent/tools_io.py::_split_by_gate`。**怎么验证**：
  `tests/test_rework3_20261214.py`。
- **未生成单元进判定**：`delivery_verdict.verdict(..., failed_units=)` 消费分批的
  「未产出」信号——有单元没产出则结论压到 conditional 并点名，全部单元没产出直接
  reject。自检页判定行与「未生成单元」行同源（`meta["missing_units"]` 现在随文件一起落）。
  **在哪改**：`core/generator/delivery_verdict.py`、`web/case_batches.py`（失败块把
  已落库的草稿按「部分产出」合并，不再把条数清空）。**怎么验证**：构造
  `failed_units` 的单测 + 生成稿自检页两行对得上。
- **前置要素在写出这一层补全**：`spec_io.write_workbook` 末尾按 `meta["project"]` 调
  `pre_fill.fill()`，缺哪项补哪项（账号与角色/数据起始状态/环境与版本/入口路径），
  档案没写的**不编**。链路上有 5 个写盘点，只在落库那处补会被后面的写盘覆盖回去
  （实测三轮：补了 11 条，交付稿仍缺 26 条）。**怎么验证**：自检页「前置要素覆盖」
  一行不该再出现「N 条缺」；审计 D 从 0/2 到 2/2。
- **大纲登记跨线程可读**：`read_chapter` 在工具线程里 `set_outline`，`write_cases` 在
  另一个线程读不到（自检页写「大纲未登记」）。现在加进程级兜底 `_OUTLINE_FALLBACK`；
  真的没大纲时才写「未登记」——不许把空真写成「全部覆盖」。
  **在哪改**：`core/agents/case_agent/tools_io.py::set_outline/get_outline`。
- **RAG 状态在重拍时也要重算**：`scripts/refresh_selfcheck.py::_meta_from` 会整页重建
  自检页与文档信息页，以前只带旧 meta，把「命中 N 篇」又写回「未执行」。现在重算一次
  `tools_meta.rag_status()`。**怎么验证**：生成稿「文档信息」与自检页两处措辞一致。

- **台账分母只认勾选章节**：自检页「需求点账本」与「覆盖缺口」现在同一个分母
  （`chapter_scope.scoped_requirement(项目, scope_keys)`，勾选章节正文）。以前一个用整份需求
  151 点、一个用勾选章节 80 点，缺口清单会把 `优先级/P0` 这类元信息当未覆盖需求点名。
  **在哪改**：前端勾章节 → `web/case_jobs.py` 把 `scope_keys` 透传到 `graph.run`
  → `tools_io.set_context` → `tools_meta.meta` 落进文档信息页。**怎么验证**：生成后看
  自检页「需求点账本」分母 == 勾选章节点数，且清单里没有元信息项。
- **生成上下文跨线程可读**：`tools_context` 的 ContextVar 在普通线程池里不复制，
  块线程/写盘线程会拿到空 box（project、requirement 全空）。`set_context` 现在同时
  登记进程级兜底 `set_fallback(box)`，`ctx_box()` 读到空 box 时补一次种子。
  **症状对照**：文档信息页 RAG 恒「未执行」、前置恒「未登记」，都是这个引起的。
- **RAG 状态只能由 `tools_meta.rag_status()` 算**：补全矩阵（`web/case_supplement.py`）
  会整本重写交付 sheet，它以前自带 meta、没有 rag 字段，把「命中 N 篇」又覆盖回
  「未执行」。现在重写前 `setdefault("rag", rag_status(project, requirement))`。
- **前置的「未登记」在落库那一步补**：`tools_io._archive` 调 `fix_preconditions` +
  `_env_note_from_profile(project)`（环境档案口径），否则 CLI/Agent 直写这条路永远
  「未登记」，审计 D 恒 0/2。
- **备注 ≤80 字，噪声搬去待澄清清单**：`core/generator/note_slim.py` 只留 `T-xx` 编号 +
  `TP-xx` 大纲编号 + 【待确认】一句话 + 清理句；台账复述、判据参考原文、控件警示不再挤进备注
  （它们已在自检页/待澄清清单）。截断时优先保住 T/TP 编号——大纲覆盖校验靠它点名。
  漏掉的点写进自检页「测试点大纲」一行（`未展开 N 个：TP-03、TP-05…`）。**怎么验证**：生成稿备注均长与最大长度落在导出报告
  `备注长度` 一行。
- **事实核对用整章原文**：`case_marks` 判「待澄清/编造」时把分批生成用的片段与整章原文
  拼起来核对（分批会把片段外的真字段判成臆造）。**怎么验证**：PRD 里有字面原文的字段
  （如「通知渠道」「永久」）不应出现在待澄清清单，出现即回归。
- **测试点大纲有落库校验**：`read_chapter` 现算 `TP-xx` 测试点清单并要求用例备注写覆盖的
  点号；`write_cases` 会把没被任何用例覆盖的点逐条点名（`未展开测试点`），模型据此补用例。
  **怎么验证**：落库结果里出现 `未展开测试点` 说明漏点被抓到了；备注里能看到 `TP-03` 这类编号。
- **RAG 真的会被调用**：检索结果由交付管线按本次需求真调 `core.rag.search(项目, 需求, k=3)`
  产出（`delivery_pipeline` 里原来写死 `"rag_hits": 0`，文档信息页于是恒显示「无命中/未执行」）。
  现在只可能是「命中 N 篇 / 已检索未命中 / 检索失败」三种之一；自检页同步显示同一句。
- **项目根目录只有一个来源**：`core/project_config.project_dir()` 统一读
  `TEST_PLATFORM_PROJECTS_DIR`，环境档案（`config/env_profile.json`）、选择器、
  跳过规则、跳过清单都从它取。评估区要连配置一起拷，只拷 cases 会读不到环境档案，
  前置条件就退化成通用兜底（2026-12-14 评审 B）。
- **共享层词表按文件记账**：`config/vocab_budget.json` 已有 `files` 逐文件上限，
  `dirs` 目录合计闸已废弃（合计会被别的文件摊平），`tests/test_no_new_hardcoded_vocab.py`
  会拦住重新加目录上限。
- **元信息表按结构判，不按词表**：PRD 的 FR 头表（表头 `项目|内容` 且有「功能编号」行）整表
  排除（`doc_meta.is_fr_head_table` + `trace_match` 表格状态机）；已撤回把
  「优先级/功能/类型」这类裸词并进术语表的做法——那样 `功能类型 / 用户类型` 这种真实字段
  会被当成元信息吞掉。**怎么验证**：`tests/test_rework_20261214.py::test_fr_head_table_structural_not_wordlist`。
## 多项目复用与配置外置

配置分两层，**平台级管全局，项目级管差异**：

| 层级 | 位置 | 管什么 |
|---|---|---|
| 平台级 | 根目录 `config/` | `models.json`（模型链/URL/KEY/温度）、`ci_gate.json`（门禁阈值）、`trace_boundary.json`（溯源边界词） |
| 项目级 | `data/projects/<项目>/config/` | 下面这张表里的东西，每个项目可以不同 |

项目级配置统一放 `config/`：

| 文件 | 作用 |
|---|---|
| `precondition.json` | 前置导航（plate / query_button / wait_ms） |
| `skip_rules.json` | 声明式跳过（标题子串 → reason） |
| `plates.json` | 车牌池与用例替换映射 |
| `defect_webhook.json` | 缺陷推送（默认 dry-run，绝不误发） |
| `intent_routes.json` | 意图路由项目词（按 intent **追加**，不整表替换） |
| `data_factory.json` | 声明式造数 spec |
| `vocab_steps.json` / `vocab_scenario.json` / `vocab_names.json` / `vocab_alias.json` | 词表叠加（可选；不建文件 = 平台内置默认） |

查找顺序（`core/project_config.py`）：`config/` → `data/`（遗留）→ 平台 `config/` →
内置默认；**缺任何配置都不阻断**，代码回落默认值。词表叠加规则与 schema 校验见
`docs/schemas/registry_schema.md`。

各子系统对项目的敏感词（车牌/字段名/文案别名）已全部外置——接入新系统只改
config/ 与侦察表，不改代码。

### 2026-12-15 PRD ground-truth 审计返工（权限硬门/防假绿/规则强覆盖/环境分层）

- **前置只声明角色，不声明账号**：`pre_fill` 按 PRD 权限矩阵只写「需具备「角色」权限的账号登录（执行「操作」）」；不再写待补/受阻字样或档案里的具体账号。缺账号判断移到独立「执行就绪」sheet（`exec_blocked.readiness`），`strip_legacy` 清旧稿执行受阻/待补备注并恢复被误降的 P1；`rule_ledger` 不再因执行受阻压强覆盖。验收稿 `data/eval/gen_upgrade/final3/recalc_roles/r1|r2.xlsx` 已无任何待补/受阻/账号实例字样，执行就绪 25/25、27/27 受阻，交付判定再由生成质量决定（A/D/I 缺维、规则缺口、重复、空心如实列出）。
- **审计器不再假绿、负样本可复算**：维度终检只看标题+步骤场景动作（去掉「授权/角色」泛词）；`chain_dup.semantic_dup` 跨标题判重；`audit8_judge` 报空心残句/无值显示；自检页常驻「空心残句」「本次章节」行，重算沿用交付稿章节分母（75 点，不再回退整份 538 点）。final2 r1 负样本金标（`data/eval/gold/audit_negative.json`）接进 `gold_regression.py`，当前重算实测 A0/I0、重复 6 对、空心 4 条、B 维 0。
- **规则级强覆盖与契约**：`data/eval/gen_upgrade/atomic_rules/_eval_gen_upgrade.json` 冻结 36 条原子规则（26 条强制进 TP），`rule_ledger.link_atomic` 四档强弱，自检按规则名点缺口；`graph_run` 的规则契约注入由 `TESTPLATFORM_CONTRACT_AB` 开关控制（默认开，0 关，只影响契约块进/不进 prompt），A/B 度量记录在 `scripts/ab_gen_upgrade.py` 的 json/报告。
- **漂移只报不删**：`case_dedup.scene_id` 稳定场景指纹，自检页报标题漂移、场景指纹漂移与场景 ID 稳定命中。
- 收口定义：**以独立 ground-truth 审计通过为准**（PRD 原文逐条对照 + 自检页负面项如实暴露），不是只看门禁变绿或刷分；执行受阻与页面长度无关，不倒逼压缩前置/预期。
- 归档：final3 `data/eval/gen_upgrade/final3/r1|r2/` 与重算 `recalc_roles/`、`recalc_final2/`；契约 A/B 归档 `data/eval/gen_upgrade/final4/`（A_off 强覆盖 15/14、B_on 18/17，B 首跑 r2 非法 JSON 失败日志留档并重跑成功），报告见 `docs/reviews/gen_upgrade_20261215_PRD审计返工报告.md`（第二轮收口）。

### 模型链（`config/models.json`）四个开关，通俗版

| 键 | 一句话 | 现在设成什么、为什么 |
|---|---|---|
| `chain` | 先试谁、失败换谁。第一项就是主模型 | `opencode_go:deepseek-v4.1-flash` → `glm:glm-4.5-air` 兜底 |
| `providers.*.thinking` | 「关思考」的写法模板。**留着它 = 关思考**；整项填 `false` = 不去干预，厂商默认（DeepSeek 系默认开思考） | 保持关思考：2026-12-14 同端点 A/B（各 2 轮），开思考墙钟 3 倍、token 3.5 倍；条数不比关思考少，但规则覆盖 6~8/9 对 7~8/9 不占优 → 不写回 |
| `unit_char_limit` | 一次喂多少字。调大 = 一次吃整个功能，上下文完整但慢 | 4500。本轮实测放大到 12000（配 32000 预算）条数 +20% 但规则覆盖从 7~8/9 掉到 6/9，未采纳 |
| `max_tokens` / `streaming` | 单次最多写多少 / 是否流式 | 16000 + 开流式：写满约 76s，离网关窗口有 2 倍余量；开思考时才需要 32000 |

第五个开关不在 models.json 里：**TP 逐点展开**（`TESTPLATFORM_TP_EXPAND`，**默认关**；设 `1` 才开）。
开 = 读章节时多一行「每个 TP 至少 1 条用例」，用例备注以 `TP-xx` 开头；关 = 提示词逐字不变。
第六个开关也不在 models.json 里：**规则契约注入**（`TESTPLATFORM_CONTRACT_AB`，**默认开**；设 `0/off/false` 才关），
只控制规则契约块（强/若/不）进/不进首轮 prompt，其他模型链与提示词逐字不变；A/B 组 `A_contract_off` / `B_contract_on` 由 `scripts/ab_gen_upgrade.py` 跑。
2026-12-14 复测（`ab2/rD0v2`，A/D 各 2 轮）：未覆盖需求 10/10 → 8/10（只降一轮），
六条关键规则真覆盖 2/6、3/6 不如 A 的 4/6、2/6 → **维持关**，等真覆盖有证据再开。

想自己复跑：`scripts/ab_gen_upgrade.py`（一组组跑，`--only A_now_stream,D_main_thinking_on,C_big_context,D0_tp_expand`）
+ `scripts/ab2_report.py`（两轮汇总成表）。**评估项目副本必须整目录含 `config/`**（否则补全 0/N），
且跑前设 `TEST_PLATFORM_PROJECTS_DIR` 指向副本根；实测数据与结论见 `README.md` 本节四开关表（旧 AB2 报告已删除）；五阶段收口全表与回滚点见 `docs/reviews/gen_upgrade_20261214_五阶段收口报告.md`，六步收口见 `docs/reviews/gen_upgrade_20261215_六步收口报告.md`。**改完保存即生效，不用重启、不用改代码。**

### 用例生成一致性/可追溯六步（2026-12-15 评审裁剪版）

| 步骤 | 通俗说明 | 入口 |
|---|---|---|
| 维度终检 | PRD 有要求、本批 0 条的维度在判定里点名并压到 ≤conditional | `core/generator/dimensions.py::requirement_dims/coverage_counts`、`delivery_verdict.dim_text` |
| 两轮漂移+场景判重 | 自检页报「两轮漂移率」、疑似重复对（只报不删） | `core/generator/case_dedup.py`、`chain_dup.py`、`write_recover.drift_row/dup_pairs` |
| 权限/角色硬校验 | V15 操作角色须在权限矩阵/环境档案内，V16 控件存在与类型匹配；无账号走执行受阻不阻断 | `core/generator/case_validity.py`、`core/generator/exec_blocked.py` |
| 契约视图 | 角色/控件/字段/状态/出处/置信度统一聚合，低置信一律标待确认、不当断言 | `core/generator/contract_view.py` |
| 多对多追溯 | 用例↔测试点↔原子规则，分强/弱/未覆盖/不可页面验证，错挂与弱匹配不计强覆盖 | `core/generator/rule_ledger.py::link_matrix` |
| JobContext | 显式任务上下文 + 项目级锁（同项目同时只跑一个任务） | `core/agents/case_agent/tools_context.py::JobContext/begin_job/end_job` |

验收归档 `data/eval/gen_upgrade/final2/`；详细口径见 `docs/PROJECT_PROMPT.md`「2026-12-15 六步口径」，逐项达标情况见 `docs/reviews/gen_upgrade_20261215_六步收口报告.md`。

## 知识库也按项目分文件（`data/kb/`）

学习线攒下来的东西——历史金标用例、评审反馈、评审规则、用户修正样例、PRD 章节
基线、PRD 文档登记——**每个项目一套**，通用规则单独放一份：

```
data/kb/<类别>/<项目名>.json     这个项目的专属内容
data/kb/<类别>/_shared.json      跟项目无关的通用内容（评审维度、格式规范等）
```

| 类别（kind） | 里面是什么 | 读法 |
|---|---|---|
| `golden_cases` | 历史金标用例（few-shot 范例） | 兜底：没本项目就退到 `_shared` |
| `review_feedback` | 打回记录（负面约束） | 叠加：`_shared` + 本项目 |
| `review_rules` | 蒸馏出的评审规则 | 叠加 |
| `review_edits` | 用户手动修正样例（正面参考） | 叠加 |
| `prd_baseline_chapters` | 槽A（完整需求）解析出的章节 | 兜底：整本专属，绝不混 |
| `prd_docs` | 槽A/槽B 的文档登记（文件名、路径、版本） | 兜底 |

- **为什么要分**：原来是 `data/kb/*.json` 一个全局文件，换项目时 A 项目的页面词
  会被当范例喂给模型，生成出来的用例带着上一个项目的说法。
- **兜底 vs 叠加**：`load_kb()` 是「有本项目就用本项目的，没有才读通用」（金样例、
  PRD 章节这类整体替换的资产）；`load_merged()` 是「通用打底 + 本项目追加」
  （规则、反馈这类约束越攒越多的资产）。写入一律 `save_kb()`，项目名为空写 `_shared`。
- **代码入口只有一个**：`core/kb_store.py`。业务代码别再自己拼 `data/kb/xxx.json`。
- **老数据怎么迁的**：`scripts/migrate_kb_per_project.py`（一次性脚本，可重跑 dry-run）。
  归属按「条目与该项目的页面词+历史用例正文」的 bigram 覆盖度自动判定，判不出来的
  进 `_shared` 并打 `_note: 迁移自全局文件，归属待确认`。迁移报告在
  `docs/archive/kb_migration_report.md`，原文件整份留在 `data/eval/_retired_kb/<时间戳>/`
  （可回滚，没删）。

## 项目区口径（`data/projects/` 只放真实项目）

一句话：**用户自己建的项目才配住 `data/projects/`**，工具演示/评估/验收/验证
自动建的临时项目一律进 `data/eval/_tmp_projects/<用途>/`，命令结束即删。

| 谁建的项目 | 放哪 | 会不会留 |
|---|---|---|
| 用户 `platform_cli init <项目名>` | `data/projects/<项目名>/` | 留着（真实项目） |
| `demo_agent.py`（演示） | `data/eval/_tmp_projects/demo_agent/<时间戳>/` | 跑完就删 |
| `verify_ui_closed_loop.py`（验收） | `data/eval/_tmp_projects/closed_loop/…` | 跑完就删 |
| `selftest_*.py`（自检） | `data/eval/_tmp_projects/selftest_xxx/…` | 跑完就删 |
| `verify-generate`（生成即验证） | 产物在 `data/eval/verify_generate/`（**不是项目**） | 留着（人要看报告） |

- **怎么用**：临时类命令不用记参数，脚本内部已经包好评估区；要保留现场排查加 `--keep`
  （会打印保留路径）。想确认有没有残留：`python scripts/platform_cli.py eval-clean`
  （每条命令开跑前也会自动清一次，防止上次中断留下的壳）。
- **真实项目怎么被保护**：删除逻辑只认 `data/eval/_tmp_projects/` 前缀
  （`core/eval_area.py::in_tmp_projects`），并且跳过本进程正在用的临时根；
  绝不按项目名反查、绝不 `rm -rf data/projects`。单测里 `商用大数据` 有专门断言。
- **单测也不会污染**：`tests/conftest.py` 会话级把项目区/报告区指到临时目录，
  后台生成线程再晚收尾也写不进真实区；需要读真实素材的用例显式声明
  `real_projects` 夹具（只读）。
- **怎么验证**：
  ```bash
  env -u PYTHONPATH .venv/Scripts/python.exe scripts/demo_agent.py --keep   # 打印评估区路径
  ls data/eval/_tmp_projects/ && ls data/projects/                          # 真实区只有你的项目
  env -u PYTHONPATH .venv/Scripts/python.exe scripts/platform_cli.py eval-clean
  ```

## 文件卫生（自动，不需要你记）

- **同类文件只留最新一份**：`core/store.py:save_case_file` 撞名直接覆盖，不再长出
  `...-2.xlsx`、`...-3.xlsx`。手工定版要用自定义名（如 `...-定版.xlsx`），否则会被自动名覆盖。
- **调试产物用完即删**：定位全链失败会在脚本目录写 `locator_fail_*.json`，跑批收尾
  （`core/ui/run_report.py:post_analysis`）已把它们读进 `failure_analysis.json`，读完即删。
- **要留但要腾地方的，进归档**：`data/_archive/<用途>-<日期>/`。归档不是删除，确认没用了再 `rm -rf`。
- **自动清理**：`scripts/clean_junk.py` 一条命令清全部再生垃圾（`__pycache__` / `.pytest_cache` /
  旧 `logs/*.log` / `screenshots/*` / `data/exports/**` / `data/**/locator_fail_*.json` /
  `data/kb/states/**` 的探针截图）。`start.py` 启动平台时自动跑一次，7 天一次，失败不影响启动。
  手工：`.venv/bin/python scripts/clean_junk.py`（dry-run，只列清单）、加 `--apply` 真删。
- **文档不自动删，只归档**：`docs/*.md` 超过 90 天没改、且没被 README/KB_GUIDE/SESSION_STATE/
  `docs/collab/README.md` 引用的，清理时移到 `docs/archive/auto-<日期>/`——判错能捞回来。
  `PROJECT_PROMPT.md`、`开源合规说明.md`、`生成与质量深潜.md`、`待优化清单.md`、
  `Agent体系建设知识库.md` 在免归档白名单里。

## 开发约定

- 单文件 **≤400 行**，超出必拆（UI 翻译层看 `tests/test_ui_stage9.py`，
  用例 Agent 工具层看 `tests/test_case_tools_split.py`，整包行数看
  `tests/test_module_split_case_agent.py`，都是机械锁）。
  拆法固定：按职责分成新模块（如 `case_agent/tools.py` 读工具 / `tools_io.py`
  写盘+上下文 / `tools_gate.py` 质量门），**原文件 `from .新模块 import ...` 再暴露**，
  既有 `graph.TOOLS`、页面、单测的引用路径一律不改；
  **拆之前先 grep 三样东西**：模块级可变状态被谁 `monkeypatch`（如 `tools._KB_DIR`）、
  logger 名被谁按名 caplog、私有名被谁跨模块 import——搬走会让补丁失效或日志静默丢；
  已按此拆过的三个大文件（2026-11-01）：`graph.py` 408→271（旁路工具
  `graph_util.py` / 编排 `graph_run.py`）、`spec.py` 403→46 门面（`spec_def` 常量 /
  `spec_normalize` 整形判定 / `spec_io` 写出，**单向依赖不会有循环**）、
  `prompt.py` 338→102（正文 `prompt_sections.py`）。
  注意 `graph._call_model` / `graph._LLM` / `graph._model_name` 被单测 monkeypatch，
  所以**节点必须留在 `graph.py`**，只搬旁路函数；
- 生成物审计零违规（裸动作/超长函数/零断言硬拦，`core/ui/step_guard.py`）；
- 单测下限由 CI 门禁锁（`config/ci_gate.json` 的 `min_passed`）；
- 运行统一走 `.venv`，真机执行详见 `docs/archive/history_20261031/平台UI自动化交付总结_20261029.md`。
- **模型相关一律改配置，不改代码**：URL / KEY 变量名 / 模型名 / 温度 / 思考开关都在
  `config/models.json`；代码里出现硬编码模型名算缺陷（`core/model_config.py` 是唯一读取入口）。
- **文档同步（硬约定）**：任何改动只要影响「怎么用、怎么配、路径、数字口径」，
  同一轮就要更新 `README.md` 与 `docs/PROJECT_PROMPT.md`，用通俗中文写清
  「在哪改 → 改成什么 → 怎么验证」。过时文档比没有文档更坑人，不允许留旧值。

## 文档索引

- **新人从零到交付、每个模块怎么用**：`docs/使用说明.md`
- 当前进展与取舍（**最该先看**）：`SESSION_STATE.md`
- 知识库/RAG 资产说明：`KB_GUIDE.md`
- 交付总结（真机数字口径，2026-10-29，历史）：`docs/archive/history_20261031/平台UI自动化交付总结_20261029.md`
- 注册表/配置 schema：`docs/schemas/registry_schema.md`
- 开源合规声明：`docs/开源合规说明.md`
- 早期调研与方案（存档）：`docs/archive/history_20261031/调研与方案_原始README_20261017.md`
- 功能用例生成可用性定论：`docs/archive/history_20261031/功能用例生成_可用性定论_20261030.md`
- 臆造文案确认清单（生成结果硬断言前把关）：`docs/archive/history_20261031/臆造文案确认清单_20261030.md`
- 溯源缺口样例（需求点覆盖改判/补用例依据）：`data/eval/溯源缺口样例_20261030.md`


## 确定性场景枚举 + 测试点人工评审（2026-12-16）

范式：**LLM 抽规则 + 算法枚举场景 + 测试点人工评审**，模型链不动、不臆造、阈值不放松、通用不写业务词。

| 环节 | 说明 | 入口 |
|---|---|---|
| 确定性场景枚举 | 权限矩阵角色×操作正/负用例、边界 min-1/min/max/max+1、状态机合法+非法迁移、跨章节旅程主/分支、BR 决策表；每场景带稳定 ID+PRD 出处+必测维度 | `core/generator/scenario_enum.py::enumerate_scenarios/prd_elements` |
| 测试点人工评审门 | 场景折叠为 ≤25 个紧凑测试点（ID/维度/角色/前置/动作/预期要点/出处），CLI/页面可改可删可增，diff 评审前后，冻结为生成契约；模型逐点渲染（每点≥1用例，备注 TP 编号），缺失/无效点逐点点名，人工修改回流 golden_cases | `core/generator/review_gate.py`、`core/generator/review_render.py`、`scripts/review_testpoints.py`、`/cases/review` |
| 断言防回声 | 强覆盖只认「步骤触发 + 预期直接断言规则结果」，仅复述规则关键词/「必须包含XX」判弱，避免假强覆盖 | `rule_ledger.observable_expected`、`review_render.validate_case` |
| 生成契约 | 冻结后 `rule_ledger.contract_block` 优先走测试点契约；未冻结回退旧规则契约，原链路不动 | `core/generator/rule_ledger.py::contract_block` |
| 物尽其用追溯 | PRD 元素（章节/表格行/旅程/矩阵/状态机）↔测试点↔用例双向映射，自检页与评审页报「未用 PRD 元素」清单 | `review_gate.py::trace`、`sheets_selfcheck.py`、`/cases/review` |

验收（历史口径，2026-12-16 前）：`TEST_PLATFORM_PROJECTS_DIR="$PWD/data/eval/gen_upgrade/projects" .venv/bin/python scripts/enum_ab_check.py --project _eval_gen_upgrade --scope 4.2 --out data/eval/gen_upgrade/enum_ab`；归档 `data/eval/gen_upgrade/enum_ab/`（4.2：133 场景、25 测试点、两轮模型渲染 120/119 条用例、防回声断言强覆盖 30/31 /36、场景漂移 0%、未用元素 36/107 清单在页）。单测 `pytest tests/test_review_gate.py tests/test_review_render.py`。以上数字为旧口径历史记录，当前口径见文末 2026-12-16 v3 段（v2 段为历史口径）。

### 2026-12-16 v1 修复补充（历史口径，漂移算法已被 v2 语义要点口径取代）

- **漂移怎么算（v1 历史口径，已废止）**：两轮模型渲染的漂移不再比份数，按「测试点 TP + 维度 + 角色 + 预期要点」归一化后的内容签名做集合比对，`漂移率 = 1 - 交集/并集`；阈值 `<30%` 不变。事后证明该口径对模型措辞与用例条数敏感，最新算法见文末 v2 段；契约漂移 = 「冻结契约点集」对「落库用例备注反解出的 TP 集」求差集，无法真实对比时标 `SKIP` 并在报告说明，不再输出恒 0 假绿。弱点定向补渲染只补渲染、不改阈值与模型链，报告把强覆盖提升前→后如实列出（目标 ≥30/36，原底线 ≥24/36 不动）。
- **证据在哪**：每次 `scripts/enum_ab_check.py` 归档到 `data/eval/gen_upgrade/enum_ab/`（`r1/`、`r2/` 含 `cases.json`/`coverage.json`/`render.json`/`targeted.json`，以及 `trace.json`、`page.html`、`summary.json`、`report.md`）；金标回归日志落 `data/eval/gold/runs/<时间戳>/result.json`（含命令/退出码/通过数/明细），同时报基线 N=8 与候选 N=10 两套口径、规则尺/模型尺与 G26/G27 盲区状态；全量单测落 `data/eval/pytest_runs/<时间戳>/result.json`；评审端到端快照与 HTML 落 `data/eval/review_e2e/<时间戳>/`。报告里的每个数字都能在这些归档文件中找到。
- **页面怎么评审**：打开 `/cases/review?project=<项目名>`，在表格里直接改/删/增测试点，点「保存评审修改」后页面顶部显示与冻结契约的差异（新增/删除/修改/未变），确认无误点「冻结为生成契约」，冻结结果按测试点 ID 幂等回流 `golden_cases`（在线金标以 `kind=contract_ref` 标记为契约参考，不是可执行用例）。自动化验收默认必须由人在页面操作；只有显式传 `--simulate-review` 才会自动模拟编辑，且报告会注明。
- **未用元素怎么处置**：页面「未用 PRD 元素清单」每条提供三态处置——补测试点（新建/补充对应测试点，不得为消清单臆造测试点）、不适用（必须填写理由）、待确认（保留待产品确认）；保存后追溯统计里的「未处置数」随之更新，验收报告同步输出未处置数量。CLI 也可用 `scripts/review_testpoints.py` 查看与操作。
- **落库与无效修复**：`write_cases` 同日多轮文件名带时分秒（同秒追加序号），两轮 xlsx 并存不覆盖；`review_render.render_points` 对「校验失败但同点已被兄弟用例覆盖」的模型输出，会把 `validate_case` 错误原因回喂模型做单例重试（默认 1 次、可配置），仍失败才丢弃并点名，`render.json` 记录 `invalid_repaired`，`missing_points` 口径不变。

### 2026-12-16 v2 口径：语义要点漂移（历史口径，已被 v3 契约锚定取代）

- **漂移怎么算**：`scripts/enum_ab_drift.py` 按测试点从用例「预期结果」提取可观察断言要点（引号内字面值、数值+单位、字段/列/按钮、状态词、跳转/弹窗目标），归一化后按 TP 算要点集合 Jaccard 相似度（整点缺失记 0），整体漂移 = `1 - 各 TP 相似度均值`。措辞差异和用例条数不再计漂移；原全文哈希/内容签名降级为观察字段 `wording_variability`。阈值 `<30%` 不变；无法达到时会如实标失败，不调阈值。
- **本次真实两轮结果**（证据 `data/eval/gen_upgrade/enum_ab/summary.json`、`r1/cases.json`、`r2/cases.json`）：133 场景、24 测试点、两轮用例 126/152 条、强覆盖 31/36 与 32/36（定向补渲染 30→31、29→32），语义要点漂移 **0.4764（失败，≥0.30）**，旧口径 1.0（`wording_variability=1.0`），契约漂移 0.0；未用 PRD 元素 36/107、未处置 36（待人工处置）。两轮 xlsx 已并存：`20261216-102514` 与 `20261216-103017`。
- **证据与人工操作**：全量单测归档 `data/eval/pytest_runs/20261216-102106`（3196 passed / 2 skipped）；金标回归 `data/eval/gold/runs/20261216-100754`；评审页操作指引 `docs/guides/review_page_operation_20261216.md`（默认等待人工 state；仅 `--simulate-review` 模拟）；未用元素三态处置与处置前快照 `data/eval/review_human_20261216/`。

### 2026-12-16 v3 口径：契约锚定漂移与断言粒度稳定（历史口径，已被 v4 取代）

- **漂移怎么算（为什么 v2 的 0.4764 不再适用）**：`scripts/enum_ab_drift.py` 先从每个冻结测试点的预期/动作文本抽出固定「契约核心要点集」，再从两轮落库用例的预期结果提取可观察断言要点（引号内字面值、数值+单位、字段/列/按钮、状态词、跳转/弹窗目标；规则通用、不含业务词表）。门禁只看 `drift_core` = 各 TP 上「两轮对核心要点覆盖集的对称差 ÷ 核心要点数」的平均，阈值 `<30%` 不变；一轮多写额外断言不再计入门禁，避免「一轮写得多、另一轮写得少」被误判为漂移。`scope_variability` = `1 - 平均最小包含率`，配合每 TP 要点数 max/min（`point_scope_ratio`）定位粒度摆动；`wording_variability` 是旧的全量要点 Jaccard/全文措辞观察字段，只作参考不参与门禁。v2 把**全部**要点都算进 Jaccard，强调断言体量差会被误判为漂移，因此 0.4764 标注为历史口径。
- **本次真实两轮结果**（证据 `data/eval/gen_upgrade/enum_ab_v3/summary.json`、`r1/cases.json`、`r2/cases.json`、`report.md`）：133 场景、25 测试点、两轮用例 88/122 条、强覆盖 32/36 与 31/36（目标 ≥30/36、底线 ≥24/36 均未动）；`drift_core=0.0694`（PASS，<0.30），`scope_variability=0.1985`，`wording_variability=0.96`，粒度最大摆动 TP-15=2.53×；契约漂移 0.0（`ok`，25/25）、`missing_points` 空；两轮 xlsx 路径不同且并存：`20261216-105420` 与 `20261216-110002`。未用 PRD 元素 36/107，未处置 36（待人工）。
- **证据与门禁**：全量 pytest 归档 `data/eval/pytest_runs/20261216-104825`（3197 passed / 2 skipped / exit 0）；干净 worktree 复验记录 `data/eval/v3_worktree_verify_20261216.log`（3197 passed、`ci_gate` 单测维 PASS、trace 处置字段存在）；通用性 `data/eval/v3_verify_generality_20261216.log`（两域 6/6、5/5、审计 0 违规）；`ci_gate` `data/eval/v3_ci_gate_20261216.log` 为 3/4（单测/生成审计/可判定率 PASS，全量通过率 FAIL：无 `runs/result.json`，`require_run` 与阈值未改）；内网全量运行、页面真实人工评审、金标基线冻结仍待环境/人工/用户。

### 2026-12-16 v4 口径：契约核心要点清洗 + jointly_missing 门禁（历史口径，已被 v5 取代）

- **漂移与门禁怎么算**：`scripts/enum_ab_drift.py` 的契约核心 `core(tp)` 只从冻结测试点 `expected` 文本提取通用要点，并清洗规则编号字段 token（`field:r01/br/tp/fr/req` 类）与平台空心状态词（`state:成功/正常/失败/异常/通过`），真实字段/状态保留；不再并入 `action`。空核心点单列 `core_empty`，脚本验收占位点（`dim=custom` 或来源含「验收」）单列 `placeholder`，均不计入 `points≤25` 与门禁分母。门禁 `jointly_missing = 两轮都漏掉的核心要点数 ÷ 全部非空非占位核心要点总数`，阈值 `≤0.25`；`drift_core = 两轮对核心覆盖集对称差 ÷ 核心要点数，对非空非占位 TP 取平均`，阈值 `<0.30`；`core_coverage_r1/r2`、`scope_variability`（每 TP 要点数 max/min 比值）与 `wording_variability` 只作观察。为什么旧数字不再适用：v2 的 0.4764 把全部要点和措辞/体量差算进 Jaccard；v3 的 0.0694 虽只看核心覆盖对称差，但两轮都漏同一断言仍得 0，且混入规则编号/空心状态，故 v4 新增 `jointly_missing` 兜住盲区并清洗核心。
- **v4 真实模型两轮结果**（证据 `data/eval/gen_upgrade/enum_ab_v4/summary.json`、`report.md`、`r1/cases.json`、`r2/cases.json`、`r1/joint_gap.json`、`r2/joint_gap.json`）：133 场景、25 测试点（24 个需求契约点 + 1 个占位点 TP-26；来源：需求枚举 24、人工评审独立点 0、占位 1；空核心 TP-04/TP-26，核心要点总数 129 点分布在 23 个非空非占位 TP）；两轮用例 **211/199 条**（每点平均 8.44/7.96 条，按 25 点口径；按 24 有效点口径 8.79/8.29），两轮 xlsx 并存（`20261216-112345`、`20261216-112854`）；强覆盖 33/32 /36（初始 31/31 → 弱覆盖定向补渲染 32/32 → 缺口定向补渲染 33/32，目标 ≥30/36、底线 ≥24/36 未动）；`jointly_missing=0.0853`（补渲染前 0.1860；PASS ≤0.25）；核心覆盖 r1/r2=0.8295/0.8837（补渲染前 0.6589/0.7907）；`drift_core=0.1104`（PASS <0.30），`scope_variability=0.2162`，`wording_variability=0.96`；契约漂移 0.0（ok，25/25）、`missing_points` 空；未用 PRD 元素 36/107、未处置 36（待人工）。
- **v2/v3 对照（历史口径，不可与 v4 同口径比较）**：v2 冻结 24 点（TP-01..23 + TP-99，TP-99 为 `dim=custom`/`source=review#manual` 占位人工点），语义漂移 0.4764；v3 冻结 25 点（TP-01..23 + TP-25 + TP-26，TP-99 已移除，TP-26 为评审验收占位），旧 `drift_core=0.0694`。v3/v4 冻结点集不同（TP-25/26 替换 TP-99），契约来源表见 v4 报告。
- **证据与待办**：全量 pytest 归档 `data/eval/pytest_runs/20261216-112142`（3202 passed / 2 skipped / exit 0），`ci_gate.json::min_passed=3202`；`ci_gate` `data/eval/v4_ci_gate_20261216.log` 为 3/4（单测 3202/3202 PASS、生成审计 PASS、可判定率 79.8% PASS；全量通过率 FAIL：无 `runs/result.json`，`require_run` 与阈值未改）；通用性 `data/eval/v4_verify_generality_20261216.log`（两域 6/6、5/5、审计 0 违规）；离线基线回放 `data/eval/v4_precheck_20261216.txt`、`data/eval/v4_preflight_metrics_20261216.json`。内网全量运行、`/cases/review` 真实人工改/删/增→diff→冻结与 36 个未用元素三态处置仍待环境/人工（指引 `docs/guides/review_page_operation_20261216.md`），金标基线冻结权在用户；本机未用脚本模拟人工。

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

- **偶发失败（flaky）根因与修复**：`core/registry_schema_selectors.py` 校验遍历与告警稳定化；`core/ui/selector_registry.py` 告警路径改相对路径；`core/ui/selector_map.py`、`core/ui/selectors.py` 支持按 root 隔离，避免全局 `MAP_ROOT` 受 cwd/先前测试污染；`core/ui/smoke.py` 按钮排序增加稳定次级键；`web/app2_ui_exec.py` 子进程 pytest 在脚本位于仓库内时使用 `--rootdir=ROOT --confcutdir=ROOT` 保留根 conftest，脚本在仓库外或存在 stray conftest 时使用 `--noconftest --rootdir=<脚本目录>`，避免 pytest 8.1 向上扫到 `/var/agentx`。未加 reruns/xfail、未删检查。
- **可复现性门禁**：`scripts/check_reproducible.py --runs 5 [--out DIR]` 对同一 HEAD 连续跑全量 pytest，比较 passed/failed/skipped 与告警集合；任一轮失败、非零退出或结果/告警不一致即 FAIL（退出码 1），失败用例名与 traceback 落 `result.json`。单测 `tests/test_reproducibility_gate.py` 覆盖一致 PASS、计数不一致、告警不一致、失败 traceback。
- **实测证据（代码 HEAD `c3ed53d`，5 次全量运行；实际 HEAD 记录在 `result.json.head`）**：`data/eval/p0_repro_20261216/result.json` 为 PASS，5 次均 `3230 passed / 0 failed / 2 skipped / exit 0`，pytest 每次 10 warnings（去重后 6 条告警记录，集合完全一致）；日志 `run_1.log`–`run_5.log`。`config/ci_gate.json::min_passed` 3214→3230（只升）。
- **两个平台级缺陷门禁**：`ci_gate` 契约漂移维默认自动发现最近 enum 归档（`points_frozen.json` + `summary.contract_fingerprint`）并对比 live frozen；无归档或同 mtime 多归档歧义时保持 SKIP 并给原因与解除条件；显式 `--contract` 可指定归档或 JSON。`enum_ab_check` 输出 `delivery_archive_consistent`：校验两轮 xlsx 存在于项目根、文件哈希/行数/`rounds.file`/冻结契约指纹一一对应。真实 v7 归档实跑 `data/eval/v8_archive_check_20261216.txt` 为 True。
- **验证与门禁**：`ci_gate` `data/eval/v8_ci_gate_final_20261216.log` 4/5（单测 3230 PASS、生成审计 0 违规 PASS、可判定率 79.8% PASS、契约漂移 PASS；全量通过率仍 FAIL：缺 `runs/result.json`，`require_run` 未改）；通用性 `data/eval/v8_verify_generality_final_20261216.log` 两域 6/6、5/5；干净 worktree `data/eval/v8_worktree_verify_20261216.log`（代码 HEAD `c3ed53d`，3230 passed、ci_gate 单测维 PASS）；报告 `docs/reviews/reproducibility_gate_report_20261216.md`。
- **未达标与待办**：内网全量运行待环境产出 `runs/result.json`（未放宽 `require_run`）；`/cases/review` 真实人工评审与 36 个未用元素三态处置待人工（指引 `docs/guides/review_page_operation_20261216.md`，快照 `data/eval/review_human_20261216/`）；gold 候选 N=10 基线是否冻结待用户（`baseline.json` 未改）。v2–v7 数字均为历史口径，不可与 v8 同口径比较。
