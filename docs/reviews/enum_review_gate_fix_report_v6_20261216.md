# 场景枚举 + 测试点评审门修复报告 v6（2026-12-16）

> 范围：v5 收尾补全 + 两个平台级缺陷修复（项目根单源/指纹、交付 xlsx 逐条溯源门禁、追加漏斗跨轮隔离、根因更正）。
> 红线：未改 `config/models.json` 与 `case_generator` 模型链；未放松任何阈值（`drift_core<0.30`、`jointly_missing≤0.25`、强覆盖≥24/36 且目标≥30/36、points≤25、`ci_gate.require_run=true`、`min_passed` 仅从 3197 升到 3210）；共享层未新增业务词表；未动 `gold baseline.json`；工作区无关删除/未跟踪文件未暂存；未用脚本冒充人工。

## ① 逐项任务完成表

| 任务 | 改动文件 | 单测 | 证据路径 | 结果 |
|---|---|---|---|---|
| P0-1 项目根单源 + 契约指纹 | `scripts/enum_ab_check.py`、`scripts/enum_ab_supplement.py`（`project_roots`/`contract_fingerprint`）；默认项目根均为 `data/projects/_eval_gen_upgrade`，输出指纹 | 定向 28 passed（含 file_size_budget/no_new_hardcoded_vocab）；全量 3210 passed/2 skipped | `data/eval/gen_upgrade/enum_ab_v6/summary.json`（`project_roots_consistent=true`、`contract_fingerprint=0b0abb9c...b2651e5`、`project_state_root/project_archive_root`） | 通过：本次默认根一致、指纹可复现；若不一致会失败退出 |
| P0-2 交付 xlsx 逐条溯源门禁 | `scripts/enum_ab_supplement.py`（`classify_notes`/`traceability_by_round`）、`scripts/enum_ab_check.py`（`traceability_untraceable_zero` 不可豁免门禁）、`scripts/enum_ab_report.py` | `tests/test_enum_ab_metrics.py` 溯源分类/门禁通过失败用例；定向通过 | `data/eval/gen_upgrade/enum_ab_v6/summary.json`（`traceability`、`checks.traceability_untraceable_zero=false`）；`report.md`；`case_metrics_detail.json` | **门禁真实触发失败**：r1 161/175 可溯源、14 条不可溯源；r2 136/149 可溯源、13 条不可溯源（详见⑤） |
| P0-3 根因更正 + 追加漏斗跨轮修复 | `scripts/enum_ab_supplement.py`：`append_via_funnel(..., base_cases=...)` 显式传入本轮基线并在 `write_cases` 前 `reset_pending()`；`scripts/enum_ab_check.py` r1/r2 分别传 `base_cases`，不再依赖进程全局 `_pending` 盒 | 新增跨轮隔离单测：另一轮盒内容不串入本轮；定向 28 passed；全量 3210 passed | `data/eval/gen_upgrade/enum_ab_v6_cross_round_contaminated_20261216/`（修复前污染归档）；`data/eval/gen_upgrade/enum_ab_v6/`（修复后 `summary.json` delivered=metrics=175/149） | 已修复：v5 失败 165/215 vs 185/236 的统计差异不再是不可解释；失败支路归档已保留 |
| P1-1 默认 25 点真实两轮重跑 | 运行 `scripts/enum_ab_check.py --project _eval_gen_upgrade --scope 4.2 --out data/eval/gen_upgrade/enum_ab_v6`（不加 `--simulate-review`，默认项目根；25 点=24 有效+占位 TP-26） | 真实模型两轮，无自动评审夹具 | `data/eval/gen_upgrade/enum_ab_v6/`（`summary.json`、`report.md`、`r1/`、`r2/`、`trace.json`、`page.html`）；`data/eval/enum_ab_v6_run.log`（`EXIT:1`） | 已执行；除逐条溯源门外全部门禁通过（见②），整体 `passed=false` |
| P1-2 全量 pytest / 通用性 / ci_gate / 干净 worktree | `config/ci_gate.json`（`min_passed` 3197→3210）；新增/更新 `tests/test_enum_ab_metrics.py`；修复 3 个文件已提交 `dfc736e` 与 `0d82b3d` | 全量 `3210 passed, 2 skipped, 0 failed`；干净 worktree 同样 3210 passed/2 skipped；`ci_gate` 单测维 PASS；通用性两域 6/6、5/5、审计 0 违规 | `data/eval/pytest_runs/20261216-135518/result.json`、`data/eval/pytest_runs/20261216-141826/result.json`；`data/eval/v6_ci_gate_20261216.log`；`data/eval/v6_verify_generality_20261216.log`；`data/eval/v6_worktree_verify_20261216.log`；`data/eval/v6_worktree_ci_gate.json` | 全部执行完毕；`ci_gate` 仍 3/4（全量通过率因无 `runs/result.json` FAIL，属待环境项） |
| P1-3 文档与拆分提交 | `README.md`、`docs/PROJECT_PROMPT.md`（新增 v5/v6 当前口径段并标 v4 历史）；代码提交 `dfc736e`（v5 交付口径、溯源门禁、项目根单源、测试）、`0d82b3d`（跨轮隔离修复+测试）；本报告与文档另行提交 | 文档数字与归档逐项核对 | 提交 `dfc736e`、`0d82b3d`；本报告；两份文档 v5/v6 段 | 完成 |

