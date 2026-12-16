# 场景枚举与测试点评审门禁修复报告 v7（2026-12-16）

## ① 逐项任务完成表

| 任务 | 改动文件 | 单测 | 证据路径 | 结果 |
|---|---|---|---|---|
| P0-1 专项补行可归因 | `core/generator/special_source.py`、`core/generator/special_matrix.py`、`core/agents/case_agent/write_meta.py`、`scripts/enum_ab_supplement.py` | `tests/test_special_matrix.py::test_special_rows_carry_platform_source_tag_and_no_tp` | `data/eval/gen_upgrade/enum_ab_v7/summary.json`（traceability） | 通过：补行前缀「专项补充：<维度>」，不伪造 TP；分类为专项补充行 |
| P0-2 占位点不渲染 | `core/generator/review_render.py`、`core/generator/review_gate.py`、`core/generator/review_trace.py`、`scripts/enum_ab_check.py` | `tests/test_review_render.py::test_placeholder_points_are_skipped_and_emit_no_case_or_missing`、`tests/test_enum_ab_metrics.py::test_placeholder_point_excluded_from_denominator_and_freeze_warns` | `data/eval/gen_upgrade/enum_ab_v7/points_frozen.json`（保留 TP-26）、`summary.json`（placeholder_points） | 通过：不生成用例/不落库/不计 missing；冻结告警保留；state 中占位点未删除 |
| P0-3 交付完整性门禁 | `scripts/enum_ab_delivery.py`、`scripts/enum_ab_supplement.py`、`scripts/enum_ab_check.py` | `tests/test_enum_ab_metrics.py::test_effective_points_missing_gate_fails_when_delivery_lacks_point`、`::test_effective_points_missing_auto_supplements_and_passes` | `data/eval/gen_upgrade/enum_ab_v7/summary.json`（effective_points_missing、missing_repair、checks） | 通过：门禁=0；r1 缺 TP-25 自动补 5 条后归零；退出码 0 |
| P0-4 单测与 checks 回归 | `tests/test_special_matrix.py`、`tests/test_enum_ab_metrics.py`、`tests/test_review_render.py`、`tests/test_review_gate.py`、`tests/test_review_disposition.py` | 全量 pytest 3214 passed | `data/eval/pytest_runs/20261216-151509/result.json` | 通过：23 项 checks 全 true；新增门禁反例单测通过 |
| P1-1 默认 25 点实跑两轮 | `scripts/enum_ab_check.py` 链路 | — | `data/eval/gen_upgrade/enum_ab_v7/`（summary/report/r1/r2/xlsx） | 通过：见②；首轮误把占位点算入 missing 的失败证据保留在 `enum_ab_v7_pre_placeholder_missing_fix_20261216/`，修复后重跑通过 |
| P1-2 收口 | `README.md`、`docs/PROJECT_PROMPT.md`、`docs/reviews/enum_review_gate_fix_report_v5_20261216.md`、本报告 | 见④ | 见④ | 执行中收口：代码提交 `c948363`/`f9cfe30`/`39084b3`/`5e3e483`；文档与报告提交见 git log |

## ② 重跑数字表（默认 25 点契约，真实模型两轮）

| 指标 | 数值 | 证据路径 |
|---|---|---|
| 场景数 / 权限 / 旅程 | 133；权限 18（正 8 / 负 10）；旅程主 11 步 / 分支 13 | `data/eval/gen_upgrade/enum_ab_v7/summary.json`、`report.md` |
| 冻结点数 / 有效点 / 占位 | 25 / 24 / 1（TP-26） | `.../enum_ab_v7/points_frozen.json`、`summary.json` |
| 契约来源表 | 需求枚举 24、人工评审 0、脚本验收占位 1 | `.../enum_ab_v7/contract_sources.json` |
| r1 最终交付行 / 每点均值 | 150；有效点均值 6.25（含占位 6.00） | `.../enum_ab_v7/summary.json`、`.../r1/` |
| r2 最终交付行 / 每点均值 | 197；有效点均值 8.21（含占位 7.88） | `.../enum_ab_v7/summary.json`、`.../r2/` |
| 交付行数=指标用例数 | r1 150=150、r2 197=197 PASS | `.../enum_ab_v7/summary.json`（delivered_case_count/metrics_case_count） |
| 三类溯源行数 | r1：有效 TP 138 / 专项补充 12 / 不可溯源 0；r2：185 / 12 / 0 | `.../enum_ab_v7/summary.json`（traceability）、`report.md` |
| 有效点缺失数 | r1 []、r2 []（门禁=0 PASS）；r1 补前缺 TP-25，自动补渲染 5 条后清零 | `.../enum_ab_v7/summary.json`（effective_points_missing/missing_repair） |
| 强覆盖 | 34/36（r1，补前 32）、32/36（r2，补前 29） | `.../enum_ab_v7/summary.json`、`r1/`、`r2/` |
| jointly_missing | 0.124（补前 0.2248；门禁 ≤0.25 PASS） | `data/eval/gen_upgrade/enum_ab_v7/summary.json` |
| drift_core（补渲染前） | 0.1129（阈值<0.30 PASS；补后观察 0.0858） | `.../enum_ab_v7/summary.json` |
| core_coverage_r1/r2 | 0.814 / 0.8527（补前 0.7132 / 0.6822） | `.../enum_ab_v7/summary.json` |
| scope_variability / wording_variability | 0.2765 / 1.0（观察项） | `.../enum_ab_v7/summary.json` |
| 契约漂移（观察） | 0.04（TP-26 占位不渲染导致，门禁<0.30 PASS） | `.../enum_ab_v7/summary.json`（contract_drift） |
| missing_points | r1 []、r2 [] | `.../enum_ab_v7/summary.json` |
| 两轮最终 xlsx | `.../ui/【_eval_gen_upgrade】-UI测试用例-20261216-155055.xlsx`（r1）、`...-155036.xlsx`（r2）并存 | `.../enum_ab_v7/summary.json`（rounds.file） |
| 项目根 / 契约指纹 | state=archive=`data/projects/_eval_gen_upgrade`；`0b0abb9c274b5a33bb4a1aa1d7acf203a9bfef2c2dafb13c31cba1d85b2651e5` | `.../enum_ab_v7/summary.json`、`report.md` |
| 未用元素 / 未处置 | 未用 36/107，未处置 36 | `.../enum_ab_v7/trace.json` |
| 验收 checks | 23/23 true，退出码 0 | `.../enum_ab_v7/summary.json`、`report.md` |

