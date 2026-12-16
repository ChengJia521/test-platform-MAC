# 场景枚举 + 测试点评审门修复报告 v4（2026-12-16）

> 任务：按评审方冻结口径实现「契约核心覆盖」门禁并完成收尾。
> 红线遵守：未改 `config/models.json` 与 `core/generator/case_generator.py` 模型链；未改任何阈值/口径；共享层未新增业务词表（全量含 `tests/test_no_new_hardcoded_vocab.py` 通过）；报告数字均来自本次运行落盘归档；`data/eval/gold/baseline.json` 未改；未用脚本模拟人工；未暂存工作区无关改动/删除/未跟踪文件。

## ① 逐项任务完成表

| 任务 | 改动文件 | 单测 | 证据路径 | 结果 |
|---|---|---|---|---|
| P0-1 指标实现 | `scripts/enum_ab_drift.py`（`contract_core` 仅取 `expected`、清洗规则编号字段与空心状态、空核/占位点单列；`jointly_missing`、`core_coverage_r1/r2`、按 TP 明细）；`scripts/enum_ab_check.py`（`jointly_missing<=0.25` 门禁、`drift_core<0.30` 门禁、报告/汇总并列输出）；`config/ci_gate.json`（`min_passed` 3197→3202，只升不降） | `tests/test_enum_ab_metrics.py` 12 passed；全量归档 3202 passed | `data/eval/v4_precheck_20261216.txt`；`data/eval/v4_preflight_metrics_20261216.json`；`data/eval/v4_baseline_repro_20261216.json`；`data/eval/gen_upgrade/enum_ab_v4/summary.json`、`report.md` | 完成（离线冻结基线精确复现；`jointly_missing` 门禁实测 PASS） |
| P0-2 单测补齐 | `tests/test_enum_ab_metrics.py`：`test_clean_rule_number_and_hollow_state_tokens_keep_real_ones`、`test_empty_core_tp_excluded_from_denominators`、`test_jointly_missing_catches_both_rounds_missing_same_core`、`test_jointly_missing_fails_exit_code_and_passes_when_compliant`、`test_contract_gap_hints_and_supplement`、原有 drift 四情形回归 | `tests/test_enum_ab_metrics.py` 12 passed；全量 3202 passed / 2 skipped | `tests/test_enum_ab_metrics.py`；`data/eval/pytest_runs/20261216-112142/result.json` | 完成（能失败：超阈值退出码非 0；能通过：合规退出码 0；四情形回归不退） |
| P1-1 定向补渲染 | `scripts/enum_ab_check.py`（`contract_gap_hints` / `contract_gap_supplement` 调用链）；`scripts/enum_ab_supplement.py`（按 `jointly_missing` 的逐 TP 缺口生成补渲染，只补渲染、不改模型链、不伪造用例） | 定向单测 `test_contract_gap_hints_and_supplement`；真实模型两轮重跑 | `data/eval/gen_upgrade/enum_ab_v4/summary.json`、`r1/joint_gap.json`、`r2/joint_gap.json`、`r1/render.json`、`r2/render.json` | 完成（`jointly_missing` 0.1860→0.0853；`drift_core` 0.1390→0.1104 未推高；补渲染 r1 +91 例 / r2 +96 例） |
| P1-2 契约来源披露 | 契约来源核查与报告披露（未改共享层业务词/阈值） | 冻结数据核对 `points_frozen.json`、`summary.json` | `data/eval/gen_upgrade/enum_ab_v4/points_frozen.json`、`summary.json`；`data/projects/_eval_gen_upgrade/review/testpoints.json` | 完成：25 点 = 需求枚举 24 + 占位点 TP-26（`dim=custom`、`source=评审验收`）1；人工评审独立来源 0；占位点不计入 `points≤25` 与门禁分母；v2（24 点，含 TP-99 占位）/v3-v4（25 点，TP-25/26 替换 TP-99）契约不同，数字不作同口径改善对比 |
| P1-3 防少写用例换低漂移 | 无需代码改动；重跑核验平均用例数与全部门禁并列 | 全量 3202 passed；重跑 summary 核验 | `data/eval/gen_upgrade/enum_ab_v4/summary.json`、`r1/cases.json`、`r2/cases.json`、`r1/coverage.json`、`r2/coverage.json` | 完成：r1/r2 用例 211/199，按 25 点平均 8.44/7.96（按 24 非占位有效点 8.79/8.29）；强覆盖 33/36 与 32/36；`missing_points` 空；契约漂移 0.0（25/25）；两轮 xlsx 唯一并存 |
| P1-4 文档同步 | `README.md`、`docs/PROJECT_PROMPT.md`（新增 v4 段；v3 标题标注「历史口径，已被 v4 取代」；说明 `jointly_missing`/`drift_core` 双门禁、清洗规则、三类漂移字段、v4 实测与证据路径） | 文档相关单测与全量回归；本次文档改动后另行核对路径/数字 | `README.md`；`docs/PROJECT_PROMPT.md`；本报告 | 完成 |
| P1-5 干净检出验证与独立 commit | 代码提交 `96609a1`（5 文件：`config/ci_gate.json`、`scripts/enum_ab_drift.py`、`scripts/enum_ab_check.py`、`scripts/enum_ab_supplement.py`、`tests/test_enum_ab_metrics.py`）；文档与本报告随后独立提交 | worktree 全量 3202 passed / 2 skipped；ci_gate 单测维 PASS；trace 字段核验 | `data/eval/v4_worktree_verify_20261216.log`；`data/eval/v4_ci_gate_20261216.log`；`data/eval/v4_verify_generality_20261216.log`；`data/eval/pytest_runs/20261216-112142/result.json` | 完成（干净 worktree `/tmp/enum_v4_clean_20261216b/test-platform` HEAD=`96609a1`，验证后已 remove） |

