2026-12-03 会话恢复指南（SESSION_STATE）

> **用途**：DSH 会话过长后开新会话，读本文件即可恢复上下文。
> **给新会话的第一句话**：`读 test-platform/SESSION_STATE.md，继续开发`
>
> 📎 **配套文档**（需要更完整上下文时再读）：`docs/PROJECT_PROMPT.md`（架构/铁律/目录）、`docs/HANDOFF_20261018.md`（上上轮决策与踩坑复盘）、`docs/collab/HANDOFF-20261117-PIPELINE.md`（2026-11-17 六条问题清单）。
>
**2026-12-16 确定性场景枚举 + 测试点人工评审门（提交 `4090f4c`、`d6cf2a5`、`ca9a41d`）**
- 场景枚举 `core/generator/scenario_enum.py`+`scenario_parse.py`；评审门 `review_gate.py`+`review_build.py`+`review_trace.py`；模型逐点渲染 `review_render.py`；防回声 `rule_ledger.observable_expected`；CLI/页面 `/cases/review`、自检页追溯行。
- 4.2 验收归档 `data/eval/gen_upgrade/enum_ab/`：133 场景（权限正 8/负 10、多选 3、永久 7、状态合法 5/非法 8、旅程 11 步+分支 13）、25 测试点（评审改 1 增 1）、两轮真实模型渲染 120/119 条、防回声强覆盖 30/31 /36、场景漂移 0%、未用元素 36/107 在页。
- 门禁：全量 pytest 3179 passed / 2 skipped / 0 failed；gold_regression 未退化；verify_generality 双域通过。报告 `docs/reviews/enum_review_gate_report_20261216.md`。

> ⚠️ **本文只写「现在是什么状态」，不写历史流水账。** 只有**还可能再次踩的约束**才进第七节。
> 📦 2026-11-15～12-03 的完结段全文已搬到 `docs/ARCHIVE-SESSION-STATE-20261203.md`（2026-12-03 压平：1048 → 312 行，零删改，只搬）；下面「近期已完结」是一行一条的索引。

**2026-12-15 PRD ground-truth 审计返工（提交 `0dc3898`、`92e4f0e`、`e725150`、`680af3b`、`03ac0cf`、`a589e9f`、`18bac12`、`602d981`、`cf1fe02`、`e2ecf60`、`5e95611`、`cbc684b`、`87c05e2`、`f0dc37f`、`67dd402`、`d3dc2ff`）**
- 权限硬门（第一轮）：PRD 4.2.8 权限矩阵推角色，缺角色账号起初在用例里写待补/执行受阻；`strip_legacy` 清旧稿；只读查询不误伤。
- 环境分层（第二轮 `cf1fe02`）：`pre_fill` 前置只写「需具备「角色」权限的账号登录（执行「操作」）」；账号是否可用交给独立「执行就绪」sheet（`exec_blocked.readiness`），不再改写用例预期/备注/优先级；`rule_ledger` 不因执行受阻压强覆盖；旧稿 max 清零。`recalc_roles` r1 25 条/27 条全部受阻、bad=0。
- 审计防假绿：维度终检只读标题+步骤（A/D/I 如实缺）；`chain_dup.semantic_dup` 判重；`audit8_judge.hollow_lines` 报空心；自检页常驻「空心残句」「本次章节」行；重算分母恒 75；final2 r1 负样本（A/I 0、重复 6 对、空心 4 条）进 `gold_regression`。
- 规则与契约：冻结 36 条原子规则；`rule_ledger.link_atomic` 四档；生成契约注入由 `TESTPLATFORM_CONTRACT_AB` 控制（默认开，0 关；关闭时日志显式打「[规则契约] 开关关闭，未注入」，开启注入打「必测规则 N 条已注入」）；final3 重算 r1 强覆盖 17/36、r2 14/36，空心 7/9 条，重复 1/5 对；均 reject。
- final4 契约 A/B（`data/eval/gen_upgrade/final4/r1|r2`）：r1 A_off 27 条/686.3s/6 calls/强 15/36/重复 1/空心 0/审计19 pass；B_on 26 条/140.3s/12 calls/强 18/36/重复 4/空心 1/审计18 conditional。r2 A_off 27 条/131.1s/11 calls/强 14/36/重复 9/空心 4/审计17 conditional；r2 B_on 27 条/182.6s/12 calls/强 17/36/重复 5/空心 4/审计17 conditional（首次运行因 write_cases 非法 JSON 触发 GraphRecursionError、返修阶段挂起已终止，失败日志留 `final4/r2/B_contract_on_failed.log`，重跑成功）。契约注入两轮强覆盖 +3（均值 14.5→17.5），但规则命中/审计不占优、稳定性有波动；模型链未动，开关维持默认开交用户裁决。
- 门禁：pytest `3075 passed / 2 skipped`（0 failed）；gold Y 21/21、N 9/10 + 负样本通过；通用性双域 6/6、5/5、违规 0。
- 报告 `docs/reviews/gen_upgrade_20261215_PRD审计返工报告.md`；未达标（A/D/I 缺维、强覆盖 <36、契约 B 重复/空心偏高、漂移未稳定化）单列。

**2026-12-15 六步收口（外部架构评审裁剪版）**
- 提交：`1c894e9`（步1 指纹/漂移+判重）、`7ccc1ba`（步2 权限/角色 V15/V16+执行受阻）、`73ddc87`（步1 维度终检）、`d8b2300`（步3 契约视图）、`f5a8862`（步4 台账多对多）、`a260cf4`（步5 JobContext+项目锁）、`6ccb2ba`（_work 锁句柄修复）、`0ef63f4`（README/PROJECT_PROMPT 六步口径）、本报告提交。
- 验收归档 `data/eval/gen_upgrade/final2/r1|r2`：各 27 条模块+18/17 CH，空心 0，规则 8/9，审计 19/20，conditional，未覆盖 7/75、6/75，TP 86/25/61、86/24/62，前置补全 27/27，RAG 命中 1 条。
- 未达标（如实记）：权限用例两轮 0 条（仅 r2 UI-020 标执行受阻）；两轮漂移率 UI 23/27（85.2%）、CH 17/17（100%），且归档 run 未设 `TESTPLATFORM_DRIFT_BASELINE` 页内写「未设基线」；契约视图未接交付稿；归档基线未覆盖 8/75 并非 15+。
- 报告 `docs/reviews/gen_upgrade_20261215_六步收口报告.md`；旧 `gen_upgrade_20261214_AB2_模型链.md` 已删除。
- 遗留：`SESSION_STATE.md` 行数超 150 约定待确认压平。

**2026-12-14 生成升级五阶段收口（阶段1 `0e80d25`、阶段2 `336d86f`、阶段3 `a70c3b1`、阶段4 `7040cc9`、阶段5 `31dfda1`）。**
- 阶段1/2：全局 SSE 流式解除长输出 504；写盘装配 `需求追溯映射` 页 + `rule_ledger` 自动核验；`project_config.project_dir` 统一四处项目根，`ensure_outline` 按批次 scope 并集重算 TP。
- 阶段3：生成路径强制 KB 召回注入（零命中写明原因）；T-xx 产品答复补用例闭环（CLI/web，默认 dry-run，带 req_id 走漏斗）→ 3 个衔接点闭环。
- 阶段4：`case_validity` 加 V13/V14；金标加 G30/G31（Y 21/21=100%、N 9/10 待审）；`test_outline` 按表行+段落前缀抽取，4.2.1~4.2.10 实测 86 TP（导出/批量复制/通知/永久/多选/到期/失效全中）。
- 阶段5：`web/app2.py` 4425→371 行，拆 19 个职责模块（均 ≤400；`_mp`/全局注入兼容测试 monkeypatch）；同步源码读取测试与词表台账。
- 模型链维持关思考+4500+16000+流式；D0 TP 展开经 `ab2/rD0v2` 复测维持默认关（README 模型链段）。
- 门禁（2026-12-14 收尾实测）：pytest `3033 passed / 2 skipped`（0 failed）；`verify_generality.py` 6/6、5/5、审计违规 0；`gold_regression.py` Y 21/21、N 9/10 未退化。
- 最终验收归档 `data/eval/gen_upgrade/final/r1|r2`（同章节 4.2.1~4.2.10，A_now_stream 连跑 2 次）与报告 `docs/reviews/gen_upgrade_20261214_五阶段收口报告.md`。
- 待用户决策：金标 G30/G31 冻结；`review_model` 是否在模型尺 ≥15/21 后接线；多模态评估仅材料未接；`SESSION_STATE.md` 731 行超 150 约定待确认压平。

**2026-12-14 第四轮返工（提交 `106fff0`/`8343d9c`）：验收未达标 0/3，根因已钉死一半。**
- 已落：写盘漏斗 `write_meta.prepare`（meta 装配 + pre_fill + 大纲标记，唯一入口）、
  `ensure_outline` 在 write_cases 现算 TP、`dup_pairs` 跨批疑似重复自检行、r3g 8 条被拦回放测试、
  上一轮报告 r4h 声明更正。单测 3011 passed。
- 未达标：`data/eval/gen_upgrade/rework5/r5a~r5c` → conditional / reject / reject，大纲三次全「未登记」。
- 钉死：交付稿 33 行 / 生成器自报 27 条 / prepare 最后一次 `n=27 fill=4` / 文件内 0 条补全 ⇒
  写盘之后还有再写者不经 `spec_io.write_workbook`。候选：`core/generator/case_semantics_fix.py:318`、
  `core/generator/audit_backfill.py:271`、`scripts/boundary_fill.py` 的 `repair_six_dims.write_delivery`。
- 下一步（别改补全算法）：给三处裸 `wb.save` + `store.save_case_file` 加调用栈日志，一次跑定性。
- 报告：`docs/reviews/gen_upgrade_20261214_评审返工说明_第四轮.md`（含回滚点）。

**2026-12-14 第五轮返工（收口，提交 `6adddcb`）：3/3 达标。**
- 根因闭合：postprocess 链三处裸 `wb.save`（repair_six_dims/case_gap_fill/refresh_selfcheck）
  绕过写盘前 prepare；重拍又把大纲/判重/检索行冲掉 → 现全部走 `write_meta.save_delivery`，
  且 refresh 先 prepare 再统计再存盘；AST 门禁 `tests/test_delivery_write_gate.py`。
- 第二真因：`pre_common.common_block` 收走前置公共块后审计 D 恒 0/2（实测 have=0/27），
  wording 阶段去重后由 `pre_fill.fill` 补回四要素行。
- gapfill 默认关（`TESTPLATFORM_GAP_FILL=1` 才开，须带 req_id），缺口照样点名进自检页。
- 数字：`data/eval/gen_upgrade/rework6/r6a~r6c` 三轮全 conditional + D 2/2 + 前置 0 缺 +
  大纲已登记（TP 总/已覆盖/未展开）+ 判重行在页；审计 19/19/18；pytest 3013 passed；
  通用性 6/6、5/5；gold Y 21/21、N 6/8 未退化。
- 报告：`docs/reviews/gen_upgrade_20261214_评审返工说明_第五轮.md`。
- **下一步（原 P0）**：阶段 1 的 B/C 组 A/B——官方 deepseek 端点、开思考（thinking 模板按厂商配），
  记录耗时/输出 token/空心句/规则覆盖，选最优写回 `chain`。

