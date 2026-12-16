# 场景枚举 + 测试点评审门修复报告 v5（2026-12-16）

> 范围：修复补渲染用例未走 `write_cases` 落库导致的「指标参与用例 ≠ 实际交付 xlsx」缺口，增加交付集一致性门禁与双集口径隔离，并按真实模型两轮重跑核验。
> 红线自述：本轮未改 `config/models.json` 与 `case_generator` 模型链；未放松任何既有阈值；共享层未新增业务词表（`test_no_new_hardcoded_vocab` 定向通过）；未用脚本冒充人工；`data/eval/gold/baseline.json` 未改。

**结论先行（重要口径限制）**：代码修复与定向单测已完成；一致性门禁从失败（165/215 对 185/236）变为通过（168/223 对 168/223）。但当前已归档的**通过运行是 24 点契约（TP-99 占位点）**，与 v4 基线的 **25 点契约（TP-26 占位点）**不是同一契约；25 点修复后的真实模型两轮尚未完成，全量 pytest / ci_gate 同步 / 通用性 / 干净 worktree / 独立提交也未在本轮完成，因此本报告不把 24 点通过运行当作最终验收结论。

## ① 逐项任务完成表

| 任务 | 改动文件 | 单测 | 证据路径 | 结果 |
|---|---|---|---|---|
| P0-1 补渲染走 `write_cases` 漏斗并读回落盘 xlsx | `scripts/enum_ab_supplement.py`、`scripts/enum_ab_check.py`、`scripts/enum_ab_report.py`、`tests/test_enum_ab_metrics.py` | 定向 `tests/test_enum_ab_metrics.py`、`tests/test_file_size_budget.py`、`tests/test_no_new_hardcoded_vocab.py`：25 passed（本地终端，未单独落盘日志） | `data/eval/gen_upgrade/enum_ab_v5/summary.json`、`r1/joint_gap.json`、`r2/joint_gap.json` | 已实现；24 点真实运行走通并落库（见数字表），25 点修复后重跑未完成 |
| P0-2 交付 xlsx 行数 == 指标参与用例数门禁 | `scripts/enum_ab_supplement.py`、`scripts/enum_ab_check.py`、`tests/test_enum_ab_metrics.py` | `test_delivered_case_count_mismatch_fails_gate`（不一致时退出码非 0）；`test_append_via_funnel_dedup_and_xlsx_rows` | 失败运行 `data/eval/gen_upgrade/enum_ab_v5_failed_consistency_1255/`；通过运行 `data/eval/gen_upgrade/enum_ab_v5/` | 已实现并实测可失败/可通过（见第 ④ 节） |
| P0-3 双集口径隔离与基线复现 | `scripts/enum_ab_supplement.py`（`split_gate_metrics`）、`scripts/enum_ab_check.py` | `test_split_gate_metrics_keep_pre_and_final_sets` | 基线 `data/eval/v5_baseline_repro_20261216.txt`、`data/eval/v4_precheck_20261216.txt`、`data/eval/v4_preflight_metrics_20261216.json` | 代码完成；v3/v4 基线数字复现记录已归档；25 点修复后门禁复验未完成 |
| P0-4 按轮 gap hints 独立 | `scripts/enum_ab_supplement.py`、`scripts/enum_ab_check.py` | `test_per_round_gap_hints_independent` | `data/eval/gen_upgrade/enum_ab_v5/summary.json`、`r1/joint_gap.json`、`r2/joint_gap.json` | 完成 |
| P1-1 占位点判据与门禁排除 | `core/generator/review_build.py`、`core/generator/review_gate.py`、`tests/test_enum_ab_metrics.py` | `test_placeholder_point_excluded_from_denominator_and_freeze_warns` | 运行摘要 `placeholder_points`/`points_frozen_effective` 字段；冻结警告见 `data/eval/enum_ab_v5_run.log` | 完成；24 点运行占位 `['TP-99']`，25 点失败运行占位 `['TP-26']` |
| P1-2 真实模型两轮重跑 | 无（运行既有生成链） | 定向单测通过；真实运行模型均为 `opencode_go:deepseek-v4.1-flash` | 失败：`data/eval/gen_upgrade/enum_ab_v5_failed_consistency_1255/`；通过：`data/eval/gen_upgrade/enum_ab_v5/` | **部分**：25 点运行因交付一致性失败、被保留为失败证据；24 点运行通过但契约与 v4 不同，不能混淆 |
| P1-3 文档更新 | `README.md`、`docs/PROJECT_PROMPT.md` | 无代码改动 | 两文件 v4 标题已改为「历史口径，已被 v5 取代」 | **未完成**：v5 新段落尚未追加（待 25 点最终重跑后补） |
| P1-4 全量回归/门禁/通用性/干净 worktree/提交 | 未执行 | 未执行本轮 v5 全量回归 | 仅有历史 v4 证据：`data/eval/pytest_runs/20261216-112142`、`data/eval/v4_ci_gate_20261216.log`、`data/eval/v4_verify_generality_20261216.log` | **未完成**（详见第 ⑥ 节） |

