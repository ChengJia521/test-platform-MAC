# 场景枚举+测试点评审门修复报告 v2（2026-12-16）

## ① 逐项任务完成表

| 任务 | 改动文件 | 单测 | 证据路径 | 结果 |
|---|---|---|---|---|
| P0-1 漂移口径重定义：语义要点级相似度，措辞哈希降为观察字段 | `scripts/enum_ab_drift.py`（新增）、`scripts/enum_ab_check.py` | `tests/test_enum_ab_metrics.py`（7 passed；`test_semantic_drift_rewording_is_zero_and_changes_fail` 覆盖同义改写 drift=0、断言值/状态改动超阈值、整点缺失上升） | `data/eval/gen_upgrade/enum_ab/summary.json`、`r1/cases.json`、`r2/cases.json`、`data/eval/pytest_runs/20261216-102106/result.json` | 已实现并将真实两轮重跑：`drift=0.4764`（仍 ≥0.30 FAIL，如实保留）；`wording_variability=1.0` 仅观察，不作为门禁；阈值未放松。 |
| P0-2 落库覆盖根因修复：`write_cases` 不再复用 pending 旧 file | `core/agents/case_agent/tools_io.py` | `tests/test_case_file_overwrite.py::test_same_process_two_write_cases_keep_both_files`（同进程连续两次写文件路径不同且均存在） | `data/eval/gen_upgrade/enum_ab/summary.json`（r1/r2 `file` 不同）；两份 xlsx 实体均存在：`data/eval/gen_upgrade/projects/_eval_gen_upgrade/cases/ui/【_eval_gen_upgrade】-UI测试用例-20261216-102514.xlsx`、`…-20261216-103017.xlsx` | 已修复；同进程两轮路径不同且两文件并存。 |
| P1-1 ci_gate 全量样本：真实全量运行并复跑 ci_gate | `config/ci_gate.json`（`min_passed` 3194→3196，只升不降） | 全量 `tests`：3196 passed / 2 skipped / 0 failed / exit 0（`scripts/pytest_archive.py`） | `data/eval/pytest_runs/20261216-102106/result.json`；`data/eval/ci_gate_20261216.log`；`data/eval/ci_gate_full_attempt_20261216/result.json`；`logs/generality_report.json` | 单测/生成审计/可判定率 3 项 PASS；全量通过率 **FAIL**（`runs` 下无 `result.json`）；`ci_gate` 结果 FAIL (3/4)。原因：项目内网地址 `http://172.16.41.212:8086/` 连接超时（curl exit 28），无法执行真实全量 UI 用例；未改 `require_run` 或任何阈值。 |
| P1-2 人工留痕与处置实操 | `docs/guides/review_page_operation_20261216.md`（新增操作指引） | 无（人工项，未用脚本模拟） | `data/eval/review_human_20261216/{before_state.json,before.html,before_trace.json,meta.json}` | **待人工**：已归档处置前 state/HTML/trace 基线；未用元素 36/107、已处置 0、未处置 36。等待人工在浏览器完成改/删/增→diff→冻结及三态处置后重跑 trace/enum_ab。 |
| P1-3 gold `STATUS.md` 更新 | `data/eval/gold/STATUS.md`（追加 2026-12-16 实测，保留历史） | `scripts/gold_regression.py` 已运行（exit 0） | `data/eval/gold/runs/20261216-100754/result.json` | 规则尺：基线 N=8 口径 Y 21/21、N 判住 7/8；候选 N=10 口径 Y 21/21、N 判住 9/10；G26/G27 已判住，当前规则尺盲区 G29；模型尺未运行（null）；`baseline.json` 未改，基线冻结待用户确认。 |
| P1-4 文档一致化 | `README.md`、`docs/PROJECT_PROMPT.md` | 无（文档） | `README.md`、`docs/PROJECT_PROMPT.md` 文末 2026-12-16 v2 段 | 旧验收段（120/119、漂移 0% 等）已标注“历史口径，2026-12-16 前”；新增 v2 语义要点漂移算法、本次真实数字（含 `drift=0.4764` 失败事实）与证据路径。 |
| P1-5 独立 commit | 本任务相关文件分批提交 | 各提交前对应定向/全量测试已跑 | `git log --oneline -3`：`b09f4c0`（语义漂移）、`e3e8792`（落库覆盖）、文档/报告收尾提交 | 未带入工作区无关改动、删除与未跟踪文件（`data/*` 按仓库 `.gitignore` 不入库，证据保留在落盘路径）。 |

## ② 重跑验收数字表（每行带证据路径）