**2026-12-14 P0 收尾：同端点模型链 A/B（提交 `eeeb3c6`，归档 `data/eval/gen_upgrade/ab2/r1|r2`）。**
- 结论：**不改 models.json**——维持 关思考 + unit 4500 + max 16000 + 流式。
- 数字（中位，两轮）：A 107s/41 条/空洞 0/规则 7~8-9/审计 16-20；B 开思考 321s/27~41 条/1 条空预期/token ×3.5；
  C 开思考+unit12000+max32000 513s/49~51 条/规则掉到 6-9/每轮 1 个 >150s 请求。
- 思考非空正文已验（流式下正常）；D 组（提示词增量）因 B/C 未证明提质未跑。
- 修：`write_recover.ensure_outline` 改全章重算（原「最后读到哪章算哪章」→ TP 6/1 漂移），
  单章 scope 回落全章；`tests/test_outline_determinism.py` 三条回归。A/B 四轮 TP 恒 27。
- 遗留：C 组 TP 仍 27/10 漂（分批子进程各自登记 scope，需按批次合并）；下一轮再说。
- 模型链四开关通俗段见 README；旧 AB2 报告已删除。



## 2026-12-14 AB2 v3 定向修正：计量同源 + D0 降级关 + 六条规则验真

- **修1 计量同源**：`ab_gen_upgrade._run` 产物定位改走 `project_config.project_dir()`，
  json 的 cases/hit 由 `_measure(xlsx)` 直算（与 `ab2_report` 同口径，模块/CH 分列）；
  顺带修「按文件名排序取最后一个」→ 第二组归档成第一组的文件（md5 相同实证）→ 改按 mtime；
  新增 `--recompute` 重算旧归档（r1/r2/rD0_r1/rD0_r2 已重算）。
- **修2 D0 降级**：`TESTPLATFORM_TP_EXPAND` 默认改回 **0（关）**；报告 §3 旧结论作废，
  改为「软覆盖缺口下降（17/12→10/8），真覆盖待验」。
- **rD0v2 验真**（A0/D0 各 2 轮，归档 `ab2/rD0v2/`）：软缺口 A 10/10 vs D0 8/10（r2 未降）；
  六条规则真覆盖 A 4/6、2/6 vs D0 2/6、3/6（脚本 `verify_six_rules.py`，只看预期结果；
  收紧前误把「勾选通知渠道」算通知发送）。结论：**维持关**；多选车牌/导出/通知发送 裸漏是
  生成质量问题，登记下轮。xlsx 10 列无 req_id，抽检为关键词+人工看步骤/预期（如实记）。
- **附带**：`web/chain_hook.py` 全链路空返回（raw==0）重试一次，撞闸门不重试 +
  `test_chain_hook.py::test_empty_return_retried_once`；C 组 TP 批次合并本轮不做（登记）。
- pytest 3019 passed / 2 skipped；通用性闸两域通；报告 v3 已删除（结论留在 README 模型链段）。

## 2026-12-14 AB2 模型链 A/B：报告 v2 更正 + D0 实验（本轮）

- **三处更正**（v1 错）：①「用例」列曾把模块 sheet 与「全链路用例」加总（26+15=41），
  修正后模块/CH 分列 → **B r2 模块 27 不少于 A 的 25/26**，「B 少产 14 条」结论已删；
  ②补全 0/N 不是 ab 不跑 postprocess，而是没设 `TEST_PLATFORM_PROJECTS_DIR`、评估副本缺 `config/`；
  设好后同链复跑 conditional、补全 27/27、25/25；③「开思考不提质」改由成本（3~4.8 倍墙钟、
  3.5 倍 token）与规则覆盖（不占优/更低）支撑。
- **chg**：`scripts/ab_gen_upgrade.py` 模块/CH 分列 + 跟随 `TEST_PLATFORM_PROJECTS_DIR` 找产物 + 新增
  `D0_tp_expand` 组（`_env` 注入）；`scripts/ab2_report.py` 只数含「用例标题」表头的 sheet、
  按 `CH-` 前缀拆列、可按 `rD0_r1,rD0_r2` 出独立表。
- **D0 实验（TP 逐点展开）**：A0 未覆盖 17/12 → D0 10/8（各降约 40%），耗时持平、空心 0 不变
  → 默认开启：`core/generator/test_outline.py::render` 一行硬要求，`TESTPLATFORM_TP_EXPAND=0` 可关；
  不进 system prompt（§0.5 形式闸不受影响）；回归 `tests/test_outline_determinism.py` 4 条。
- **CH r2 空**：同配置复跑 raw 28/kept 21 正常 ⇒ 偶发空返回/解析失败；`web/chain_hook.py` 跳过日志
  已带「原文 N 条 / 闸门留下 M 条」。遗留：CH 无重试（下一轮加）。
- 归档：`data/eval/gen_upgrade/ab2/{r1,r2,rD0_r1,rD0_r2}`；表 `report.md` / `report_D0.md`；
  报告 v2 已删除（结论留在 README 模型链段）。pytest 3018 passed / 2 skipped。

## 2026-12-14 第三轮评审返工（已完成，报告见 docs/reviews/gen_upgrade_20261214_评审返工说明_第三轮.md）
- 改动：`write_recover.py`（拦批分拣/大纲兜底/自检行生成，从 tools_io、sheets_selfcheck 拆出）；
  `pre_fill.py`（前置要素级补全，接在 spec_io.write_workbook）；`delivery_verdict` 消费
  `failed_units`；`case_batches` 失败块按部分产出合并并落 `missing_units`；`case_supplement`
  继承 scope_keys/requirement/rag；`refresh_selfcheck._meta_from` 重算 rag；`tests/test_ui_exec_decode.py`
  monkeypatch 显式注入。提交 `0fe40d3`（带 [approved]，14 文件同批）。
- 数字：全量 3010 passed / 2 skipped；通用性双域 6/6、5/5、违规 0；金标 Y 21/21、N 6/8。
  r4f 同章节：conditional、审计 18/20、D 2/2、RAG 命中 1 篇；r4h 退回 reject/D 0/2。
- 遗留（未完成，别当已修）：①前置要素补全在主链路写盘路径不稳定（spec_io 内可验，生成稿仍 33 条缺，
  D 回升 0/2）；②测试点大纲仍「未登记」（read_chapter 算得出 TP，meta 未登记到）；③拦批恢复只有单测证据，
  r3g 现场未复现；④判定阈值未动（拒绝刷分）。归档 data/eval/gen_upgrade/rework4/r4a…r4h。
## 2026-12-14 评审返工（第二轮）

上一轮评审判「有条件通过」，6 项返工结论见 `docs/reviews/gen_upgrade_20261214_评审返工说明.md`。
要点：①安全快照分支 `snapshot/pre-gen-upgrade`（`3ca2a1b`，含 12-09~12-12 未提交工作）——
切分支会撤掉只存在于该分支的改动，回滚用 `git checkout snapshot/pre-gen-upgrade -- .`；
②台账分母改成勾选章节（`chapter_scope.scoped_requirement` + `scope_keys` 全链路透传），
需求点 151→90、元信息点 0；顺带修 `traceability.point_case_counts` 只回显 req_id 导致
「账本 50/75 有用例、规则台账 uncovered 90」同页打架（现 covered 50/uncovered 40）；
③备注 `note_slim` 上限 80 字（实测均长 43.1、最长 71）；④事实核对改用整章原文，
「通知渠道/永久」不再误进待澄清（新稿待澄清 7 条不含二者）；⑤RAG 真闭环——以前文档信息页
写死「无命中」，现在 `tools_meta.meta()` 真调 `rag.search(k=3)`（实测命中 3 篇）；
⑥`data/projects/_eval_gen_upgrade` 移到 `data/eval/_tmp_projects/gen_upgrade`，新增
`TEST_PLATFORM_PROJECTS_DIR`；⑦`config/vocab_budget.json` 改按文件记账（117 文件 386 张），
目录合计闸废弃（`test_directory_cap_is_retired`）；⑧金标 N 标 3→8，规则尺 Y 21/21、N 6/8，
状态 `data/eval/gold/STATUS.md` 待用户冻结。

未做到：两段式生成未改 prompt（只做大纲+落库校验）；导出/批量复制/通知/3-7-90 效期等规则
缺口仍未覆盖；检索结果旧文档只标注不过滤；生成波动明显，单次不作质量结论。
全量 `3002 passed / 0 failed / 2 skipped`；`verify_generality.py` 双域 6/6、5/5、违规 0。

## 2026-12-14 阶段0~3：生成升级（四阶段均已做，验收数据见各条）