## ② 重跑验收数字表（每行带证据路径）

| 指标 | 本次实测（v4） | 说明/对照 | 证据路径 |
|---|---:|---|---|
| 场景数 | 133 | 枚举场景总数 | `data/eval/gen_upgrade/enum_ab_v4/summary.json` |
| 冻结测试点与来源 | 25 点 | 需求枚举 24 + 评审验收占位 1（TP-26，`dim=custom`）；人工评审独立来源 0；TP-26 不计入门禁分母 | `data/eval/gen_upgrade/enum_ab_v4/points_frozen.json`、`summary.json` |
| r1 / r2 用例数 | 211 / 199 | 补渲染后；两轮 xlsx 均唯一存在 | `data/eval/gen_upgrade/enum_ab_v4/r1/cases.json`、`r2/cases.json`、`summary.json` |
| 每点平均用例数 | r1 8.44 / r2 7.96（按 25 点）；8.79 / 8.29（按 24 非占位有效点） | 防少写用例换低漂移观察项 | `data/eval/gen_upgrade/enum_ab_v4/summary.json`、`r1/cases.json`、`r2/cases.json` |
| 强覆盖（r1 / r2） | 33/36 与 32/36 | 初始 31/31；弱覆盖定向后 32/32；补渲染后 33/32；底线 ≥24/36、目标 ≥30/36 均满足 | `data/eval/gen_upgrade/enum_ab_v4/r1/coverage.json`、`r2/coverage.json`、`summary.json` |
| `jointly_missing`（门禁 ≤0.25） | **0.0853 PASS** | 补渲染前 0.1860；基线（清洗后 v3 归档）19.4% | `data/eval/gen_upgrade/enum_ab_v4/summary.json`、`r1/joint_gap.json`、`r2/joint_gap.json` |
| `drift_core`（门禁 <0.30） | **0.1104 PASS** | 补渲染前 0.1390（未推高）；旧 v3 归档 0.0694 为旧契约/旧全文口径历史值，不可直接对比 | `data/eval/gen_upgrade/enum_ab_v4/summary.json` |
| `core_coverage_r1` | 0.8295（82.9%） | 补渲染前 0.6589；v3 归档清洗基线 72.1% | `data/eval/gen_upgrade/enum_ab_v4/summary.json` |
| `core_coverage_r2` | 0.8837（88.4%） | 补渲染前 0.7907；v3 归档清洗基线 76.0% | `data/eval/gen_upgrade/enum_ab_v4/summary.json` |
| `scope_variability` / `wording_variability` | 0.2162 / 0.96 | 观察项只报不拦 | `data/eval/gen_upgrade/enum_ab_v4/summary.json` |
| 契约漂移（`contract_drift`） | 0.0，`ok`，25/25 | 本轮真实落库用例契约对比 | `data/eval/gen_upgrade/enum_ab_v4/summary.json` |
| `missing_points` | 空 | 无缺口 | `data/eval/gen_upgrade/enum_ab_v4/summary.json` |
| 两轮 xlsx 路径 | `20261216-112345` 与 `20261216-112854` 两份并存 | 唯一文件名 | `data/eval/gen_upgrade/enum_ab_v4/summary.json`、`data/projects/_eval_gen_upgrade/cases/ui/` |
| 未用 PRD 元素 / 未处置数 | 36/107 / 36 | trace 处置字段存在且可读 | `data/eval/gen_upgrade/enum_ab_v4/trace.json`、`summary.json` |
| 全量 pytest | 3202 passed / 2 skipped / exit 0 | 归档 `data/eval/pytest_runs/20261216-112142/result.json` | `data/eval/pytest_runs/20261216-112142/result.json` |
| 通用性 | 电商订单 6/6；支付交易 5/5；审计 0 违规 | `verify_generality` | `data/eval/v4_verify_generality_20261216.log` |
| `ci_gate` | 3/4 | 单测 PASS 3202；生成审计 PASS 7105 行/0 违规；可判定率 PASS 79.8%；全量通过率 FAIL（无 `runs/result.json`）；契约漂移 SKIP | `data/eval/v4_ci_gate_20261216.log` |
| worktree 复验 | 3202 passed / 2 skipped；单测维 PASS；trace 字段 True/True/True/36 | 干净检出 HEAD `96609a1` | `data/eval/v4_worktree_verify_20261216.log` |

