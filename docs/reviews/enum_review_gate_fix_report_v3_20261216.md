# 场景枚举 + 测试点评审门修复报告 v3（2026-12-16）

> 范围：v2 遗留的提交边界不自洽、漂移口径把断言体量差误判为漂移、渲染侧断言粒度稳定。
> 红线遵守：未改 `config/models.json` 与模型链；未放松任何阈值；共享层未新增业务词表；数字均来自本次落盘归档；未用脚本冒充人工；`gold baseline.json` 未改。

## ① 逐项任务完成表

| 任务 | 改动文件 | 单测 | 证据路径 | 结果 |
|---|---|---|---|---|
| P0-1 提交边界修复 | `core/agents/case_agent/tools.py`、`core/generator/case_library.py`、`core/generator/review_gate.py`、`core/generator/review_render.py`、`core/generator/review_trace.py`、`core/store.py`、`web/review_views.py`、`web/server2.py`、`scripts/gold_regression.py`、`scripts/pytest_archive.py`、`tests/test_review_gate.py`、`tests/test_review_render.py`、`tests/test_review_disposition.py`、`tests/test_evidence_archive.py`（提交 `261eb06`）；`scripts/enum_ab_drift.py`、`scripts/enum_ab_check.py`、`core/generator/review_gate.py`、`core/generator/review_render.py`、`tests/test_enum_ab_metrics.py`、`tests/test_review_render.py`、`config/ci_gate.json`（提交 `bafbdb8`） | 干净 worktree 全量 `tests`：3197 passed / 2 skipped；`ci_gate` 单测维 PASS；trace 处置字段存在 | `data/eval/v3_worktree_verify_20261216.log`；`data/eval/pytest_runs/20261216-104825/result.json`；提交 `261eb06`、`bafbdb8` | 通过（干净检出 worktree `/tmp/enum_v3_clean/test-platform`，验证后已 `git worktree remove`；备注：本地 worktree 需注入 `PYTEST_PY` 指向主仓 `.venv`，其余使用同步的 `data/` 夹具） |
| P0-2 漂移口径修正（度量侧） | `scripts/enum_ab_drift.py`：契约核心要点集 + `drift_core`/`scope_variability`/`point_scope_ratio`；`scripts/enum_ab_check.py`：门禁只认 `drift_core<0.30`，三字段并列输出 | `tests/test_enum_ab_metrics.py::test_contract_drift_core_four_cases`（同义改写→0；漏契约断言→超阈值；仅多写额外断言→`drift_core` 不变且 `scope_variability` 上升；整点缺失→上升）；相关定向 22 passed | `data/eval/gen_upgrade/enum_ab_v3/summary.json`；`tests/test_enum_ab_metrics.py` | 通过；四情形可失败、不恒红也不恒绿 |
| P1-1 断言粒度稳定（根因侧） | `core/generator/review_render.py`（渲染提示/定向补渲染硬约束：契约要点逐条断言、不得自行增删范围）；`core/generator/review_gate.py`（`contract_block` 同步约束） | `tests/test_review_render.py::test_prompt_and_contract_block_enforce_contract_points`；`pytest tests/test_review_render.py -q` 通过 | `tests/test_review_render.py`；`data/eval/gen_upgrade/enum_ab_v3/summary.json` | 完成（门禁目的达成：额外断言不再推高 `drift_core`）；残余观察：粒度摆动最大仍为 TP-15=2.53×，已如实列观察项 |
| P1-2 重跑验收 | 真实模型两轮重跑 `scripts/enum_ab_check.py --out data/eval/gen_upgrade/enum_ab_v3` | 全量 pytest 归档 3197 passed | 归档目录 `data/eval/gen_upgrade/enum_ab_v3/`（`summary.json`、`report.md`、`r1/`、`r2/`、`trace.json`、`page.html`） | 通过：`drift_core=0.0694`；两轮 xlsx 唯一并存；`missing_points` 空；未用元素 36/107 待人工 |
| P1-3 文档同步 | `README.md`、`docs/PROJECT_PROMPT.md` | 无代码行为改动；文档数字与归档逐项核对 | 两份文档 v3 段；本报告 | 完成：v2 的 0.4764 已标历史口径；README/PROJECT_PROMPT 新增 v3 通俗说明 |
| P1-4 独立 commit | 仅暂存本任务相关文件：`261eb06`（14 文件 v1 修复层补齐）、`bafbdb8`（7 文件 v3 漂移与渲染约束）、随后文档/报告独立提交 | 提交前已跑定向与全量 | 提交说明附证据路径；`git log --oneline -6` | 完成；工作区无关删除/未跟踪文件未暂存、未改动 |

## ② 重跑验收数字表（每行带证据路径）