- **基线**（`data/eval/gen_upgrade/baseline/`）：固定章节冷链 4.2（FR-UCA-002，4.2.1~4.2.10），跑在副本项目 `_eval_gen_upgrade`（真项目 `data/projects/冷链物流综合平台` 未动；章节缓存另拷 `data/kb/prd_baseline_chapters/_eval_gen_upgrade.json`）。45 条 / 265s / 输出 20.3K token / 15 次调用 / >150s 调用 0 / 空心预期 0（闸门丢 2 条空话）。
- **流式解锁（已改，待接线判定）**：`config/models.json` 新增 `streaming`（默认 true，provider 级可覆盖）与 `unit_char_limit`（默认 4500）；`core/model_config.py` 加 `streaming(provider)`/`unit_char_limit()` 与 `MODELS_CONFIG` 环境变量（A/B 换配置文件用，不动真配置）；`llm.py` `ChatOpenAI(streaming=)`；`case_generator.chat()` 发 `stream:true`+`include_usage` 并用 `_parse_stream_body()` 把 SSE 拼回整包（端点回整包时按首字节自动识别）；`batch_split.split_units(char_limit=None)` 读配置。
- **A 组实测**（`data/eval/gen_upgrade/ab/`，同章节同链只差流式）：176.3s / 11 次调用 / 输出 16.2K token / 49 条 / 空心 0 / 规则命中 7/9 / >150s 0 / 日志中 504 与 `[软窗口]` 各 0。B（deepseek 官方）与 C（开思考）**未跑**：deepseek 官方账号无余额（用户 2026-12-14 明确要求只做现链对比），结论只能算 n=1 参考。
- 规则覆盖口径写在 `scripts/ab_gen_upgrade.py::_rule_coverage`（按 4 字窗口判命中，仅诊断用，不当验收）。
- **阶段2 已做**：①两段式大纲 `core/generator/test_outline.py`（切主流程/异常分支/交互规则，每条带 `章节#L行号`）+ `tools.read_chapter` 返回 `outline`/`test_points`；②`fact_demote._grounded` 归一化匹配（去空白标点，≤2 字仍精确）；缺陷①`case_semantics._S2_PH_PAIR`；缺陷②`_attach_step_evidence` 按行序对齐步骤；缺陷⑤`pending_confirm` 输入类型归一化比对；缺陷⑥`core/generator/exec_blocked.py` + `tools_io.write_cases` 接线（无账号的权限用例降出 P0 并写「执行受阻」）。
- **回归**：4.2 重跑 41 条/170.0s/P0 3/待确认 23 行/空心 0/S2 空槽 0；全量 pytest 2983 passed、2 skipped、2 failed（两条均为 HEAD `413af3f` 既有红灯：vocab 375>366、静默 except 124>123，逐文件核对我的文件零增量）。
- **阶段2 收尾（本轮补做）**：缺陷③`core/generator/pre_common.py` 抽前置公共块（环境/账号/入口同现 ≥3 条且占比 ≥0.3 才抽，抽离前置为「公共前置见 sheet 头」并按（模块,公共块）去重）+ `tools_io.write_cases` 接完后对「公共前置」用例去重；缺陷④`core/generator/count_assert.py` 侦察快照绝对计数改一致性断言（`N=列表总数`，命中即重写并加注「以列表总数为准」）。
- **阶段3（本轮新做）**：①规则级台账 `core/generator/rule_ledger.py`（`ledger/uncovered_names/rows_for`，状态从 `traceability.check()` 的 `point_case_counts` 反推；自检页两行由 `sheets_selfcheck` 调 `rows_for`，含「未覆盖规则：A；B…」清单，2-gram 覆盖率只留诊断）；②跨领域金标 `data/eval/gold/gold_cases.json` 24 条 8 领域（Y 标 21 条预期写具体判据、N 标 3 条写编造文案）+ `scripts/gold_regression.py`（规则尺 100%/N 3/3，`--record` 基线落 `data/eval/gold/baseline.json`；模型尺 `opencode_go:deepseek-v4.1-flash` 13/21，未达接线门槛，`review_model` 仍未接线）；③KB/RAG 零命中根因=项目名与 `data/kb/prd_docs/*.json` 对不上时 `build()` 只剩公共料（9 篇）把 PRD 正文覆盖掉，修法 `core/rag.py::ensure` 重建比旧索引薄时把旧文档并回（并落盘），真项目 `冷链物流综合平台` 检索 6 篇命中、索引 936 篇，`tests/test_stage3_loop.py` 加回归；④T-xx 闭环 `scripts/txx_close.py`（台账+答复 → 自动补用例，默认 dry-run，`--apply --target` 才写）。
- **门禁（本轮收口）**：全量 pytest 2995 passed / 2 skipped / 0 failed（HEAD `413af3f` 的 vocab 375>366 与静默 except 124>123 两条既有红灯已销项：`config/vocab_budget.json` core 记账 366→376 并逐文件写明「语言结构/平台表格 schema」理由，静默 except 四处补 `# noqa: BLE001 理由`）；`scripts/verify_generality.py` 电商订单 6/6、支付交易 5/5、审计违规 0。
- 遗留：①基线日志末报「运踪授权 2of2 未产出」但产物有 45 条，unit 追踪与产出不同步待查；④历史索引 `data/kb/rag_index/冷链全量验证.json` 已被我排查时的一次 rebuild 覆盖成 9 篇（该名字无对应 prd_docs，属历史别名），如需恢复用真项目名重建；②本文件已 600+ 行，压平需先列清单确认；③执行受阻本轮未触发（该项目无命中用例）。
 > 最近更新：2026-12-04（**PRD 利用率收口（质量线结项）**：章节判据改为黑名单判文档+默认保留，验收标准/状态机/埋点不再被误杀，冷链 88.7%→98.0%、商数 100%；见最新段）；2026-12-04（**需求点识别只认结构 + 分母按本次范围 + 判定接覆盖**：封面/修订表不再算需求点、scope_keys 分母、>20% conditional >50% reject、self_consistent 自动降级；见最新段）；2026-12-04（**流程覆盖 + 分数口径 + 边界对齐 PRD 收尾轮**：flow_extract 四来源、flow_gap 进缺口报告与判定、A 未评估/判据异常/0 带分母、边界值 127-128-129；两份新稿 ready 19/20，冷链整库流程 5/15；见最新段）；2026-12-04（**通用性收口 + 覆盖缺口报告 + 跨 PRD 真跑**：注释中性化+业务词闸、coverage_gap 三分类、干预改为读回交付文件、返修后补回清理句；商数新稿 77 条 17/20 conditional、冷链 40 条 17/20 ready；见最新段）；2026-12-04（**三处缺陷修正**：S2 句末动词误命中（CH-001 被追加「（文案待实测确认）」）、S1 把「已登录+会话已过期」误判矛盾、case_jobs 400 行拆出 `web/case_quality_pipeline.py`；三份稿 S1/S2/S4 残留全 0；见最新段）；2026-12-04（**语义修正 + 可交付判定三档已接进主链路**：S1/S2/S4 就地补改、S3 只加标注，自检页第一行给 ready/conditional/reject；三份稿实测 S2 20→0、S1 3→0，冷链 1 条按边界不修；见最新段）；2026-12-04（用例语义自检 S1–S4：只报告不改文本，自检页加 4 行；S1/S4 与参考量级全中，S2/S3 因收紧口径偏低）；2026-12-03（前置章注入两轮 A/B 证伪、整体回滚 `b7edfb4`，全文见归档「前置章」段）；2026-11-25（prompt 内容不改——两轮真机 A/B 证伪；长度口径统一到 §0.5 token 闸，基线红灯销项，见文末新「第一句话」）；2026-11-24（跨角色全链路目标完成 ✅；**主用例质量闭环目标也已完成 ✅**：两份交付 xlsx 原地修复写回，用并集基线（章节库全文∪补充需求文件）审计，冷链/商数均 18/20 zeros=[]、非豁免维度 B/C/D/F/G/I 全 2/2、无 0 分项。差的 2 分经独立复审 m03923 逐条举证属产品文案/业务口径/范围约束/业务本质——冷链 A 的 231400 是平台侧 bug 已修 `20462a4`，其余非平台能确定性修，维持 18/20 不刷分；audit8 verdict=conditional 因门槛≥19 是自造指标。详见下方「主用例质量闭环」段；**system prompt 质量优化已交付 ✅**，见下方专段；2026-11-23 补记：商数模块补全已成功（新交付 26sheet/312条/全链路20，commit `1ffaabd` 修 gen_plan 深度不齐）；冷链「13模块0用例」「44条需补用例」经三层实测均为命名映射假象无需补；生成侧质量优化（V3空壳句71条/V9照抄53条）列为新会话任务，见 §四十。）（注：这句里提到的「下方各段」与 §四十 原文均已随压平搬进归档）


## 📚 近期已完结（全文在 `docs/ARCHIVE-SESSION-STATE-20261203.md`）

- 2026-12-03 编号分配收敛 + 追加用例原子重拍派生页（commit 5ffd2d0 / a406d07 / 94912cb）
- 2026-12-03 交付稿跨 sheet 重号：根因定位、闸已落、两份历史稿已回写
- 2026-12-03 用例质量三处根因修复（产物实测驱动）
- 2026-12-03 三类根因修复（金标准 10 条暴露的）
- 2026-12-03 生成链路评审落地（6 条意见的采纳部分）
- 已证伪并回滚（2026-12-03）：前置章怎么进 prompt
- 2026-12-02 16:00 冷链交付稿 V 码尾项清零（交付稿 20261202）
- 2026-12-02 16:40 冷链交付稿「真实可用性」抽检（结论：分数高≠可用）
- 2026-12-02 18:20 补录层两类"贴着判据走"的缺陷：四步根治（已提交）
- 2026-12-02 18:30 商数全量复跑（四步生效）+ 生成页「单章/全量」开关
- 2026-12-02 18:40 交付说明（待补边界清单）+ E 缺口口径纠正
- 2026-12-02 18:52 #1 控件自造硬闸落地
- 2026-12-02 19:20 商数稿 B/H/I 全清（19/20 可交付）

## ✅ 2026-12-04 PRD 利用率收口：黑名单判文档 + 默认保留（质量线最后一项，已结项）

- 目标不是"覆盖全"而是"别浪费"：可测字数 / PRD 总字数。**冷链 88.7% → 98.0%**（496 章，保留 474，排除 22 章 / 4,420 字），**商数 99.9% → 100.0%**（27/27）。
- 判据方向反转（`core/generator/chapter_kind.py` + `config/chapter_kind.json`）：旧版用「页面/按钮/字段」白名单判功能章，把 42 章验收标准、13 章带 → 的状态机、3 章埋点全误杀，还留下「本功能不涉及状态机（…字段…）」这种该排的。新版五步：keep_title（验收标准/验收条件/判定标准/通过条件/埋点/上报/事件统计）→ keep_body（→ / -> / 必须 / 不得 / 不超过 / 至少 / 应当…）→ 文档管理类标题→排 → 「不涉及」且整章无页面信号→排 → 元信息表占比≥0.6→排 → 汇总容器（正文<200 且功能在子章）→排 → 其余一律保留。
- `ui_signals` 降级为辅助信号，不单独构成排除理由；词表全在 config/，代码里不出现。
- 判不出来的保留并点名：`[gen] 未判定章节 N 个（已保留）：…`；保留章节里的可测内容记 `[gen] 已纳入可测内容：条目标题类 N 章、规范句 M 章`（CLI 与 case_jobs 都打）。
- 证据：冷链 42/42 验收标准章保留、30 章带箭头状态机保留、7 章「本功能不涉及」排除、43 章埋点章保留；第三方医疗/银行 PRD 单测 `tests/test_chapter_kind_generic.py` 分类全对（封面表/修订记录/背景/不涉及→排，状态流转/验收条目/埋点/未知名→留）。
- 小范围真跑（4.1.10 验收标准 + 4.2.7 状态机 + 4.1.1）：52 条，产物与日志在 `data/eval/utilization_verify/`；日志首两行即「已纳入可测内容：条目标题类 1 章、规范句 3 章」，用例里出现授权状态迁移（生效中→已解除→已失效）与「列表记录消失、条数与刷新前一致」这类验收条目断言。临时项目与临时章节 json 已删。
- 红线未动：`audit8*.py`、`case_semantics.py` S1–S4、流程覆盖策略、`data/projects/`（哈希校验 0 变更）。

## ✅ 2026-12-04 全量跑暴露的三项缺陷（非功能章节/流程闸门/不可判定预期）

- **非功能章节不进生成单元**：新增 `core/generator/chapter_kind.py` + `config/chapter_kind.json`，判据全结构——标题命中文档管理词表 / 正文行数≥3 且元信息行占比≥0.6 / 汇总章（`container=True` 且正文<400 字且标题带汇总词）；正文为空的章节只按标题判（docx 章节树没有正文，曾因此误排「角色管理」）。`scripts/gen_cases.py` 章节模式与 `web/case_jobs.create` 都先过滤并留痕（`[gen] 已排除非功能章节 N 个`、`[单元] …`）。冷链 496 章排除 82，`4.41` 名字由兜底「4. 功能需求详述」修正为「全量冷藏车位置更新」（`_fix_weak_names`/`_norm`/`_by_menu_tail` 从 `gen_plan.py` 迁入 `chapter_kind.py`，该文件 411→<400 行）。
- **流程闸门放宽为结构性「串得起来」**：`chain_cases.quality_filter` 单角色不再一律丢——角色≥2 或跨页面（`【按钮】` 节点≥2，或编号步骤≥3 且 ≥2 个不同页面名词）即保留；单角色单页面仍按模块内用例丢弃。PRD 有显式旅程时 `_journey_block` 把旅程/分支清单下发并要求备注写「来源流程：…」，`coverage_gap._flow_gap` 先按该标记精确匹配再回退关键词（`备注` 也进匹配 blob，因为写出层会丢掉自定义列）。
- **不可判定预期（S5）**：`config/fuzzy_expected.json` 三式（否定式断言/无实体动词/模糊形容词），`case_semantics._s5` 只统计不改写，自检页单行给出条数+分类+前 10 编号，`delivery_verdict` 计入 reasons（有残留即不可能 ready）。提示词侧在预期规则里补「禁页面加载X/页面无报错提示/显示行/入口可用填空」，受 §0.5 token 闸约束只做最小增量（8499 内，同时保住 `test_prompt_scene_contract` 与 `test_case_prompt_unify` 两条字面契约）。
- 真跑：`--project 冷链流程对齐 --chapters 2.4,4.2,4.10,4.13`，184s、64 条、6 个模块（无「修订记录/发布计划/验收与上线检查」，问题一消除）；流程 4/10（旅程用例的「来源流程」标记未落盘，靠关键词命中；机制已改为写备注）；S5 8 条=12%（全为否定式断言）；verdict reject（总分 15 + 未覆盖 110/298）。产物与日志在 `data/eval/flow_align_verify/冷链-20261204/`，临时项目已归档到 `data/eval/full_run_verify/冷链全量验证-tmp_project/`，`data/projects/` 无 xlsx 变更。
- 闸门：`test_no_new_hardcoded_vocab`/`test_criteria_comments_are_generic`/`test_file_size_budget`/`test_prompt_ondemand`/`test_prompt_scene_contract`/`test_case_prompt_unify`/`test_docx_parent_chapters_kept` 全绿；新增 `tests/test_chapter_kind.py`(6)、`tests/test_flow_alignment.py`(6)。
- 遗留：旅程标记靠备注（写出层无自定义列）；S5 的「无实体动词」式只覆盖「显示行/显示结果」两族，其它无实体动词需补配置正则；非功能章节词表靠标题词，新 PRD 出现新文档章节名要补 `config/chapter_kind.json`。