## ③ 可行性预检与反例自证记录

- **预检顺序**：先离线复算归档基线，再写代码；预检结果已先落盘（`data/eval/v4_precheck_20261216.txt`、`data/eval/v4_preflight_metrics_20261216.json`）。
- **冻结基线复现（清洗后，v3 归档实测与本次预检一致）**：核心 129 点；空核 TP 2（TP-04 空核 + TP-26 占位且空核）；`core_points=129`；r1 覆盖 93/129=72.1%；r2 覆盖 98/129=76.0%；`jointly_missing`=25/129=19.4%（0.1938）；非空核 23 点。
- **旧 v3 `drift_core` 复现**：24 个非空核均值 0.0723，按 25 个 TP 取平均 0.0694（`v4_precheck_20261216.txt` 已记录）；该数字为旧契约/旧集合口径历史值，v4 新清洗口径的 `drift_core` 为 0.1104，二者不可直接当作同口径改善。
- **可行性判断**：清洗后基线 `jointly_missing=0.1938 ≤ 0.25`，可达；非恒过/非恒不过（存在两轮都漏同一核心断言的反例会超阈值且退出码非 0）。
- **阈值核对（未改）**：`jointly_missing ≤ 0.25`、`drift_core < 0.30`、强覆盖 ≥24/36、目标 ≥30/36、`points≤25`、`ci_gate require_run=true`、`min_passed` 仅从 3197 抬到 3202。
- **反例与通过单测（均可运行）**：
  - `tests/test_enum_ab_metrics.py::test_jointly_missing_fails_exit_code_and_passes_when_compliant`：两轮都漏核心断言→`jointly_missing=1.0`、`checks.jointly_missing_le_25pct=False`、`main()` 退出码非 0；合规覆盖→`jointly_missing=0.0`、检查为 True、退出码 0。
  - `tests/test_enum_ab_metrics.py::test_jointly_missing_catches_both_rounds_missing_same_core`：证明原 `drift_core` 对称差盲区（两轮同漏时 `drift_core=0`）由 `jointly_missing=1.0` 捕获；全覆盖时归零。
  - `tests/test_enum_ab_metrics.py::test_clean_rule_number_and_hollow_state_tokens_keep_real_ones`：规则编号字段剔除、真实字段保留；空心状态剔除、真实状态保留。
  - `tests/test_enum_ab_metrics.py::test_empty_core_tp_excluded_from_denominators`：空核 TP 单列且不计入任何分母。
  - `tests/test_enum_ab_metrics.py::test_contract_gap_hints_and_supplement`：按 TP 缺口提示与补渲染调用断言。
  - `tests/test_enum_ab_metrics.py::test_contract_drift_core_four_cases`：drift 四情形回归（同义改写→0；漏契约断言→超阈值；仅多写额外断言→`drift_core` 不变而 `scope_variability` 上升；整点缺失→上升）。
  - 本次校验：`tests/test_enum_ab_metrics.py` **12 passed**；全量 **3202 passed / 2 skipped**（归档见上）。