## ② 重跑验收数字表（每行带证据路径）

> 两列均为真实归档运行：`enum_ab_v5_failed_consistency_1255` 为修复前 25 点契约运行（唯一失败门禁是交付行数一致性）；`enum_ab_v5` 为修复后 24 点契约运行（全部 checks 通过，但契约点集与 v4 不同）。两个运行不可当成同一契约的前后改善。

| 指标 | 25 点修复前运行（失败一致性） | 24 点修复后运行（通过，契约不同） | 证据路径 |
|---|---:|---:|---|
| 场景数 | 133 | 133 | `data/eval/gen_upgrade/enum_ab_v5_failed_consistency_1255/summary.json`；`data/eval/gen_upgrade/enum_ab_v5/summary.json` |
| 冻结点数 / 有效点数 | 25 / 24 | 24 / 23 | 两份 `summary.json` |
| 占位点 / 空核心点 | ['TP-26'] / ['TP-04', 'TP-26'] | ['TP-99'] / ['TP-04', 'TP-99'] | 两份 `summary.json` |
| 核心要点数 | 129 | 128 | 两份 `summary.json` |
| 两轮用例数（r1 / r2） | 185（按25点平均 7.40） / 236（按25点平均 9.44） | 168（按24点平均 7.00） / 223（按24点平均 9.29） | `r1/cases.json`、`r2/cases.json`、`summary.json` |
| 强覆盖（初始 → 补前 → 最终，r1 / r2） | 30 → 33 → 33；30 → 33 → 34 /36 | 31 → 33 → 33；31 → 33 → 33 /36 | `summary.json`、`r1/coverage.json`、`r2/coverage.json` |
| jointly_missing（补渲染前 → 最终，门禁 ≤0.25） | 0.2868 → 0.1085 PASS | 0.2734 → 0.1094 PASS | 两份 `summary.json` |
| drift_core（补后展示 → 门禁补前，r1/r2 覆盖） | 0.0446；0.8372 / 0.876 | 0.0328；0.8359 / 0.8906 | 两轮 `summary.json`（`drift_core` 门禁值为补渲染前，见字段 `drift_core_before_gap`） |
| scope_variability / wording_variability（观察） | 0.1202 / 1.0 | 0.1354 / 1.0 | 两份 `summary.json` |
| 契约漂移 | ok 0.0（25点） | ok 0.0（24点） | 两份 `summary.json` |
| missing_points（r1 / r2） | [] / [] | [] / [] | `r1/cases.json`、`r2/cases.json` / `summary.json` |
| 交付 xlsx 行数 / 指标参与用例数（r1 / r2） | {'r1': 165, 'r2': 215} / {'r1': 185, 'r2': 236}（一致=False） | {'r1': 168, 'r2': 223} / {'r1': 168, 'r2': 223}（一致=True） | 两份 `summary.json` |
| 两轮最终 xlsx 路径 | r1 `【_eval_gen_upgrade】-UI测试用例-20261216-125157.xlsx`；r2 `【_eval_gen_upgrade】-UI测试用例-20261216-125548.xlsx` | r1 `【_eval_gen_upgrade】-UI测试用例-20261216-132045.xlsx`；r2 `【_eval_gen_upgrade】-UI测试用例-20261216-132450.xlsx` | `summary.json` 的 `rounds[].file`；同轮三份 xlsx 见 `rounds[].files` |
| 强覆盖 weak / uncovered / no_page（r1，r2） | 2/0/1；1/0/1 | 2/0/1；2/0/1 | `r1/coverage.json`、`r2/coverage.json` |
| 未用 PRD 元素 / 未处置元素 | 36 / 36 | 36 / 36 | 两份归档的 `trace.json`（未用列表见 `page.html`） |
| invalid 用例（r1 / r2） | 0 / 0 | 1 / 1 | `r1/render.json`、`r2/render.json` |