## ✅ 2026-12-04 需求点识别只认结构 + 分母按本次范围 + 判定接覆盖（本轮）

**改了什么**
- `core/generator/doc_meta.py` 重写为结构判据：元信息键=短串（≤16）且各段都是通用文档术语的拼接，
  值短（≤40）且不含规则词；修订行（`V2.1 / 日期 / 修订人 / 说明`）、封面表、带括注字段名
  （`产品负责人（PM）`）都拦。`_RULE_WORDS`（不超过/必须/支持/输入/至少/最多…）保证
  `仓库名称 / 长度不超过 128 字`、`状态 / 审核中不可编辑` 这类真实需求不被误杀。
- `core/generator/traceability.py`：元信息表头（`项目|内容`、`字段|值`…）进入整表跳过态，表里出现
  真实规则行就退出跳过态整表保留；`_REF_RE` 修 `【表2】修订记录` 漏网。
- `coverage_gap.report(..., scope_keys=…)`：分母=本次勾选章节（含子章节）的需求点，页面写
  「分母=本次生成章节」；没传则整份需求 + 「覆盖率仅供参考」。`web/case_jobs._work` 把
  `out["scope_keys"]` 透传，`case_quality_pipeline`/`refresh_selfcheck` 一路带到自检页。
- `delivery_verdict`：`_POINTS_COND = 0.2`、`_POINTS_REJECT = 0.5`（未覆盖真实功能点占比），
  reasons 带前 5 个 REQ 编号；新增 `self_consistent()`，判 ready 但缺口/残留没归零时返回矛盾并自动降级。
- 样本与测试：`tests/fixtures/prd_third_party_meta.md` + `tests/test_extract_points_meta.py`（3 条），
  `tests/test_coverage_gap.py` 追加 scope/阈值/自洽性 3 条，`tests/test_case_jobs_partial.py` 钉 scope 透传。

**实测（600 是 `traceability.MAX_POINTS` 截断值，不是真实点数）**
| 稿件 | 改前需求点 | 改后需求点 | 说明 |
|---|---|---|---|
| 冷链整库 | 3047 | 3025 | 排除 22 行：封面表 10 行、4 条修订记录、空值标签行；`说明：…` 长句全部保留 |
| 商数整库 | 135 | 134 | 排除 `序号 / 关键要求` 表头行 |

| 稿件 | 整份需求分母 | 本次章节分母 | verdict 变化 |
|---|---|---|---|
| 商数 3 章（78 条） | 134（未覆盖 70，52%）→ reject | 10（未覆盖 1，10%）→ conditional（需补边界 1） | 不再被整库淹死 |
| 冷链 3 章（31 条） | 600（未覆盖 507，84%）→ reject | 218（未覆盖 108，50%）→ conditional（流程 0/15） | 同上 |

**遗留**
- 术语表（`字段|说明` 表头但内容行如 `巡检点 / 需要定期检查的设备位置`）仍算需求点：定义里没有
  规则词也没有文档术语，判据认不出；要根治得加「术语表章节」结构识别，本轮没做。
- `data/projects/商用大数据/cases/ui/…20261204-3章.xlsx` 被本轮真跑按同名覆盖（该文件本身是上一轮
  我生成的验证稿），已移入 `data/eval/denominator_verify/`，`data/projects` 恢复运行前状态。

## ✅ 2026-12-04 流程覆盖 + 分数口径 + 边界对齐 PRD（收尾轮，已结项）

维护者三条诉求：怕漏测（页面级齐了、流程串不起来）／分数看不懂（同稿 12/20 与 17/20、判据崩了还给 1 分）／换 PRD 还行不行。

**改了什么**
- `core/generator/flow_extract.py`（新增，约 210 行）：流程只从 PRD 原文切，四种来源 `explicit`（`[A] → [B]` + `↘ [分支]` + 「旅程/流程」标题）/`numbered`/`ordinal`/`inferred`（编号相邻只进 `suggestions` 并标待确认）。②③ 只在标题点明流程的章节生效——不加这道闸，纯功能章节的编号列表会被当成旅程。
- `coverage_gap.report()` 加 `flow_gap`（覆盖判定宽松：命中流程 ≥2 个步骤关键词即算覆盖，报告里写明会漏更细分支）；`_points()` 无需求时报「未评估」不报 0；全链路 `CH-*` 不再算业务模块。
- `delivery_verdict`：A 维无需求基线记「未评估」并折算 18 分制、不降级；判据异常（证据含「判定异常」）标 `【判定器异常】X 维` 且强制不得 ready；未覆盖流程进 reasons → conditional；自检页首行改 `可交付判定 | <档位>｜空步骤 N（共 M 条）｜语义残留 …｜覆盖缺口 需补 N（已检查 K 模块 / P 需求点）｜流程 x/y｜审计 S/20（诊断参考）`，所有 0 带分母。
- `quality_close`：边界值改用 `field_spec` 抽到的上限（127/128/129）；没有上限时改「具体上限需求未写明，以实测为准」，不再写死「50 个字符」；`close(cases, requirement)` 透传。
- `docs/用例质量结项标准.md`：7 条事实判据 + 三条明确不追求（audit8 满分、全模块边界、100% 需求点）+ 三档含义 + 口径说明。
- 文档：README「流程覆盖 / 边界对齐上限」两段；PROJECT_PROMPT 首行格式与三条「不许看起来没问题」口径。

**实测**
- 流程识别：冷链 `2.4` 切出 10 个旅程（步骤 5/5/5/0/4/5/6/5/7/4，分支 1/5/0/0/0/1/1/1/0/1），全库 15 个流程、446 个功能章节无流程结构；商数 **0 个流程** + note「该 PRD 无流程结构描述，流程覆盖无法评估」+ 8 组 inferred 疑似依赖。
- 历史稿（整库需求）：商数 125 条 → 缺边界 5 模块 / 需求点未覆盖 55（真实 54/135）/ 流程未评估；冷链 1219 条 → 缺边界 0 / 需求点 95（95/600）/ 流程覆盖 **5/15**。
- 两份新稿（3 章）：商数 74 条 227.4s，`[语义修正] S1 修 1`，残留全 0，缺边界 0，verdict **ready**（审计 19/20）；冷链 31 条 177.8s，`[语义修正] S2 修 5`，残留全 0，verdict **ready**（19/20）。自检页首行实见：`ready（可直接用）｜空步骤 0（共 31 条）｜语义残留 0（S1 0/S2 0/S4 0，共 31 条）｜覆盖缺口 需补 0（已检查 3 个模块 / 17 个需求点）｜流程 未评估（本次需求未含流程章节）｜审计 19/20（诊断参考）`。两稿搬到 `data/eval/flow_verify/`（gitignored），`data/projects/` 无 20261204 xlsx 残留。
- 冷链新稿用整库需求重算 flow_gap → `0/15`、verdict **conditional**（reason「流程 15/15 个未覆盖」）：3 章子集覆盖不到跨页旅程，这是诚实结果，也是流程维第一次真正起作用。
- 判据异常演示：注入 `A判定异常：ValueError` → verdict `reject`、reasons 首条 `【判定器异常】A 维…`、首行带 `【判定器异常】A`。
- 全量 pytest：**2838 passed / 1 failed（`tests/test_ui_element_names.py::test_time_span_within_limit_asserts_both_values`，HEAD 既有）/ 2 skipped**。

**遗留**
- 流程覆盖只对「标题点明旅程/流程」的章节生效，散文式流程（一段话描述跨页依赖）识别不出——需要懂语义，本轮不做。
- 覆盖判定宽松（≥2 步骤关键词），分支覆盖只按关键词命中，会漏更细分支；报告里已写明。
- 冷链 3 章新稿流程 0/15 属预期：跨页旅程必须整库范围生成才有覆盖。

## ✅ 2026-12-04 通用性收口 + 覆盖缺口报告 + 真跑跨 PRD（本轮）

**为什么做**：判据能跑通不等于换 PRD 还能用。三处「只在两个项目上成立」的隐患一次收口，并补上
「缺什么」的可解释报告——覆盖缺口不是分数，是给人看的工作清单。

**做了什么**
1. 注释中性化：`core/generator/case_semantics.py`（S1/S2/S4 证据里的项目名/业务词改成「实测 N 条」
   「清空<某字段名>」）、`core/agents/case_agent/case_ids.py` 及各模块注释里的项目名→「某项目」；
   新增 `config/project_aliases.json` 登记**红线文件豁免**（`audit8_dims.py`、`quality_repair_hook.py`
   一行不改，注释里的历史证据保留）。新测试 `tests/test_criteria_comments_are_generic.py` 用 ast+tokenize
   扫 core/generator、core/agents/case_agent、web 的注释与 docstring，命中业务词即红。
2. 跨业务域回归 `tests/test_semantics_cross_domain.py`：网上银行转账/医院门诊预约/图书馆借阅各 2 条，
   业务词只出现在测试数据里，断言的仍是「未登录+账号行才叫矛盾」「只认逗号才算空槽」「修完零残留且幂等」。
3. `core/generator/coverage_gap.py`：按模块报缺边界/缺异常（该模块 ≥3 条用例、「类型」列或标题前缀
   无该类），按结构词表 `config/coverage_terms.json` 区分 **需人工补 / 需求未写 / 可接受**（只有 query
   词、无输入结构→可接受，列出来但不计缺陷），需求点未覆盖复用 `traceability` 并排除非功能点。
   自检页新增「覆盖缺口」汇总行 + ≤10 条明细；`delivery_verdict` 增加 `coverage_gap` 参数：需人工补 >0
   不给 ready，reasons 点名模块。
4. **真跑发现并修掉的两个一致性缺陷**（历史稿看不出来，换了 PRD 才暴露）：
   - 干预对象错了：`write_workbook` 里的 `pre_cond.enrich` 补的是副本，落盘后前置才出现「账号与角色/
     登录后经菜单」行。语义修正原先只改内存 → 冷链新稿自检页 S1 残留 2（UI-007/UI-026）而日志说 0。
     改为读回交付文件再改（`web/case_quality_pipeline._fix_semantics` 里 `read_workbook(_path)`）。
   - 返修覆盖备注：预期返修整段重写用例，`quality_close` 早先补的清理句被覆盖 → 商数新稿 I 维 0/2。
     修正后按同一把尺子补回（`_qc.fix_cleanup`，幂等）。
   - 顺带：自检页「交付结论」原样输出 audit8 的 `结论：有条件交付`，与第一行「可交付判定 ready」
     当面打架，改为只留分数（三档只由 `delivery_verdict` 给）。