- **参考口径说明**：评审方给出的未清洗参考值（229 点、r1/r2 60.3%/64.2%、两轮都漏 32.8%、规则编号噪声 36 个且两轮 100% 漏）作为背景参考，不作为本机冻结复现校验；本机冻结复现校验以清洗后基线为准并全部匹配上述 129/2/72.1/76.0/19.4。

## ④ 干净检出验证记录

- worktree 路径：`/tmp/enum_v4_clean_20261216b/test-platform`（`git worktree add --detach "$W/test-platform" 96609a1`，HEAD=`96609a1`；验证后已 `git worktree remove --force`）。
- 夹具准备：仅同步 `data/`（`cp -R data/. "$W/test-platform/data/"`）与本地 `.env`；按既有环境变量口径设置 `PYTEST_PY=<主仓>/.venv/bin/python`；未改任何配置或模型链。
- 全量 pytest：**3202 passed, 2 skipped**，exit 0（日志 `data/eval/v4_worktree_verify_20261216.log`）。
- `ci_gate` 单测维：**PASS 3202 passed / 0 failed（阈值 ≥3202）**；生成审计 PASS（7105 行 / 0 违规）；可判定率 PASS 79.8%；全量通过率 FAIL（`runs/` 无 `result.json`）；契约漂移 SKIP；`RESULT: FAIL (3/4)`。
- trace 处置字段核验：`review_trace.trace` 源码含 `undisposed_elements`、`dispositions`；归档 `trace.json` 的 `counts.undisposed_elements=36`，真实可读（`trace_fields: True True True 36`）。
- 过程说明：首次复验使用 `cp -R data "$W/test-platform/data"` 时因目标 `data/` 已存在导致目录嵌套为 `data/data`，出现 39 个夹具缺失的假失败；确认根因后改用 `cp -R data/. .../data/` 合并同步并重验通过，未改任何代码/阈值，最终证据以本次成功日志为准。

## ⑤ 未达标项与风险（含待环境/待人工/待用户）

1. **待环境：内网全量通过率维仍为 FAIL（ci_gate 3/4）**。`runs/` 下无 `result.json`，`require_run=true` 未改；等待具备内网目标环境可跑全量的执行环境。
2. **待人工：`/cases/review` 真实评审与 36 个未用 PRD 元素三态处置**。未用脚本模拟；操作指引 `docs/guides/review_page_operation_20261216.md`，处置前快照 `data/eval/review_human_20261216/`；等待人工在浏览器完成改/删/增→diff→冻结与处置后重跑 trace/enum_ab，预期 `undisposed_elements=36` 真实下降。
3. **待用户：gold 候选 N=10 基线是否冻结**。`data/eval/gold/baseline.json` 未改，候选标注未删；冻结权在用户，等待确认。
4. **观察与残余风险**：
   - `scope_variability=0.2162`、`wording_variability=0.96` 仍仅作观察，不参与门禁；`jointly_missing=0.0853` 虽通过但距 0.25 仍有裕度，后续若降级/减少补渲染需复跑门禁。
   - 占位点 TP-26（`dim=custom`、`source=评审验收`）已单列且不计入 `points≤25` 与门禁分母；v2 的 24 点、v3/v4 的 25 点契约来源不同，历史数字不可直接比较。
   - `config/models.json` 与 `core/generator/case_generator.py` 未改；`config/ci_gate.json` 仅将 `min_passed` 从 3197 提高到 3202，未降低任何阈值。

## ⑥ README / PROJECT_PROMPT 更新摘要

- `README.md`：新增「2026-12-16 v4 口径：契约核心覆盖与充分性门禁（当前有效）」段，面向使用者通俗说明 `jointly_missing`（充分性、两轮都漏同一核心断言）与 `drift_core`（稳定性、两轮覆盖对称差）为何必须并列、清洗规则（规则编号字段、空心通用状态、空核/占位点）、v4 实测数字与失败事实、证据路径；v3 段标题标为「历史口径，已被 v4 取代」。
- `docs/PROJECT_PROMPT.md`：新增 v4 四条（双门禁职责与清洗规则、本次实测与 `jointly_missing` 通过事实、门禁与证据路径、待环境/待人工/待用户），并明确 v2/v3 为历史口径；与 README 数字一致，不再把旧 120/119 条或旧漂移数字当当前验收口径。