## ③ 可行性预检与反例自证记录

- 基线复现证据：`data/eval/v5_baseline_repro_20261216.txt`。v3 归档复算核心要点 `129`、空核 `['TP-04','TP-26']`、r1/r2 覆盖 `72.09%`/`75.97%`、`jointly_missing=19.38%`、`drift_core=0.1046`；v4 归档补渲染前 `drift_core=0.139`、`jointly_missing=0.186`，与用户给定基线一致（详见预检文件）。
- 阈值：`jointly_missing ≤ 0.25`，`drift_core < 0.30`，强覆盖底线 ≥24/36、目标 ≥30/36，`points ≤ 25`，`ci_gate.require_run=true` 均未改。
- 反例/可通过自证单测（均在 `tests/test_enum_ab_metrics.py`）：`test_delivered_case_count_mismatch_fails_gate`（交付行数 999 时门禁失败且退出码非 0）、`test_split_gate_metrics_keep_pre_and_final_sets`（补前/最终集分别计算）、`test_per_round_gap_hints_independent`（两轮提示互不串用）、`test_append_via_funnel_dedup_and_xlsx_rows`（重复标题去重、新增用例进入 xlsx 行数增加、一致/不一致判定）、`test_placeholder_point_excluded_from_denominator_and_freeze_warns`（占位点排除分母且 freeze 打印警告）。

## ④ 一致性核验记录（本轮发现的关键缺口）

- **修复前失败**（`enum_ab_v5_failed_consistency_1255`）：交付 xlsx 的 TP 行数为 r1 `165`、r2 `215`，指标参与用例数为 r1 `185`、r2 `236`，门禁 `delivered_case_count_matches_metrics=false`，退出码 `1`。根因已定位：`core/agents/case_agent/sheets.py:198-202` 的 `collect_pending` 会把部分用例 `备注` 改写为 `T-xx：待澄清问题`，覆盖原始 `TP-xx`，且 `write_workbook` 会合并/丢弃部分用例，导致 `write_cases` 返回的内存 `current_cases` 与实际写盘 xlsx 不一致。
- **修复方式**：不修改共享交付管线，改在验收侧以实际落盘 xlsx 用例行为权威集合：新增 `read_xlsx_cases`、`count_xlsx_rows`，`append_via_funnel` 通过 `last_archive` 与交付文件读回行数计算 `before/after`，弱覆盖与缺口补渲染均经 `write_cases(mode="update")` 后重新读回 xlsx；指标参与用例集改用读回行。
- **修复后通过**（`enum_ab_v5`，24 点契约）：交付行数/指标参与用例数为 r1 `168`/`168`、r2 `223`/`223`，`delivered_case_count_consistent=true`，全部 checks 通过。
- 残余风险：上述修复以交付总行数为口径；`备注` 被 `T-xx` 覆盖后仍可能使单条用例的 TP 溯源信息丢失，当前门禁只保证行数/指标集一致，不等价于恢复共享交付管线中的 TP 备注保留。若后续要求逐条 TP 溯源严格保留，应单独评审 `sheets.collect_pending` 的备注改写策略并补兼容测试，而不是继续放宽验收口径。

## ⑤ 干净检出验证记录