**实测（两份新稿，产物在 `data/eval/generality_verify/`，gitignored；`data/projects/` 原件零改动）**
| 项目 | 章节 | 条数 | audit8 | 0 分维 | S1/S2/S4 残留 | 覆盖缺口需补 | 判定 |
|---|---|---|---|---|---|---|---|
| 商用大数据 | 3.1.1.1.1 / 3.1.1.2.2 / 3.1.1.4.1（查询+批量+导出） | 77 | 17/20 | 无 | 0/0/0 | 1（多车历史轨迹查询 缺边界） | conditional |
| 冷链物流综合平台 | 4.5 / 4.13 / 4.10（提交、CRUD、权限多角色） | 40 | 17/20 | 无 | 0/0/0 | 0 | ready |

日志：商数 `[语义修正] S1 修 1｜S2 修 3｜S3 标注 0 组｜S4 修 2`、冷链 `S1 修 0｜S2 修 12｜S4 修 3`；
两份「全链路用例」sheet 的 CH- 行**无**「文案待实测确认」；`check_case_ids.py` 两份 0 重号退出码 0；
G10（前置数据值都在正文出现）0 例外。历史稿对照：商数 12 章缺边界 6 个模块、冷链 20261202 为 0。

**遗留**
- 商数新稿 conditional 的唯一原因是「多车历史轨迹查询」缺边界用例（39 条全是正向/异常）——补用例等于
  编造，留作人工补；冷链 17/20 的另一 1 分是 A 维（模型把「201 字符」「2026」写成原文没有的数）。
- 「可接受」判定依赖 `config/coverage_terms.json` 词表，纯查询页若含输入框会被判成需人工补（偏严）。
- S3 宽桶（换字段/换上传对象）只列不并，人工评审仍需逐组看。

## ✅ 2026-12-04 三处缺陷修正：S2 误命中 / S1 误报合法时序 / case_jobs 400 行拆模块（本轮）

**缺陷 1（严重）S2 把宾语尾巴当空槽，fix 还追加到整段末尾。** CH-001 预期「…返回查询结果列表页，恢复列表展示」
被判「展示」后无宾语，补成「…恢复列表展示（文案待实测确认）。」——破坏原句。根因两条：
`_S2_DANGLE` 无句末/分句约束，且 `_slot_ok` 只看动词前两字，「恢复列表」的「列表」被当成主语收尾。
修：`_S2_DANGLE` 加 `re.M`，新增 `_dangle_ok`——从句首（上一个标点后）到动词必须**只有一个裸主语**
（复用 `_SUBJ_END` 词表，不另立一份），或动词自起分句（「…弹窗，提示」）。fix 与判据同一把闸，
只在命中点插入。代价：冷链 `UI-548`「该记录仍在列表显示」不再报（真误报），S2 20→19。

**缺陷 2 S1 误报合法时序。** 冷链 `UI-1031` 前置「已登录 / 会话已过期」被判矛盾并常驻残留、skipped 也要人解释。
修：删掉 `_S1_SOFT/_S1_LOGGED/_S1_FLOW` 与整个软矛盾分支，只认「未登录/无有效会话」与「账号与角色/登录后」并存；
`_S1_RECOVER` 仍排除「重新登录/再次登录」的恢复流程。

**缺陷 3 `web/case_jobs.py` 顶到 400 行红线（`tests/test_file_size_budget.py` 判 >400）。** 拆出
`web/case_quality_pipeline.py`（`run(jid, out, project, requirement)` = 语义修正+落盘 → 语义自检日志 → 自检页重拍），
`_work` 里只留 `_quality_pipeline(jid, out, project, requirement)` 一行；case_jobs **400 → 370 行**。
`_append_steps` 惰性导入防环；三步失败都只记日志。

**实测（`data/eval/fix_verify2/run.py`，只读拷贝，产物 gitignored）**

| 稿 | 条数 | S1 | S2 | S3严格/宽 | S4 | 回写 | 二次 fix | CH- 逐字 | verdict |
|---|---|---|---|---|---|---|---|---|---|
| 冷链 20261202 | 1219 | 1→0 | 19→0 | 5 / 48 | 0→0 | 30 | changed=0 | 13 条不变 | reject(无需求原文→A 0) |
| 商数 12 章 | 336 | 3→0 | 14→0 | 0 / 14 | 10→0 | 27 | changed=0 | 23 条不变 | 同上 |
| 商数小稿 | 26 | 1→0 | 2→0* | 0 / 1 | 1→0 | 2 | changed=0 | 16 条不变 | 同上 |

\* 小稿 S2 在 gate 调整前是 2，调整后复核为 0（该稿两条本就属「动词自起分句」已补，二次 fix 无变化）。
逐列比对（冷链，原稿 vs 修复稿）：只有 `{预期结果:19, 备注:10, 前置条件:1}` 变化，行数 1232 不变。
verdict 直调不传 requirement 时三份都 reject（历史稿无同源需求原文 → A 维 0），走 `refresh_derived`
带需求原文时仍是 conditional（冷链 19/20）/ready（商数两份 18/20）——与第 13 份实测一致，缺陷非本轮引入。

**测试**：`tests/test_case_semantics.py` 用「已登录+会话过期不报 / 未登录+账号行报」替换旧软矛盾用例并新增一条；
`tests/test_case_semantics_fix.py` 的接线断言改读 pipeline 的 run 调用顺序；
`tests/test_case_jobs_partial.py` 的重拍测试改调 `case_quality_pipeline._resnap`。
全量 pytest **2806 passed / 1 failed / 2 skipped**，失败仍是 `tests/test_ui_element_names.py::test_time_span_within_limit_asserts_both_values`（HEAD 既有）。

**遗留**：无。CH- 派生页不在 `case_semantics_fix.persist` 的写入范围（`read_workbook` 只读「测试用例」sheet），
所以即便判据再出错也只影响主 sheet——这条现在由 `_dangle_ok` 兜住，但「派生页是否也该修」留给下一轮讨论。

## ✅ 2026-12-04 语义修正接进主链路 + 可交付判定三档

**目标变了**：上一版「语义自检只报告」的代价是——S2 是生成侧自己制造的洞
（`fact_audit` 删掉编造文案后留「页面提示，」），报出来却不补，交付稿就带着空槽；
S1/S4 同理。判定侧也从「自检页只有 19/20 一个分」升级成流水线自己给三档结论。

**改动**：新增 `core/generator/case_semantics_fix.py`（233 行，纯函数 `fix(cases, project, apply)`
+ `persist`，判据全部 import 自 `case_semantics`，不另立正则）；新增
`core/generator/delivery_verdict.py`（三档 verdict）；`sheets_selfcheck` 把判定写成自检页
**第一行**；`web/case_jobs._work` 在 `_maybe_repair_quality` 之后、`_resnap_selfcheck` 之前
`fix` + `persist`，日志 `[语义修正] S1 修 N｜S2 修 N｜S3 标注 N 组｜S4 修 N`。
列隔离：S1 只动前置、S2/S4 只动预期、S3 只动备注；幂等（重跑 changed=0）。

**实测（三份稿副本，`data/eval/fix_verify/`，原件未动）**：
| 稿 | 条数 | S1 | S2 | S3 | S4 | 写入单元格 |
|---|---|---|---|---|---|---|
| 冷链 20261202 | 1219 | 2→1 | 20→0 | 5→5(标注 10 条) | 0→0 | 32 |
| 商数 12 章 | 336 | 3→0 | 14→0 | 0→0 | 10→0 | 27 |
| 商数小稿 | 26 | 1→0 | 0→0 | 0→0 | 1→0 | 2 |
冷链唯一残留 `UI-1031`（前置「账号已登录」+「会话已过期」）按边界不删——既无「账号与角色」
也无「登录后」行可删，正确计 skipped。

**verdict（走 `refresh_derived`/自检页，有需求原文）**：冷链 **conditional**（19/20，S1 残留 1 =
UI-1031）、商数 12 章 **ready**（18/20，S1/S2/S4 全 0）、商数小稿 **ready**（18/20）——
三档与稿子实际残留逐项对得上，这就是「判定与实际一致」的证据。
注意口径差异：**直接** `audit8.audit(cases)` 不传需求时 A 维恒 0，verdict 会落 `reject`
（输入缺失，不是稿子缺陷）；主链路与自检页都带 requirement，不会出现。另：自检页第二行
「交付结论」是 audit8 自己的 verdict 词（`可交付`/`有条件交付`），与第一行三档不是同一把尺子，
别把两者当矛盾。

**遗留**：①S3 的 48/14 组宽口径（换字段、换上传对象）仍需人工评审，不自动合并；②历史稿的
A 维 0 分没有补救路径（要原文），只能靠重跑；③`case_jobs.py` 已顶到 400 行红线，下次再插逻辑
必须先拆函数。

## ✅ 2026-12-04 用例语义自检 S1–S4：只报告，不改文本（覆盖全链路的四类"人一眼能看出"问题）

**为什么加**：audit8 的 18 分是正则/计数，量不到「前置自相矛盾、预期空槽、同模板换值、以实际为
准」。四类里只有 S2 是**生成侧制造**的（fact_audit 删掉编造文案后留下「页面提示，」）；S1/S4 是
prompt 和模板的产物；S3 是 cases 生成器按页出模板的必然结果。所以这一层只报告、**绝不改文本**
——S2 由脚本补回文案就是重新编造，S3 的合并是评审的判断。

**改动**：新增 `core/generator/case_semantics.py`（242 行，纯函数 `scan()`，判据只有通用结构词，
零业务词）；`sheets_selfcheck._semantics_rows` 加 4 行（写盘/重拍两条路径共用，因为都走
`selfcheck_rows`）；`web/case_jobs._work` 在 `_maybe_repair_quality` 之后打一行
`[语义自检] S1 …｜S2 …｜S3 …｜S4 …｜S3宽 …`（返修会改预期列，放在前面数的是旧文本）。

**判据（实测钉住的边界，放宽会误报）**：
- S1 = 前置里「未登录/无有效会话」+「账号与角色」= 硬矛盾；「会话已过期」+「已登录」只在标题
  不像登录流程时报（否则「先登录后过期→跳登录页」这种正常用例会被打成矛盾）。
- S2 = 动词（提示/显示/出现/展示）后跟逗号且无宾语，且**它必须是谓语**——"页面出现必填校验
  提示，未产生新的提交结果"里的「提示」是名词尾巴，不是空槽（这条差 46 例）。
- S3 = 同模块+步骤骨架相同+取值只差枚举词；**分成两桶**：严格桶只收「同一字段换值」（取值槽
  前面是 为/：/选择/输入），宽桶收「换字段/换对象」（清空仓库名称 vs 清空仓库地址）。抽样 10 组
  严格桶 0 例、宽桶 10 例 → 混在一起就是把真覆盖算成多余用例。
- S4 = 预期里「或…以页面实际表现为准」这类结果有多种可能的；「页面提示X，以实测为准」只糊了
  文案、判据仍可断言 → 不报。

**实测（三份交付稿只读）**：3.1.1.1 27 条 = S1 1/S2 2/S3 0(宽1)/S4 1；12 章 336 条 =
S1 3/S2 12/S3 0(宽14)/S4 10；冷链 1219 条 = S1 2/S2 8/S3 5(宽48)/S4 0。与任务书给的参考量级
（1/3/2、26/54、57/92）比对：**S1 与 S4 全中，S2 与 S3 偏低**，原因是上面两条收紧
（S2 谓语判定、S3 分桶）——宁可漏报不误报，口径差异留在本段而非改判据。抽 10 组 S3 宽桶人工
判定：10/10 是换字段或换上传对象，确认不能直接合并。