| 指标 | 旧口径 / 参考 | 新口径 / 本次 | 证据路径 |
|---|---|---|---|
| 两轮语义要点漂移 | 旧全文内容签名 `wording_variability=1.0`（v1 全文字符串哈希 `drift=1.0`） | **0.4764（≥0.30，FAIL）**；阈值仍为 <0.30 | `data/eval/gen_upgrade/enum_ab/summary.json`、`report.md` |
| 契约漂移（冻结 24 点 vs 落库备注 TP 集） | — | `ok`，0.0（frozen 24 / case_tps 24 / missing [] / extra []，两轮均 ok） | `data/eval/gen_upgrade/enum_ab/summary.json`、`r1/cases.json` |
| 场景枚举 | — | 133 场景；permission 正 8/负 10；journey 主路径 11 步+分支 13；多选 3；永久 7；状态合法/非法 13 | `data/eval/gen_upgrade/enum_ab/summary.json`、`scenarios.json` |
| 测试点 | — | 草稿 24、冻结 24（≤25 阈值保持） | `data/eval/gen_upgrade/enum_ab/summary.json`、`points_frozen.json` |
| 两轮模型渲染用例数 | v1 历史 120/119 | r1=126、r2=152 | `data/eval/gen_upgrade/enum_ab/r1/cases.json`、`r2/cases.json` |
| 强覆盖（断言口径） | v1 历史 30/31 /36 | r1 定向补渲染 30→**31/36**，r2 **29→32/36**；底线≥24、目标≥30 均保持 | `data/eval/gen_upgrade/enum_ab/r1/coverage.json`、`r2/coverage.json`、`summary.json` |
| 未用 PRD 元素 / 未处置 | — | 元素 107、已用 71、未用 36、已处置 0、未处置 **36** | `data/eval/gen_upgrade/enum_ab/trace.json`、`page.html`；处置前快照 `data/eval/review_human_20261216/` |
| 落库文件名（同日两轮） | 修复前同进程覆盖 | `20261216-102514` 与 `20261216-103017` 两份 xlsx 均存在 | `data/eval/gen_upgrade/enum_ab/summary.json`、`data/eval/gen_upgrade/projects/_eval_gen_upgrade/cases/ui/` |
| 全量单测 | — | 3196 passed / 2 skipped / 0 failed，exit 0（38.20s） | `data/eval/pytest_runs/20261216-102106/result.json` |
| 金标回归（规则尺） | 历史 Y21/21 N6/8 | 基线 N=8：Y 21/21、N 7/8；候选 N=10：Y 21/21、N 9/10；A/I 0；重复 6 对；空心 4；无回归；盲区 G29 | `data/eval/gold/runs/20261216-100754/result.json` |
| 通用性自检 | — | 电商订单 6/6、支付交易 5/5；审计违规 0；双域通过 | `logs/generality_report.json` |
| ci_gate | — | 3/4 PASS（单测 3196；生成审计 7105 行/违规 0；可判定率 79.8% total 396/todo 80）；全量通过率 FAIL（无 `runs/result.json`）；契约漂移 SKIP；FAIL | `data/eval/ci_gate_20261216.log`、`data/eval/ci_gate_full_attempt_20261216/result.json` |

## ③ 未达标项与风险（含待人工项）

1. **P0-1 drift 真实重跑仍失败**：新口径 `drift=0.4764 ≥ 0.30`。单测已证明同义改写为 0、断言值/状态改动与整点缺失会触发阈值；真实两轮模型生成的不同用例在断言要点上存在实质差异，故如实保留 FAIL，未调阈值、未删检查。剩余风险：若模型两轮产出断言差异持续高于 30%，漂移门禁在真实使用中仍会红色，需要后续评估模型稳定性或用户确认业务口径（不得由执行方擅改）。
2. **P1-1 ci_gate 未达 4/4**：全量通过率 FAIL，因内网平台 `http://172.16.41.212:8086/` 连接超时（curl exit 28），未生成 `runs/result.json`。未修改 `require_run`/阈值；等待可访问该业务环境时执行真实全量运行，再复跑 `scripts/ci_gate.py`。
3. **P1-2 待人工**：未用 PRD 元素 36 个、已处置 0、未处置 36 尚未下降；需人工按 `docs/guides/review_page_operation_20261216.md` 在 `/cases/review` 完成改/删/增→diff→冻结及三态处置，并归档冻结后 state/HTML。执行方未用脚本模拟冒充人工操作。
4. **金标基线冻结待用户**：`data/eval/gold/STATUS.md` 已追加本次实测，但 `baseline.json` 未改，候选 N=10 是否冻结仍由用户确认；当前盲区 G29 仅表示尺子判不住，不代表该 N 标合格。模型尺本次未运行。
5. **证据归档入库**：`data/*` 被仓库 `.gitignore` 忽略，报告中的归档路径为本次运行落盘路径，不在 git 提交内。

## ④ README / PROJECT_PROMPT 更新摘要

- `README.md`：在旧验收段与 2026-12-16 v1 补充标题标注“历史口径，2026-12-16 前 / 已被 v2 取代”；文末新增“2026-12-16 v2 口径：语义要点漂移（当前有效）”，通俗说明断言要点如何提取与 Jaccard 计算、`wording_variability` 仅观察、阈值不放宽、本次实测 0.4764 失败事实、两口径数字、证据与人工操作路径。
- `docs/PROJECT_PROMPT.md`：旧验收段标注“历史口径，2026-12-16 前”，v1 补充标题标注历史并指向 v2；文末新增 v2 节，列明漂移算法、真实两轮数字（126/152 用例、强覆盖 31/32、drift 0.4764 失败、契约漂移 0.0、未用 36/未处置 36）、全量单测/金标/ci_gate 证据路径、人工评审与未用元素三态处置方式。