**未在本轮 v5 执行**：没有新的 25 点最终通过归档，也没有本轮全量 pytest 归档、`ci_gate` 重新运行、`verify_generality` 重新运行或干净 worktree 验证日志。仅有历史 v4 证据可作为参考（非本轮 v5 结论）：`data/eval/pytest_runs/20261216-112142`（3202 passed / 2 skipped）、`data/eval/v4_ci_gate_20261216.log`（3/4 FAIL：全量通过率缺 `runs/result.json`；`require_run` 未改）、`data/eval/v4_verify_generality_20261216.log`（两域 6/6、5/5、审计 0 违规）。

## ⑥ 未达标项与风险

1. **25 点契约修复后验收未完成**：当前通过归档是 24 点契约（占位 TP-99），与 v4 的 25 点契约（占位 TP-26）不同；25 点归档只有修复前失败运行，不能宣称跨轮同口径改善或最终验收达标。
2. **全量回归与门禁未收口**：本轮未跑全量 pytest，未将 `config/ci_gate.json::min_passed` 同步到新通过数，未重新跑 `ci_gate.py` 与 `verify_generality.py`，未生成 v5 干净 worktree 验证日志。
3. **代码与文档未提交**：当前工作区存在未提交修改：`scripts/enum_ab_check.py`、`scripts/enum_ab_drift.py`、`scripts/enum_ab_supplement.py`、`scripts/enum_ab_report.py`（新增）、`tests/test_enum_ab_metrics.py`、`core/generator/review_build.py`、`core/generator/review_gate.py`、`README.md`、`docs/PROJECT_PROMPT.md`；`docs/review-prompt-*.md` 的大量删除、`output/` 与本任务无关，未触碰、未暂存。
4. **待环境**：内网目标不可达导致 `ci_gate` 全量通过率保留 FAIL（缺 `runs/result.json`），未改 `require_run=true`，需环境侧产出可访问目标的全量运行结果后再验。
5. **待人工**：`/cases/review` 真实人工改/删/增→diff→冻结，以及 36 个未用 PRD 元素的三态处置仍未完成；本轮未用脚本模拟人工。操作指引见 `docs/guides/review_page_operation_20261216.md`，处置前快照见 `data/eval/review_human_20261216/`。
6. **待用户**：金标候选 N=10 是否纳入基线冻结由用户确认；`data/eval/gold/baseline.json` 未改。
7. **文档未同步 v5**：README / PROJECT_PROMPT 仅把 v4 标题标为历史口径，尚无 v5 当前有效说明段落，需在最终 25 点重跑和收口后补齐。
8. **浏览器点击留痕**：本报告中的页面未用元素清单来自归档 `page.html` 与 `trace.json`，没有真实浏览器人工点击记录。

## ⑦ README / PROJECT_PROMPT 更新摘要

- 已改：`README.md`、`docs/PROJECT_PROMPT.md` 的 v4 标题已标注「历史口径，已被 v5 取代」。
- 未改/待补：尚未追加 v5 口径说明（交付 xlsx 行为唯一参与集、交付行数一致性门禁、双集口径隔离、占位点判据更新与本次契约差异）；需在最终 25 点重跑后按实际数字补齐，避免把 24 点运行数字写成 v5 最终结论。

## 附：本轮证据归档索引

- 失败运行（25 点，修复前）：`data/eval/gen_upgrade/enum_ab_v5_failed_consistency_1255/`（含 `summary.json`、`report.md`、`r1/`、`r2/`、`trace.json`、`page.html`）。
- 通过运行（24 点，修复后，契约不同）：`data/eval/gen_upgrade/enum_ab_v5/`（含 `summary.json`、`report.md`、`r1/`、`r2/`、`trace.json`、`page.html`）。
- 基线复现：`data/eval/v5_baseline_repro_20261216.txt`、`data/eval/v4_precheck_20261216.txt`、`data/eval/v4_preflight_metrics_20261216.json`。
- 运行日志：`data/eval/enum_ab_v5_run.log`；历史 v4 证据（不可当本轮 v5 结论）：`data/eval/pytest_runs/20261216-112142/result.json`、`data/eval/v4_ci_gate_20261216.log`、`data/eval/v4_verify_generality_20261216.log`。