## ② 重跑数字表（每行带证据路径）

| 指标 | 本次实测（默认 25 点契约） | v5 参考对照 | 证据路径 |
|---|---:|---:|---|
| 场景数 | 133（boundary32/decision_table10/journey14/multi_select3/permanent7/permission18/rule36/state13） | 133 | `data/eval/gen_upgrade/enum_ab_v6/summary.json` |
| 权限场景 | 18（正向8/负向10） | 18 | 同上 |
| 旅程主路径/分支 | 11 / 13 | 11 / 13 | 同上 |
| 冻结测试点/有效点 | 25 / 24；占位 `TP-26`；空核 `TP-04、TP-26` | 25（v5 修复前失败运行）/ 24 | 同上；`points_frozen.json` |
| 评审 diff | added 0 / removed 0 / changed 0 / unchanged 25 | 0/0/0/25 | 同上 |
| 契约来源分类 | 需求枚举 24、人工评审 0、脚本验收占位 1（TP-26） | 24/0/1 | `data/eval/gen_upgrade/enum_ab_v6/contract_sources.json` |
| 核心要点总数 | 129（分布在 23 个非空非占位 TP） | 129 | `data/eval/gen_upgrade/enum_ab_v6/summary.json` |
| r1 用例数（最终交付 xlsx） | **175**；每点平均（/25）=7.00，按 24 有效点=7.29；逐点 min/max=1/20 | 首轮 v5 运行指标 185、交付 165；v5 修复后通过运行 168（24 点契约） | `data/eval/gen_upgrade/enum_ab_v6/summary.json`、`case_metrics_detail.json`、`r1/cases.json` |
| r2 用例数（最终交付 xlsx） | **149**；每点平均（/25）=5.96，按 24 有效点=6.21；逐点 min/max=1/22；缺 TP-25 | v5 首轮指标 236、交付 215；v5 通过运行 223（24 点契约） | 同上 |
| 交付行数 vs 指标集一致性 | r1 175=175，r2 149=149（PASS） | v5 失败运行 165 vs 185、215 vs 236（FAIL，已修） | `summary.json`（`delivered_case_count`、`metrics_case_count`、`delivered_case_count_consistent=true`） |
| 强覆盖（r1/r2） | **32/36、33/36**；补渲染前 30/36、28/36；补渲染+缺口后最终 32、33（目标≥30、底线≥24未动） | v5 首轮 33/34；v5 通过 33/33 | `summary.json`、`r1/coverage.json`、`r2/coverage.json` |
| 核心覆盖补前→补后 | r1 0.7442→**0.8760**；r2 0.7597→**0.8837** | v5 通过 0.8359/0.8906（24 点契约） | `summary.json` |
| jointly_missing（门禁≤0.25） | 补渲染前 0.1705 → 最终 **0.0775（PASS）** | v5 通过 0.1094 | `summary.json` |
| drift_core（门禁<0.30） | **0.1383（PASS）**；补渲染后观察值 0.0931 | v5 通过 0.0901/after 0.0328 | `summary.json` |
| scope_variability（观察） | 0.3057 | v5 通过 0.3273 | `summary.json` |
| wording_variability（观察） | 1.0 | 1.0 | `summary.json` |
| 契约漂移（冻结点 vs 落库 TP 集） | **0.04（ok）**：r1 0.0（25/25），r2 0.04（24/25，缺 `TP-25`） | v5 通过 0.0（24/24） | `summary.json` |
| missing_points | `[]`（r1/r2） | `[]` | `summary.json` |
| **逐条溯源门禁** | r1 `tp_traceable=161 / t_only=0 / untraceable=14 / total=175`；r2 `136 / 0 / 13 / 149`；**门禁 FAIL** | 未设此门禁 | `summary.json`（`traceability`）；`case_metrics_detail.json` |
| 两轮 xlsx 唯一并存 | r1 `【_eval_gen_upgrade】-UI测试用例-20261216-143308.xlsx`；r2 `...-20261216-143547.xlsx`，均存在且路径不同 | v5 通过运行 xlsx 并存 | `summary.json`（`rounds[].file/files`） |
| 项目根/指纹 | state=archive=`.../test-platform/data/projects/_eval_gen_upgrade`；PASS；指纹 `0b0abb9c274b5a33bb4a1aa1d7acf203a9bfef2c2dafb13c31cba1d85b2651e5` | — | `summary.json` |
| 未用/未处置 PRD 元素 | 107 元素，71 已用，36 未用；未处置 36（补点0/不适用0/待确认0） | 同 36/36 | `trace.json`、`trace` 字段 |
| 全量 pytest | **3210 passed, 2 skipped, 0 failed，exit 0**（修复后归档；修复前同数） | 3210 | `data/eval/pytest_runs/20261216-141826/result.json` |
| 通用性 | 电商订单 6/6，支付交易 5/5，生成审计 0 违规 | 同 | `data/eval/v6_verify_generality_20261216.log` |
| ci_gate | 3/4：单测 PASS 3210/3210、生成审计 PASS 7105行/0违规、可判定率 PASS 79.8%；全量通过率 FAIL（无 `runs/result.json`，require_run 未改）；契约漂移 SKIP；exit 1 | 同 | `data/eval/v6_ci_gate_20261216.log`；`data/eval/v6_worktree_ci_gate.json` |
| 验收脚本整体 | **passed=false，EXIT:1**（唯一失败门禁 `traceability_untraceable_zero`；其余 21 项 checks 全 true） | v5 修复前 FAIL，v5 通过运行均 true | `summary.json`（`checks`、`passed`）；`data/eval/enum_ab_v6_run.log` |