## ③ 门禁反例自证记录

- `tests/test_special_matrix.py::test_special_rows_carry_platform_source_tag_and_no_tp`：专项补行带「专项补充：<维度>」且不含伪造 TP，`classify_notes` 归为专项补充不被判不可溯源。
- `tests/test_review_render.py::test_placeholder_points_are_skipped_and_emit_no_case_or_missing`：占位点不产生任何用例行、不进入 missing；真实门禁中 TP-26 无交付行。
- `tests/test_enum_ab_metrics.py::test_effective_points_missing_gate_fails_when_delivery_lacks_point`：构造交付 xlsx 缺有效点 TP-02，断言 `effective_points_missing_zero=false` 且 `main()` 退出码为 1（反例可失败）。
- `tests/test_enum_ab_metrics.py::test_effective_points_missing_auto_supplements_and_passes`：同一缺失去向自动补渲染并重新落库后，缺失清零、退出码 0（可通过）。
- 首轮实跑反例：占位 TP-26 误入 `frozen_ids` 使 `no_missing_points=false`，证据保留于 `data/eval/gen_upgrade/enum_ab_v7_pre_placeholder_missing_fix_20261216/`；修复提交 `5e3e483` 后重跑 23/23 通过。

## ④ 收口验证记录

| 验证 | 结果 | 证据路径 |
|---|---|---|
| 全量 pytest（归档） | 3214 passed / 2 skipped / exit 0 | `data/eval/pytest_runs/20261216-151509/result.json` |
| `config/ci_gate.json::min_passed` | 3214（只升不降，与全量一致） | `config/ci_gate.json` |
| `scripts/ci_gate.py` | 3/4：单测 3214 PASS、生成审计 7105 行/0 违规 PASS、可判定率 79.8% PASS、全量通过率 FAIL（缺 `runs/result.json`）、契约漂移 SKIP | `data/eval/v7_ci_gate_final_20261216.log` |
| 通用性 `verify_generality` | 电商订单 6/6、支付交易 5/5、审计违规 0 | `data/eval/v7_verify_generality_final_20261216.log` |
| 干净 worktree 复验 HEAD `5e3e483` | pytest 3214 passed/exit 0；trace 含 `dispositions` 与 `undisposed_elements`；`ci_gate` 单测维 PASS 3214/0 | `data/eval/v7_worktree_final_20261216.log`、`data/eval/v7_worktree_ci_20261216.log` |

备注：首轮 worktree `ci_gate` 曾出现一次 3213/1 failed（未保留该次失败用例输出，同 HEAD 复跑 3214/0 PASS），列为残余风险继续观察；worktree 验证后已 remove。

## ⑤ 未达标项与风险

- **待环境**：`ci_gate` 第 4 维全量通过率仍 FAIL——内网目标 `http://172.16.41.212:8086/` 当前不可达，`data/projects/商用大数据/runs/` 无 `result.json`；按红线未放宽 `require_run`，也未造样本。
- **待人工**：`/cases/review` 真实人工改/删/增评审与 36 个未用 PRD 元素三态处置未完成（指引 `docs/guides/review_page_operation_20261216.md`，处置前快照 `data/eval/review_human_20261216/`），未用脚本冒充人工。
- **待用户**：gold 基线是否冻结候选 N=10 由用户决定，`data/eval/gold/baseline.json` 未改动。
- **待环境/人工**：浏览器点击操作留痕未采集。
- **残余风险**：worktree `ci_gate` 单测维出现一次不可复现失败（详见④备注）；两轮模型生成存在随机性，数字以本次归档为准；`contract_drift` 观察值 0.04 因占位点不渲染，属预期观察现象且门禁已通过。

## ⑥ 文档更新摘要

- `README.md` 与 `docs/PROJECT_PROMPT.md`：v5/v6 段标为历史口径；新增 v7 段说明专项补行来源标识、占位点不渲染、交付完整性零缺失门禁、v7 真实两轮数字与证据路径、待办事项。
- 补提交 `docs/reviews/enum_review_gate_fix_report_v5_20261216.md` 与本报告；仅暂存本任务相关文档与代码，未动工作区无关删除/未跟踪文件。