| 指标 | 数值（v3 当前口径） | v2 旧口径对照 | 证据路径 |
|---|---:|---:|---|
| 场景数 | 133 | 133 | `data/eval/gen_upgrade/enum_ab_v3/summary.json` |
| 冻结测试点 | 25 | 24 | `data/eval/gen_upgrade/enum_ab_v3/summary.json` |
| 两轮用例数（r1/r2） | 88 / 122 | 126 / 152 | `data/eval/gen_upgrade/enum_ab_v3/summary.json`、`r1/cases.json`、`r2/cases.json` |
| 强覆盖（r1 / r2） | 32/36 与 31/36（目标 ≥30/36、底线 ≥24/36） | 31/36 与 32/36 | `data/eval/gen_upgrade/enum_ab_v3/summary.json`、`r1/coverage.json`、`r2/coverage.json` |
| `drift_core`（门禁） | **0.0694**（PASS，<0.30） | 0.4764（旧 Jaccard，FAIL，已标历史口径） | `data/eval/gen_upgrade/enum_ab_v3/summary.json` |
| `scope_variability`（观察） | 0.1985 | — | `data/eval/gen_upgrade/enum_ab_v3/summary.json` |
| `wording_variability`（观察） | 0.96 | 1.0 | `data/eval/gen_upgrade/enum_ab_v3/summary.json` |
| 粒度 max/min | TP-15=2.53×（min 1.0） | — | `data/eval/gen_upgrade/enum_ab_v3/summary.json` (`point_scope_ratio`) |
| 契约漂移 | 0.0（`ok`，25/25） | 0.0 | `data/eval/gen_upgrade/enum_ab_v3/summary.json` |
| `missing_points` | 空 | 空 | `data/eval/gen_upgrade/enum_ab_v3/summary.json` |
| 两轮 xlsx | `20261216-105420`、`20261216-110002`（不同且并存） | `102514`、`103017` | `data/eval/gen_upgrade/enum_ab_v3/summary.json`、`data/projects/_eval_gen_upgrade/cases/ui/` |
| 未用 PRD 元素 / 未处置 | 36/107 / 36（待人工） | 36/107 / 36 | `data/eval/gen_upgrade/enum_ab_v3/trace.json`、`page.html` |
| 全量 pytest | 3197 passed / 2 skipped / exit 0 | 3196 passed（v2 归档） | `data/eval/pytest_runs/20261216-104825/result.json` |
| 通用性 | 电商订单 6/6、支付交易 5/5、审计 0 违规 | — | `data/eval/v3_verify_generality_20261216.log` |
| `ci_gate` | 3/4（单测 PASS 3197、生成审计 PASS、可判定率 PASS 79.8%、全量通过率 FAIL 无 `runs/result.json`、契约漂移 SKIP） | 3/4 | `data/eval/v3_ci_gate_20261216.log` |

## ③ 干净检出验证记录

- worktree 路径：`/tmp/enum_v3_clean/test-platform`（`git worktree add --detach ... HEAD`，HEAD=`bafbdb8`；验证后已 `git worktree remove --force`）
- 本地夹具准备：同步 `data/`、复制本地 `.env`；因 worktree 无 `.venv`，按既有环境变量入口设置 `PYTEST_PY=<主仓>/.venv/bin/python`（未改任何配置/模型链）
- 全量 pytest：**3197 passed, 2 skipped**，exit 0
- `ci_gate` 单测维：**PASS 3197 passed / 0 failed（阈值 ≥3197）**；生成审计 PASS 7105 行 / 0 违规；可判定率 PASS 79.8%；全量通过率 FAIL（`runs/` 下无 `result.json`，本次未跑内网全量）；契约漂移 SKIP（未传 `--contract`）；`RESULT: FAIL (3/4)`
- `enum_ab` 依赖的 trace 处置字段：`undisposed_elements`/`dispositions` 存在，`undisposed_elements=36` 真实可读
- 证据：`data/eval/v3_worktree_verify_20261216.log`

## ④ 未达标项与风险（含待人工项）

1. **待环境：内网全量运行**。`ci_gate` 第 4 维要求 `runs/result.json` 且 `require_run=true`，本次未执行内网全量运行，故如实保留 `FAIL (3/4)`；未改 `require_run`/`min_passed`（仅按通过数从 3196 抬到 3197）或任何阈值。等待对象：具备内网目标环境可跑全量的执行环境。
2. **待人工：`/cases/review` 真实评审与 36 个未用元素处置**。本次未用脚本模拟；处置前 state/HTML 与操作指引已留存（`docs/guides/review_page_operation_20261216.md`、`data/eval/review_human_20261216/`）。等待对象：人工在浏览器完成改/删/增→diff→冻结与三态处置后重跑 trace/enum_ab，预期未处置数真实下降。
3. **待用户：金标基线冻结**。`data/eval/gold/baseline.json` 未改，候选 N=10 标注未删；`STATUS.md` 已保留历史与本次实测，冻结权仍在用户。等待对象：用户确认。
4. **残余观察风险**：`scope_variability=0.1985`、TP-15 粒度比 2.53×，说明两轮断言体量仍有摆动；由于门禁只看契约核心要点对称差，该摆动不推高 `drift_core`，但若后续评审希望进一步压缩体量差，可继续观察并调整渲染粒度提示。
5. **契约核心未覆盖不构成漂移**：`drift_core` 按两轮对核心点覆盖集的对称差计算，若两轮都漏同一核心断言则对称差为 0；当前 `missing_points` 为空且契约漂移 0.0，单轮漏核心断言已被单测证明会超阈值，但仍建议后续评审关注按 TP 的 `missing_r1/missing_r2` 明细（归档 `summary.json` 明细中可见）。

## ⑤ README / PROJECT_PROMPT 更新摘要

- `README.md`：旧验收段与 v1/v2 段均明确标为历史口径；v2 标题改为「历史口径，已被 v3 契约锚定取代」；新增「2026-12-16 v3 口径：契约锚定漂移与断言粒度稳定（当前有效）」段，通俗说明：冻结测试点契约核心要点如何固定、`drift_core` 对称差怎么算、为什么 v2 0.4764 不再适用、`scope_variability`/`point_scope_ratio`/`wording_variability` 各看什么、阈值未动、本次两轮数字与证据路径、待环境/待人工/待用户项。
- `docs/PROJECT_PROMPT.md`：旧验证段与 v1/v2 段标为历史口径；v2 标题改为历史；新增 v3 四条（漂移算法与旧口径失效原因、本次实测、证据与门禁、待环境/待人工/待用户），与 README 数字一致。