## ③ 可行性预检与反例自证记录

- **基线复现（本次先于实现，落盘 `data/eval/v5_baseline_repro_20261216.txt`）**：v3 归档回放 129 核心/空核 TP-04、TP-26/r1 93/129=72.1%、r2 98/129=76.0%、共同漏 25/129=19.4%、v3 drift_core 0.1046 均与任务给定基线一致；说明 v5 可区分「v3 原始集」与「v4/v5 补渲染落库集」两套口径。
- **阈值可行性**：`drift_core<0.30` 与 `jointly_missing≤0.25` 在本次真实两轮分别得 0.1383、0.0775（均通过）；跨轮污染修复前归档有不可信数值，已隔离不参与本次判定。
- **反例自证（单测）**：`tests/test_enum_ab_metrics.py` 中 `test_classify_notes_four_classes` 验证 TP 可溯源/T-xx 仅待澄清/无来源行/占位 TP 分类；`test_jointly_missing_uses_final_delivered_set_only` 验证指标取最终落库集而非补渲染前集；`test_delivered_case_count_mismatch_fails_gate` 验证实际 xlsx 行数与指标集不一致时门禁失败；`test_jointly_missing_fails_gate_and_consistent_passes` 验证 `>0.25` 失败、合规通过；`test_append_via_funnel_dedup_and_xlsx_rows` + 跨轮隔离断言验证重复用例经漏斗去重且另一轮盒内容不串入；`test_placeholder_requires_custom_and_empty_refs` 验证 TP-26 占位判据（dim=custom 且无引用 IDs）且不计入分母。定向 `pytest tests/test_enum_ab_metrics.py tests/test_file_size_budget.py tests/test_no_new_hardcoded_vocab.py -q` 为 28 passed；全量 3210 passed/2 skipped。
- **本次真实反例**：交付 xlsx 中出现 12 条无 TP 的 `special_matrix` 补充行（每轮各 12 条，备注为「防重机制…」「空态提示…」等平台确定性补充文本，来自 `core/agents/case_agent/write_meta.py:121` `special_matrix.supplement`），以及 r1 2 条 / r2 1 条占位点 TP-26 行；按“有效溯源=非占位有效 TP 编号”口径分别计入 untraceable 14/13，门禁真实 FAIL、脚本退出码 1。未通过放宽分类或忽略无 TP 行来变绿。

## ④ 干净检出验证记录