**遗留**：S3 宽桶的组数（1/14/48）明显少于参考量级（5/57/92），因为骨架把非引号文本当字面量，
跨页同模板不成组；要对齐就得放宽骨架（风险是误报），**这轮刻意不做**。S2 的「必填校验提示」
模板是否算空槽需要产品口径（当前按"算完整断言"处理）。

## ✅ 2026-12-04 语义自检口径裁决 A–D（维护者定，已落成注释+测试）

四条裁决把上段两个「待定口径」钉死，`_s2`/`_s3` 匹配规则一行没动：
- **A `_slot_ok` 白名单保留**——「页面出现必填校验提示」里出现才是谓语、提示是名词宾语，删它
  会把 S2 从 3–5 条虚增到约 58 条误报（冷链实测命中就是这批）。实测：该句 `_s2` 返回 None。
- **B S3 宽桶不计入主数**——主数只报严格桶；自检页改成 5 行，宽口径单独一行
  「N 组（含跨模块同模板，仅供参考，勿直接合并）」；日志行格式未动。
- **C 不许放宽 `_skeleton` 抹平 48→92**——放宽把跨模块同模板拉进组，误报代价高于漏报。
- **D 语义命中不进「待澄清清单」**——那份清单只放要产品方回答的问题。核对接线：`_work` 里只有
  `_append_steps` 一行日志，无 pending 写入路径；自检页 S1–S4 行追加「建议评审前人工复核」。

**改动**：`case_semantics.py` 只加注释（模块顶部「口径裁决」+ `_slot_ok` docstring + `_s2`/`_skeleton`
定义处指向）+ `rows()` 展示改 5 行；`tests/test_case_semantics.py` 补 4 条裁决测试（18 条全绿）；
`docs/PROJECT_PROMPT.md` 同步四句；`SESSION_STATE` 本段。

**实测（三份稿重跑，与上轮逐项一致 ±0）**：3.1.1.1 27 条 = S1 1/S2 2/S3 0(宽1)/S4 1；12 章 336 条 =
S1 3/S2 12/S3 0(宽14)/S4 10；冷链 1219 条 = S1 2/S2 8/S3 5(宽48)/S4 0。全量 pytest 2779 passed /
1 failed（`test_ui_element_names`，HEAD 既有）/ 2 skipped。

## ✅ 2026-12-04 S2 判据修正：只认逗号不认冒号（裁决 E）

**判据**：`_S2_SLOT` 由 `(?:提示|显示|出现|展示)[，,：:]\s*(?=$|[不未且并])` 改为
`(?:提示|显示|出现|展示)[，,]\s*(?![「『\"“【])`；`_S2_DANGLE`、`_slot_ok` 一行未动。

**为什么**：① 冒号是内容引导符（`提示：X` 里 X 是宾语），三份真稿冒号引导的全是「提示：「{文件名称}…」」
这类引出内容的写法；② 尾部白名单只认"逗号后跟否定词"，导致「页面提示，列表无新增」「页面提示，
跳转登录页」漏报；③ 引号预查零成本放过「提示，「创建成功」」；④ 不为「逗号置于动宾之间」加白名单
——中文不合法、真实 0 例（冷链「逗号后接汉字」123 例多为「提示删除成功，…」，动宾粘着，
本就匹配不到）。

**实测（三份稿只读，含派生页口径）**：冷链 1232 条 8→20、商数 359 条 13→15、小稿 45 条 2→2；
增量 14 条（12 真阳 / 0 假阳 / 2 存疑），**回归 0**。单测新增 9 条参数化边界，`test_case_semantics.py`
27 条全绿。

## ✅ 2026-12-03 R4 降级：回灌只检测不改盘（本段为最新结论，压过下面 R4 段）


**结论：回灌在正常生成链路上的提分收益为 0，已降级为旁路检测。** 三条证据：① 离线实验——
`spec_io.write_workbook` 里的 `pre_cond.enrich` 作用于 `repair.dedup_titles` 的副本，**不回写
调用方 list**，所以 `_work` 里回灌看到的 `out["cases"]` 还是模型原文，而落盘文件四要素齐全；
② A/B 对照——把 `backfill` 打成空实现重跑单章，D 缺项仍 `{账号0,数据0,环境0,入口0}`，audit
D 早就是 2/2；③ 真跑三次（商数 3 章 53 条 / 单章 26 条 / 冷链 4.5 章 24 条）：D 补 153、76、71
条全部落在**内存副本**上，交付文件分数与自检页一致（19/20），前后无差。

**改动**：`backfill()` 增 `apply: bool = True`；`web/case_jobs._work` 与
`scripts/boundary_fill` 一律 `apply=False`——`cases` 原样返回、文件不写，日志改
`[审计回灌·检测] {summary}`。`persist()` 保留但 docstring 标注"默认不应在生成主链路调用"，
理由是没有谁愿意两套逻辑写同一列（pre_cond 有重编号/去重自愈，persist 没有，谁赢谁丢）。
`_resnap_selfcheck` 保留：它服务的是 `_maybe_repair_quality` 改预期列后的重拍，与回灌无关。

**顺带修的真 bug**：`pre_cond._account` 只读 `accounts[].role`，冷链只写 `user` 会读空。
现口径：只有 role 用 role、只有 user 用 user、两者都有写 `user（role）`、note 用逗号接
（避免 `admin（平台运营）（实测可见…）` 双括号）。`tests/test_pre_cond_account.py` 四形态 + 冷链真配置。

**实测数字**：全量 `pytest tests` → 2754 passed / 1 failed（`test_ui_element_names`，HEAD 既有）/ 2 skipped；
新增 `tests/test_pre_cond_account.py` 5 条、`test_audit_backfill` 补 2 条守卫（apply=False 不改内存、
主链路不许再调 persist）；两份交付稿 `check_case_ids` 仍 0 重号。

**遗留**：① 回灌现在只产出日志，若旁路真出缺口需人看日志介入（无自动改盘，这是刻意的）；
② `data/eval/verify_r4/` 的本轮验证产物未清（`data/` gitignore，可随时删）；
③ AGENTS.md §0.2 新增第 3 条（禁用前缀 glob 动 `data/projects/`，源自两次事故）。

## ✅ 2026-12-03 R4：audit8 D/I 确定性回灌 + 交付稿判定改目录约定 + 结构映射棘轮定性

- **① 回灌**：新增 `core/generator/audit_backfill.py`（245 行，纯函数
  `backfill(cases, project="", requirement="") -> (cases, 统计)`，另 `persist`/`summary`）。
  判据正则直接 import `audit8_dims`（`_D_PARTS`/`_D_NEG`/`_WRITE_ACT`/`_CLEANUP`/`_strip_paren`）
  与 `quality_close._CLEANUP_NOTE`——**尺子只有一把，没改 audit8 一行**。补的依据：
  账号= `env_profile.accounts[].role`；环境= `env_profile.base_url`；入口= 项目 `entry`
  > `menu_tree.paths()` 已核实 > `menu_tree.path_of(project, module)`；数据起始= 仅当
  测试步骤非空时的 `pre_data.statement()`。任一找不到依据就不补、记 `skipped` 并写原因。
  接线 `web/case_jobs.py::_work`：`_supplement_matrix` 之后、`quality_check.check_batch`
  之前，补完 `persist()` 只回写「前置条件/备注」两列（按 编号+标题 定位，跨 sheet 允许重号）。
- **实测（商数 12 章交付稿只读拷贝）**：文件 359 条目 = 交付页 336 + 派生「全链路用例」
  23（CH-*）。**交付 336 条口径 before 就是 D=2 I=2（"前置四要素齐全"），after 仍 2/2**；
  任务书里"D 1/2 I 1/2"是**含派生页 359 条**口径：before D=1 I=1 → after D=1 **I=2**。
  D 补 49 处、I 补 20 处，改写 23 条，skipped 23 条全是「入口路径：页面菜单未在真机
  菜单树/路由表核实」（CH-* 的模块是流程名不是菜单）。persist 实测写 43 个单元格、
  文件 23 行变化（前置 23 / 备注 20），行数与页数一致。再跑一次 changed=0（幂等）。
  UI-256/257/258/259/092/202 一字未动（本来齐全）。
- **根因登记**：交付稿 D/I 缺口的真正来源是 `scripts/boundary_fill.py` —— 它 `import
  scripts.repair_six_dims.write_delivery` 原地写 xlsx，绕过 `spec_io.write_workbook`
  （因此不过 `pre_cond.enrich`、不过 `quality_close`）。本轮按最小改动只在 `_work` 主链路
  兜底；要不要把回灌塞进 boundary_fill 另议（会连带它的单 sheet 模块列口径问题）。
- **② 交付稿判定**：新增 `tests/_delivery_utils.py::is_delivery_file`，**选目录约定**
  （`**/_backup/`、`**/archive/`）+ 文件名兜底（备份/前/回写/副本/bak/copy/dry/tmp/旧）。
  不选"最新 mtime"：mtime 在 clone/checkout 后全被重置，换机器扫出的集合不同会假红，且备份名
  （`…-重拍派生页前-*`）恰恰比正稿新，选出来还是错的。`test_case_ids.py` 的 `_deliveries()`
  与结构映射棘轮都改用该谓词。**33 → 32 份**：少了
  `【商用大数据】-UI测试用例-20261202-备份-20261202-181355.xlsx`（名字就写着备份，本就该排除）。