- worktree 路径：`/tmp/enum_v6_wt.WfYDJq/test-platform`（`git worktree add --detach HEAD`，HEAD 为 `0d82b3d`），复制主仓 `data/` 同步 `.env`，`PYTEST_PY` 指向主仓 `.venv/bin/python`；验证后已 `git worktree remove --force`，父目录已清理。
- 全量 pytest：`3210 passed, 2 skipped, 11 warnings in 36.41s`，`pytest_exit=0`。
- `ci_gate`：单测维度 PASS（3210 passed / 0 failed，阈值 ≥3210）；生成审计 PASS（7105 行 / 违规 0）；可判定率 PASS 79.8%（total 396 / todo 80；含 TODO 86/118）；全量通过率 FAIL（无 `runs/result.json`，require_run 未改）；契约漂移 SKIP；`RESULT: FAIL (3/4)`，结果归档 `data/eval/v6_worktree_ci_gate.json`。
- trace 字段核验：`trace_keys` 含 `dispositions`、`undisposed_elements`；`counts={'elements':107,'used_elements':71,'unused_elements':36,'undisposed_elements':36,'disposed_elements':0,'disposition_add_point':0,'disposition_not_applicable':0,'disposition_pending':0}`；退出 0。
- 日志：`data/eval/v6_worktree_verify_20261216.log`。

## ⑤ 未达标项与风险

1. **逐条溯源门禁 FAIL（未达标，如实保留）**：r1 14 条、r2 13 条不可溯源（合计 27/324 行）。拆分为每轮 12 条无 TP 的 `special_matrix` 确定性补充用例（`write_meta.py:121` 注入）＋ r1 2 条 / r2 1 条占位点 TP-26 用例。根因在交付流水线的确定性补充与占位点渲染，不在断言/覆盖；本轮未改共享交付管线来给补充行伪造 TP，也未改门禁口径；需后续决定是否让 `special_matrix` 携带自身维度标识/纳入溯源白名单（属产品口径变更，待确认）。
2. **v5 报告根因表述更正**：v5 报告把 165/215 vs 185/236 主要归因于交付管线合并/改写备注；v6 复核实为三层原因叠加——①我们的补渲染追加助手未传本轮基线，导致 `_pending` 盒跨轮串用（已修并重跑，见 `enum_ab_v6_cross_round_contaminated_20261216/` 归档）；②`write_meta.py:121` 追加无 TP 的 `special_matrix` 行；③交付备注中 `collect_pending` 的 T-xx 待澄清改写（仅 2 条/轮，不是主因）。本轮已用交付行=指标行 175/175、149/149 验证修复。
3. **v5 通过运行不可作为本轮同口径成绩**：`data/eval/gen_upgrade/enum_ab_v5/` 使用 `TEST_PLATFORM_PROJECTS_DIR=data/eval/gen_upgrade/projects` 的 24 点契约，本次使用默认 `data/projects` 的 25 点契约（含占位 TP-26）；契约来源与点数不同，不能混比（v5 报告已说明适配问题）。
4. **r2 缺 TP-25**：r2 最终交付仅 24 个 TP 可溯源，导致契约漂移 0.04（r2 missing `TP-25`）；TP-25 是权限矩阵需求点非法定占位，但本轮 r2 交付未保留；`missing_points=[]` 为重渲染口径，不能掩盖最终交付契约漂移，已如实列在②。
5. **ci_gate 全量通过率 FAIL（待环境）**：`require_run=true` 未改；缺 `data/projects/商用大数据/runs/result.json`，内网 `http://172.16.41.212:8086/` 不可达；需要环境可用后跑全量样本并落 result.json，本次未伪造/跳过。
6. **待人工**：`/cases/review` 真实人工改/删/增→diff→冻结+36 个未用 PRD 元素三态处置仍待人工（指引 `docs/guides/review_page_operation_20261216.md`；快照 `data/eval/review_human_20261216/`）；未模拟人工。
7. **待用户**：gold 基线是否将候选 N=10 冻结（`data/eval/gold/STATUS.md`；`baseline.json` 未改）；页面点击流 trace（真实人工操作）待补。
8. **未在干净 worktree 内重跑本轮真实模型两轮**（仅 pytest/ci_gate/trace 字段）；真实两轮在默认工作区 `data/projects` 上完成，归档在 `data/eval/gen_upgrade/enum_ab_v6/`，建议交付前由环境补一次同 commit 的干净复跑。

## ⑥ README / PROJECT_PROMPT 更新摘要

- `README.md` 与 `docs/PROJECT_PROMPT.md` 的 v5/v6 段新增当前有效口径：补渲染用例必须经 `write_cases` 漏斗并按最终返回/读回交付 xlsx 行计指标；`delivered_case_count_matches_metrics` 门禁（指标数须等实际 xlsx 行数）；逐条溯源门禁（每行备注须含非占位有效 TP，无来源/仅占位/仅 T-xx 计不可溯源，任一轮 >0 则失败退出）；项目根单源与契约指纹校验；按轮独立缺口提示；占位点严格判据（`dim=custom` 且 `element_ids`/`rule_ids`/`scenario_ids` 全空）且不计 `points≤25` 与门禁分母、冻结时警告。
- 两份文档已写本次 v6 实测数字与证据路径、v2/v3/v4 历史口径不具可比性、未达标项（溯源门禁 FAIL、r2 TP-25 缺失、ci_gate 待环境、人工评审待办）及 v5 报告根因更正；v4 标题已标注历史口径。

## 附：逐测试点契约来源表（冻结 25 点；来源判定见 `contract_sources.json`）

| ID | 维度 | 冻结 source | 来源类型 | 占位点 |
|---|---|---|---|---|
| TP-01 | rule | 4.2.10-1/4.2.10-2/4.2.10-2 | 需求枚举 | 否 |
| TP-02 | rule | 4.2.10-3/4.2.10-3/4.2.10-3 | 需求枚举 | 否 |
| TP-03 | rule | 4.2.10-4/4.2.10-4/4.2.10-4 | 需求枚举 | 否 |
| TP-04 | rule | 4.2.10-5/4.2.10-5/4.2.10-6 | 需求枚举 | 否 |
| TP-05 | rule | 4.2.10-6/4.2.10-7/4.2.10-8 | 需求枚举 | 否 |
| TP-06 | rule | 4.2.10-8/4.2.10-8/4.2.10-9 | 需求枚举 | 否 |
| TP-07 | rule | 4.2.10-9/4.2.10-10/4.2.10-11 | 需求枚举 | 否 |
| TP-08 | rule | 4.2.10-11/BR-1/BR-2 | 需求枚举 | 否 |
| TP-09 | rule | BR-3/BR-4/BR-5 | 需求枚举 | 否 |
| TP-10 | rule | BR-6/BR-7/BR-8 | 需求枚举 | 否 |
| TP-11 | rule | BR-9/BR-10/异常-3 | 需求枚举 | 否 |
| TP-12 | rule | 异常-14/4.2.5/4.2.5 | 需求枚举 | 否 |
| TP-13 | permission | 权限矩阵：平台管理者 | 需求枚举 | 否 |
| TP-14 | permission | 权限矩阵：平台运营人员 | 需求枚举 | 否 |
| TP-15 | permission | 权限矩阵：冷链企业用户 | 需求枚举 | 否 |
| TP-16 | boundary | 4.2.10#L2/4.2.3#L10/4.2.4#L6/4.2.6#L11/4.2.6#L18/4.2.6#L29/4.2.6#L4 | 需求枚举 | 否 |
| TP-17 | boundary | 4.2.10#L2/4.2.3#L10/4.2.4#L6/4.2.6#L11/4.2.6#L18/4.2.6#L29/4.2.6#L4 | 需求枚举 | 否 |
| TP-18 | state | 4.2.7#L1 | 需求枚举 | 否 |
| TP-19 | state | 4.2.7#L1 | 需求枚举 | 否 |
| TP-20 | journey | 4.2.3 | 需求枚举 | 否 |
| TP-21 | journey | 4.2.4#L10/4.2.4#L11/4.2.4#L12/4.2.4#L13/4.2.4#L14/4.2.4#L15/4.2.4#L16/4.2.4#L4/4.2.4#L5/4.2.4#L6/4.2.4#L7/4.2.4#L8/4.2.4#L9 | 需求枚举 | 否 |
| TP-22 | multi_select | 4.2.3#L8/4.2.6#L17/4.2.6#L23 | 需求枚举 | 否 |
| TP-23 | permanent | 4.2.10#L4/4.2.3#L13/4.2.3#L9/4.2.4#L8/4.2.5#L8/4.2.6#L25/4.2.9#L10 | 需求枚举 | 否 |
| TP-25 | permission | 4.2.8 权限矩阵 | 需求枚举 | 否 |
| TP-26 | custom | 评审验收 | 脚本验收占位 | 是 |