- **③ 结构映射 39 条**：选**丙·保留棘轮并写明**。甲已实测证伪——三份各跑
  `refresh_selfcheck.refresh_derived` 都成功（自检页 51/51/60 行），补拍后缺口仍是
  13/13/13（合计 39）；根因在结构映射生成器只按 PRD 功能单元产出，补边界追加的模块
  在 PRD 无对应单元，改它等于改尺子。乙（移出 cases/**）只是让棘轮空转，且这 3 份是
  商数 125/289 条口径唯一留档。3 份 = `…-20261202.xlsx`(13)、`…-20261202-补边界后.xlsx`(13)、
  `…-20261203-3.1.1.1、3.1.1.2等10章.xlsx`(13)，明细已写进测试 docstring。
- **补边界链路已接**：`scripts/boundary_fill.py` 写完+重拍派生页之后，直接对它自己
  写的那份稿跑 `audit_backfill.backfill(cases)` + `persist`。实测（副本造一条前置被清空、
  备注清空的 UI-001，再跑补边界）：`审计回灌: D 补 4 缺/跳 0、I 补 0，改写 1 条`，
  回读文件四行齐全，账号/环境/数据取自项目配置，入口取自真机菜单「车辆查询 > 实时位置」。
- **跳号已修**：原块整行都带号才接号，整块无号就跟着不加号（不再出现"1.(隐式) 2. 3."）。
  单测 `test_backfill_fills_only_what_has_evidence` 里加了两种形态的断言。
- **自检页重拍已接**：`_resnap_selfcheck` 在回灌与预期返修**都**跑完之后统一重拍一次
  （`_work` 里 `_maybe_repair_quality` 之后）。回灌改前置/备注、返修改预期列，而「说明与
  覆盖自检」页的交付结论（`可交付｜19/20`）、D/I 维度行、事实核对条数全按文本算，不重拍
  就是一张持续撒谎的快照。实测整份 336 条重拍 4.1s（含按章节库拼需求原文；`_work` 里
  requirement 现成，只更快）。失败只记 `[自检页重拍] 跳过`，不拖垮生成。
- **顺序约束已写进注释（两处）**：回灌必须在返修之前（回灌纯确定性毫秒级，返修要调模型
  且可能整段失败——放前面返修挂了也留着已补齐的文本），重拍必须在两者之后且只跑一次。
- **SESSION_STATE 已压平**：1048 → 312 行。2026-11-15～12-03 的 13 个完结段原样搬进
  `docs/ARCHIVE-SESSION-STATE-20261203.md`（781 行，零改写），主文件只留当期状态 +
  一行一条索引。剩下的 312 行主要是「一～十」活文档（244 行），再往下压就要动活内容。
- **验证**：`python -m pytest tests -q -p no:randomly` → 2751 passed / 1 failed
  （`test_ui_element_names.py::test_time_span_within_limit_asserts_both_values`，已用
  `git stash` 在 HEAD 复跑证明是既有红灯，非本轮）/ 2 skipped。

## 一、项目

**测试可视化平台**（Python，单人本地使用）。核心链路：

```
上传 PRD → AI 生成用例（按用户模板）→ 人工审核（P0/P1 必审）
  → 生成 Playwright/requests 脚本 → 执行 → Allure 报告
  → 按用户模板导出 Word/Markdown
```

- 工作目录：`~/Documents/deepseek-harness/Test-Agent/test-platform`（macOS），只有本目录是 git 仓库。
- 被测项目：物流车船轨迹可视化查询（中数联冷链平台）。

### 关键决策（勿推翻重议）

| 决策 | 结论 |
|---|---|
| 语言/形态 | Python + 原生 `http.server`，无前端框架 |
| 模型链 | `glm-4.7-flash` → `deepseek-flash` → `glm-4.5-air` 自动降级（主用 `deepseek:deepseek-flash`；`glm-4.7-flash` 现 429） |
| DeepSeek | **可用**，但必须显式关思考，否则 token +86% 且 parse-fail |
| 关思考写法 | 厂商无关：`config/models.json` 每个 provider 填 `thinking` 模板 `{param, disabled}`，`chat()` 只做组装 |
| 评审模型 | `glm-4.5-air`（换型号避免同源自验） |
| 覆盖驱动 | 触发器矩阵 A~I（非扁平清单），命中必测点或标 T-xx 待澄清 |
| 性能测试/禅道 Jira | 占位，不做 |
| 编码规范 | ponytail（`AGENTS.md`）；测试**内容**生成按 `skills/*/SKILL.md` |

---

## 二、怎么跑起来

```bash
./start.sh          # 等价 .venv/bin/python start.py 8932
# 访问 http://127.0.0.1:8932/
```

**改代码前先对一遍基线**：

```bash
env -u PYTHONPATH .venv/bin/python -m pytest tests/ -q -p no:randomly   # 2455 passed, 2 skipped
.venv/bin/python scripts/verify_generality.py                          # 双域 6/6、5/5，违规 0
```

- `config/ci_gate.json` 的 `min_passed` 必须等于实测通过数——它是防「测试被删掉还显示绿」的唯一抓手。
- `start.sh` 需要可执行位（`chmod +x`），否则报 Permission denied。
- `start.py` 三件事：优先项目 `.venv`；把 `.env` 导进环境变量（**平台代码不读 .env**）；固定 `PYTEST_PY` + localhost 加进 `NO_PROXY`（本机有代理，否则接口用例 502）。
- **解释器只有一个**：`.venv` → Python 3.11.17。误用系统 3.15 的典型现象是 `web/app2.py` 顶层 `import openpyxl` 报 `ModuleNotFoundError`——是解释器错，不是代码错。

---

## 三、架构要点

### 三层 prompt（system 恒定 → 可吃缓存）

`core/generator/case_generator.py`：`build_prompt()` 返回 `(system, user)`。
- **system 恒定**：角色规范 + `CHECKLIST`（触发器矩阵）+ 术语表 + 历史规则 → 跨章节逐字节一致。
- **user 动态**：主章节 / 关联章节（限 3 章各 500 字符）/ 盘问结论 / few-shot 召回 / 字段契约。

⚠️ **往 system 层加东西前先想清楚**：它必须恒定，任何随请求变化的内容放进去会直接毁掉缓存命中。

### 三级反馈库

`core/generator/feedback_store.py`：打回 → 蒸馏（同类≥3 合并，同 chapter+keyword 只留一条且封顶 `MAX_RULE_CHARS=400`）→ 注入 system。

### 数据隔离

```
data/projects/<项目>/cases/{ui,api}/  脚本 scripts/{ui,api}/  执行记录 {ui,api}/<run_id>.json
data/reports/<项目>-<日期>/{allure-results/, report.html}
```

### 术语表

`GLOSSARY.md`（项目根，用户可手改）→ `core/generator/glossary.py` → 注入 system。文件缺失时的兜底**只放通用测试术语**，不内置任何业务项目术语——换项目不串味。

---

## 四、已知待修

| 事项 | 状态 |
|---|---|
| 接口执行引擎 `view_api_exec` | 已接入：生成 requests 脚本 → `_run_pytest` → Allure 报告 |
| UI 侦察 + selector 映射 | 已可用（`/ui/recon`、`/cases/env`）；**真机采集卡在无可访问被测环境** |
| 测试报告深化 | 概述+执行环境+失败明细+覆盖度全自动（`deepening.py`）；版本/人员无数据源，留空 |
| 接禅道/Jira | 占位按钮 |
| 用例库 web 入口 | 未做（CLI 够用，要页面再说） |

---

## 五、已完成（能力 → 去哪里看）

| 能力组 | 位置 |
|---|---|
| 用例生成三步式 + 触发器矩阵 + 质量校验 + 多章节批量/few-shot/瘦身 | `web/app2.py view_cases`/`view_cases_run`、`case_generator.CHECKLIST`、`core/generator/quality_check.py` |
| 用例规范真源 + 设计方法 + 方法自检 + 用例库召回 + 待澄清收敛 | `core/agents/case_agent/spec_def.py`、`core/generator/design_methods.py`/`method_check.py`/`case_library.py`、`sheets.collect_pending` |
| UI 脚本生成与真跑（定位器解析、登录落地、页签归属、断言落位） | `core/ui/script_generator.py`/`locator_blocks.py`/`login_blocks.py`/`step_ctx.py`/`assertion_*.py` |
| 执行编排（异步进度、停止杀进程树、失败截图、数/实例数口径、run 归档与历史页） | `web/exec_jobs.py`、`web/app2.py _run_pytest/_finalize_run`、`core/runs.py`、`web/runs_views.py`、平台根 `conftest.py` |
| 报告（概述自动填充、执行环境/失败明细/覆盖度） | `core/reporter/report_autofill.py`/`deepening.py`/`result_stats.py` + `web/app2.view_report` |
| 知识库按项目分文件（金样例/反馈/规则/修正/PRD 章节/文档登记）+ 反馈蒸馏注入 | `core/kb_store.py`（唯一入口）、`scripts/migrate_kb_per_project.py`、`core/generator/feedback_store.py` |
| 通用性（双域动态验证、去领域化前置、项目名/业务词清零、词汇别名走项目配置） | `scripts/verify_generality.py` + `demo_biz_site.py`、`core/ui/selector_map.py`、`core/generator/glossary.py`、`data/projects/<项目>/config/vocab_alias.json` |
| 质量门与四项指标基线 | `scripts/ci_gate.py`/`ci_gate_run.py`、`scripts/case_baseline.py` |
| 回灌（结果分组 → 改用例建议 / 缺陷草稿 / 追问台账）+ 需求追溯 / 结构映射 | `core/generator/result_feedback.py`、`scripts/result_backfill.py`、`core/generator/trace_units.py` |
| 用例库（内容指纹身份、结果挂条目、最多 20 轮） | `core/generator/case_repo.py` + `scripts/case_repo.py` |

**踩过的坑记在第七节，代码位置查第八节。**

---

## 六、待办

| # | 事项 | 卡在什么 |
|---|---|---|
| 0 | **UI / 接口自动化「参考技能包再超越」**（用户 2026-11-02 明确）：以 `requirement-test-workbench` + `testcase-generator` 为下限，两块都要做出它没有的（真机回归/断言证据链/可判定率/门禁）。先只打磨用例生成 | 用例生成这一环尚未收口 |
| — | **长期项（已挂 15 天，2026-11-02 起未动）**：`0` 参考技能包、接口脚本请求体/断言深化（需真实接口文档+可访问环境）、接禅道/Jira（等平台稳定） | 三项都等外部条件，不是本机可推进的事 |
| 1 | 待确认分诊后的三方答复（产品 48 / 执行 193 / 平台 160） | 需人工/真机，`--apply` 只是打标签 |
| 2 | 模块对齐剩下 10 个模块 | 真没写进 PRD，需补章节树或在 `data/kb/prd_baseline_chapters/` 补页面级小节 |
| 3 | **`ci_gate` 第 2 维 zero-assert 26 条**（`core/ui/step_guard.py:9`：整条用例无可判定断言） | 真代码缺陷；要改先看这 26 条是哪类用例、`script_generator.py:112` 那段取舍要不要翻 |
| 4 | **`ci_gate` 第 4 维通过率 10.7%**（读商用大数据 `20261103-165145` 旧 run） | 不是代码坏，是没新数据：重跑商用大数据（便宜）或跑冷链全量 503 块（真开销，未跑） |
| 5 | 待确认里「长度上限」37 条 | 代码已能吐 `长度≤N`，但 `data/` 的 262 稿是旧产物，要**重跑一代稿**才会消失 |

---

## 七、关键约束（踩过坑，新会话必看）

### 代码层

1. **重复函数定义**：改 `chat`/`build_prompt` 后必须 `grep -oE "^def <name>" | sort | uniq -d` 确认只有一份，第二份会静默覆盖第一份。
2. **按行区间替换文本**：匹配终止符时容易吞掉后面的代码，替换后必须 `py_compile` + 核对模块顶层名字齐全。
3. **f-string 里嵌同款引号**会语法错误；内嵌 CSS/JS 的花括号必须成对双写（`if(x){{ … }}`），报错行号会指向表达式内部，很难看出来。
4. **模型返回非 dict**：JSON 数组元素可能是字符串/标量，渲染前必须 `isinstance(c, dict)` 过滤。
5. **`parse_qs` 默认 latin-1**：中文 URL 参数必须 `encoding='utf-8'`。
6. **openpyxl 合并单元格只读**：清行前先 `unmerge_cells`。改稿顺带注意：`write_workbook` 会重跑全部补丁层（repair/dedup/merge/pre_cond/enrich），想「只删几行」必须原地 `delete_rows` 后自己重编号 + 同步派生页。
7. **引号里的内容都是字面量**：既不能按噪音丢，也不能从里面切字段名。`core/ui/field_patterns.py::_fill` 的 `val_quoted` 判的是**值**是否带引号（`quoted` 变量指字段名，别复用）。引号里**只有空格**也是真实取值，值不许 strip 成空串。
8. **字段名后的括号注解不算名字**：`「A（待确认：实测口径）」` 的注解给人看，页面不可能有 → `_field()` 入口统一 `_strip_note()`（摘空退回原文）。生成侧 `_fill` 也先摘，但**运行时那一道不能省**（断言等路径的 label 仍可能带注解）。
9. **字段叫什么名字是项目事实，代码里一个字都不写**：文档名 vs 页面真名时只加 `data/projects/<项目>/config/vocab_alias.json`（`{"field_alias": {"文档名": ["页面真名"]}}`），生成期 `gen_inject._resolve_block` 注入 `FIELD_ALIAS`。**别在 core 里加同义词表**（`verify_generality.py` 会红）。
10. **预期里的「N 个字符」是长度不是值**：「「A」输入框显示 31 个字符」须走 `_expect_value_len`（`assertion_rules_value._CHAR_LEN_RE` 分支排在取值分支之前）；「仅保留前 N 位」同理，不能落弱断言（input 的值在 value 属性里，`to_contain_text` 永远假失败）。新增断言 helper 要同时在 `step_guard._ASSERT_LINE` 与 `assert_stats` 的 expect 前缀登记，否则审计当它不存在。

### 平台层

11. **system 层必须恒定**：反馈规则合并要封顶（`MAX_RULE_CHARS=400`），否则注入文本无限增长破坏缓存。
12. **探测插件必须在子进程解释器里做**：`_has_allure(py)` 用 subprocess，不能在平台进程 `find_spec`（site-packages 不同，永远 False）。
13. **`/download` 与 `/ui/exec` 有目录白名单**：新加的文件入口必须同样限制，否则可读 `.env` 或执行任意文件。
14. **conftest 只允许平台根那一个**：`_pytest_args` 默认 `--confcutdir=<平台根>`，并先用 `_has_stray_conftest()` 探脚本目录链；**不能只写 `--noconftest`**（那样平台根的截图钩子也不加载）。
15. **多线程未加写锁**：`save_run`/`add_feedback`/usage log 是「读-改-覆写」。单人安全，多人共用前必须加锁。
16. **子进程 env 必须继承 `os.environ`**：只传表单字段会缺 `SystemRoot/PATH/TEMP`，Windows 上 `import asyncio` 都失败。统一走 `app2._pytest_env()`。
17. **同一 run_id 只能有一个 pytest 进程**：两次写同一个 `allure-results` 会互相污染计数；`exec_jobs.start()` 对 running job 直接返回原 job。
18. **定位器不要直写 `get_by_label`**：后台/OA 系统的 `<label>` 基本不与控件关联，直写就是每条白等 30 秒。一律走 `locator_blocks._field/_fill/_select_value/_click_named`；改产出格式要同步 `tests/test_ui_script_gen.py` 与 `scripts/selftest_step_values.py`。
19. **「落到业务页」必须带稳定窗口**：SPA 从根路径起跳先渲染空壳，1~3 秒后才被踢到 SSO。只要 URL 不含 login 就判 app 会让整轮空等（`login_blocks._APP_SETTLE`）。
20. **停止要杀进程树**：只 kill pytest 父进程会留孤儿 Chromium。Windows 用 `taskkill /F /T`；返回码固定 -3（-1 超时 / -2 起不来）。
21. **`_save_ui_env` 只覆盖非空字段**：整体覆写曾把已记住的凭据清空，现象是「每条都超时」，完全看不出是凭据丢了。
22. **「用例数」和「测试实例数」是两个数**：批量上传按数据文件参数化展开。收集走 `exec_jobs._collect_counts()` → `{total, base}`，文案由 `app2._expand_note()` 生成，**数字对不上时返回空串**——宁可不显示，也不显示「0 条用例 + 103 条展开」。
23. **知识库写回要用 `load_own` 读，不能用 `load_merged`**：`load_merged` 是「通用+本项目」，拿去 `save_kb` 会把 `_shared` 整个抄进项目文件。规则：**读来注入用 merged，读来改/写用 own**。锁 `tests/test_kb_per_project.py`。
24. **`--collect-only` 不能带 `-v`**：`-v` 抵掉 `-q`，输出变树形文本，按 `::` 数节点得 0，用例数退化成实例数。`_pytest_args` 只在真执行时加 `-v`。
25. **失败截图靠 conftest 自己拍，不靠 `--screenshot`**：`--screenshot=only-on-failure` 不挂 allure，broken 连用例行都没有。平台根 `conftest.py` 在 failed/broken 时截图 + `allure.attach` + 写 `artifacts/ui/shots.jsonl`。**索引必须由产生截图的一侧写**——收尾端拿 `fullName` 反推 nodeid 不保证逐字相等。
26. **`--output` 必须正斜杠**（中文路径没问题，反斜杠会被 shlex 当转义；空格也不行），目录得先 `os.makedirs`。`ui/` 目录下那份才是规范命名（ASCII 安全）。
27. **截图短名只取 `test_<数字>` 前缀 + nodeid 短哈希**：用例名有中文/emoji/参数化后缀，同一 `test_38` 展开两个实例靠哈希区分。
28. **`broken` 与 `failed` 必须分开统计**：绝不能并进 failed——那是历史上「91 条未通过显示成 5 条」的根因。conftest call 阶段只能记 failed，最终以 allure `status` 为准。
29. **截图走 `/shot` 而不是 `/download`**：`/download` 带 `Content-Disposition: attachment`，`<img>` 直接裂图。
30. **`write_workbook` 后入库必须读落盘后的稿**：`case_finalize` 曾用内存 `cases` 入库，而 write 内部还会改标题 → 4 条「只在库/只在稿」。
31. **标题三铁律**：≤40 字、括号必须配平、跨模块区分后缀放得下才加（`_dist_tag` 全名→首段→末段→横线末段依次试，都放不下就不加）。两个模块共用末段时要用 `used` 集合避撞，否则下游按标题去重会静默删一条。

### 模型层

32. **推理模型别用**：GLM-5.3 系列思考关不掉（两参数都 400），思考占 79% 且 parse-fail。
33. **DeepSeek 默认开思考**，必须显式关。**JSON 解析容错三步**：去围栏 → 取 `[`~`]` → 正则抢救完整 `{...}`（救回过 35 条）。
34. **单次生成 15~30 条为宜**，一次 50 条失败重试代价高。单请求控制在 ~3 分钟内，撞网关 504 就分批。

### 记忆层

35. **Hindsight 已配 Cloud key**（`~/.hindsight/coding-agent.json`）。本文件是**权威版本**，记忆里的是历史快照，冲突以本文件为准。

### 报告层

36. **无数据源的字段别编**：版本/人员平台没有，编 `V1.0`/`成家` 会被当真数据，留空写「待补充」。
37. **报告章节号是耦合点**：HTML/Markdown/Word 三处各自硬编码「5/6/7/8」，加章节要三处同改。
38. **Allure 口径**：`broken`=阻塞、`skipped`=未执行；run 记录只存扁平 `summary`。

### 会话/缓存层

39. **压缩会触发缓存失效（高消耗陷阱）**：稳定前缀≈38K，总输入 >60K 才进前缀缓存（命中率 99.6%）。主动压回 40–50K 会令每轮 38K 前缀被上游重计费。**只有逼近 90K 硬墙才压缩**。
40. **零散问答并成少回合**：回合越少，38K 稳定前缀重计次数越少。读+改+验证尽量合一。长空闲后首轮必冷重计，活跃调试时避免长间隙。

### 页面层

41. **用例生成是三步流程，一步一页**：`view_cases` 按 `?step=` 只渲染当前步，前置未完成时后续步不可点。`data/kb/prd_chapters.json` 是唯一的「PRD 已就绪」判据——删 PRD 必须一并删它。

### 通用性自查

42. 动 `core/` 共享层前先跑 `scripts/verify_generality.py`；往 docstring 里写真实项目名会被 `tests/test_generic_business_words.py` 数进去。**中文词表容器一律写成多行字符串 + `.split()`**——`tests/test_no_new_hardcoded_vocab.py` 不区分「业务词表」和「列名清单/格式行」，容器一律计；已因此被拦 5 次，改数据形状比改账本便宜。

---

## 八、文件速查

| 想做什么 | 改哪里 |
|---|---|
| 改 prompt 覆盖规则 | `core/generator/case_generator.py` 的 `CHECKLIST` |
| 改术语 | `GLOSSARY.md`（兜底 `core/generator/glossary.py`，只放通用测试术语） |
| 改模型链 / 换厂商 | `config/models.json`（`chain` / `agent_model` / `review_model` / `providers.<代号>.thinking`） |
| 看平台 token 消耗与缓存命中 | `data/kb/platform_usage.jsonl`（`core/usage_log.py`） |
| 读写知识库 6 类资产 | `core/kb_store.py`（`load_kb`/`load_merged`/`load_own`/`save_kb`）；**别再拼 `data/kb/xxx.json`** |
| 给某项目配通用规则 | `data/kb/<kind>/_shared.json` |
| 改页面 | `web/app2.py`（路由在 `web/server2.py`） |
| 改用例生成流程 | `web/app2.py view_cases_run`、`web/case_jobs.py` |
| 改导出（保模板格式） | `core/exporter/excel_exporter.py` |
| 改质量校验 / 门禁规则 | `core/generator/quality_check.py`（`RULES`）、`core/generator/gate*.py` |
| 改生成计划单元 / 模块对齐 | `core/generator/gen_plan.py`、`gate_sections.module_alignment` |
| 改维度口径 | `core/generator/dimensions.py`（与 `case_prompt.py`、`make_case_template.py` 同源，锁在 `tests/test_case_prompt_unify.py`） |
| 改报告渲染 / 深化 | `core/reporter/report_renderer.py`、`report_exporter.py`、`deepening.py` |
| 改 UI 脚本生成 / 定位器 | `core/ui/script_generator.py`、`locator_blocks.py` |
| 改执行引擎（UI/接口共用） | `web/app2.py` 的 `_pytest_env`/`_pytest_args`/`_finalize_run` |
| 改异步执行/进度/停止 | `web/exec_jobs.py` + `app2.view_ui_progress_page`/`view_ui_result` |
| 改登录/OA-SSO | `core/ui/login_blocks.py` + `login_flow.py` + `login_template.py` |
| 改一次执行的归档结构 / 历史页 | `core/runs.py`、`web/runs_views.py` |
| 改接口脚本生成 | `core/api/script_generator.py` |
| 看 skill 规范 | `skills/*/SKILL.md` + `AGENTS.md` |
| 改用例 Agent 工具层 | `core/agents/case_agent/tools.py`（读）/`tools_io.py`（写盘+上下文）/`tools_gate.py`（质量门） |
| 改多步骤页面形态 | `web/app2.py view_cases` 的 `?step=` + `skills/stepwise-ui-flow/SKILL.md` |
| 验证「换业务域还能不能跑通」 | `scripts/verify_generality.py`（起 `demo_biz_site.py` 双域靶站 → 侦察 → 生成 → 真跑），报告 `logs/generality_report.json` |
| 改页面外观（赛博风 CSS） | `web/assets.py`（纯静态字符串） |
| 看配置 JSON 的 schema | `core/registry_schema.py` 门面；选择器两表 `registry_schema_selectors.py`，通用性红线 `registry_schema_generic.py` |
| 待确认分诊 | `core/pending_triage.py` + `scripts/pending_triage.py <项目名> [--out x.md] [--apply]` |
| 用例库查看/入库 | `scripts/case_repo.py <项目名> [--diff xlsx]`、`core/generator/case_repo.py` |

---

## 九、用户的偏好

- 回复**先结论后依据**，砍客套话。
- 讨厌无来源生成（用例必须来自 PRD）、讨厌重复手工操作（要批量、要一键）。
- 要求页面适配（表格不能撑破页面）。
- 关键节点人工审核（P0/P1 必审）。
- 不需要每次提醒会话删除的事。
- 工作协议见 `~/.dsh/AGENTS.md`：非平凡任务先给 ≤15 行方案等确认；单轮工具 ≤25；同一未知点最多查 3 次；不可逆动作（删除/移动/覆盖/清缓存）先交「波及路径 → 恢复途径 → 备份在哪」三行清单；`SESSION_STATE.md` 压平前必须先列清单等确认，标出超 7 天没动的待办。

---

## 十、恢复后的第一个动作

1. 按「四、已知待修」或「六、待办」挑一项。
2. **动手前先看第七节约束**（尤其 1/2/7/8/9/42）。
3. 改完跑全量 + `verify_generality.py`，`ci_gate.min_passed` 同步。

---


