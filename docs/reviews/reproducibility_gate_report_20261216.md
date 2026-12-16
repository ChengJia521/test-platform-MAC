# 偶发失败根治与同 HEAD 可复现性门禁报告（2026-12-16）

## ① 预检结论

- 预检目录 `data/eval/flaky_hunt_20261216/precheck/`（含 `env.txt`、`collect_fallback.log`、`targeted_1..10.log`、`full_normal_1..2.log`、`full_fallback_1.log`）。
- 用框架 Python（pytest 8.1.1）跑临时脚本复现失败：`full_fallback_1.log` 为 `1 failed, 3213 passed, 2 skipped, 9 warnings`，唯一失败 `tests/test_ui_collect_counts.py::test_collect_counts_splits_cases_and_instances`（`{'total': 0, 'base': 0}`），对应 `collect_fallback.log` 中 pytest 从 `/` 向上加载 `/var/agentx/__init__.py` 的 `PermissionError`；换 `.venv`（pytest 9.2.0）同一测试通过。
- 预检还发现三类非确定性来源：selector 注册表校验告警文案含临时目录绝对路径、`registry_schema_selectors` 依赖字典迭代顺序、`smoke` 按钮排序缺少次级键；`core/ui` 的全局 `MAP_ROOT` 未按 root 隔离。
- 结论：根因是测试隔离与 pytest 根目录/confcutdir 选择错误造成的环境依赖，不是产品断言逻辑错误；修复落在共享层，未加 reruns/xfail、未删除任何检查。

## ② 逐项任务完成表

| 任务 | 状态 | 证据 |
|---|---|---|
| P0-1 flaky 根因修复 | 完成 | `bd744be`；`core/registry_schema_selectors.py`、`core/ui/{selector_registry,selector_map,selectors,smoke}.py`、`web/app2_ui_exec.py` |
| P0-2 同 HEAD 可复现性门禁 | 完成 | `c7ebbd0`、`c3ed53d`；`scripts/check_reproducible.py`；`tests/test_reproducibility_gate.py` |
| P0-2 反例/正例单测 | 完成 | 4 个单测：一致 PASS、计数不一致、告警不一致、失败名+traceback+退出 1 |
| P0-2 同 HEAD 连续 5 次全量 | 完成 | `data/eval/p0_repro_20261216/result.json`；5 次均 3230 passed / 0 failed / 2 skipped，退出 0，告警集合一致 |
| P1-1 ci_gate 契约漂移自动发现 | 完成 | `c1fb2cc`；`scripts/ci_gate_drift.py`；`tests/test_ci_gate_drift_autodiscover.py`；`ci_gate` 漂移维 PASS |
| P1-2 xlsx/归档/指纹防错配机器校验 | 完成 | `e997fb9`、`192b403`；`scripts/enum_ab_delivery.py`、`scripts/enum_ab_check.py`；`tests/test_enum_ab_delivery_archive.py`；真实 v7 归档实跑 True |
| min_passed 同步（只升） | 完成 | `afbb580`；`config/ci_gate.json` 3214→3230 |
| README / PROJECT_PROMPT v8 段 | 完成 | 本文档同一提交；v7 段已标历史口径 |
| 9 节交付报告 | 完成 | 本文件 |

## ③ 偶发失败专项

### 根因与修复位置

| 根因 | 修复 |
|---|---|
| pytest 8.1.1 对 `/tmp` 临时脚本执行时沿目录向上扫描并加载无权限的 `/var/agentx/__init__.py` | `web/app2_ui_exec.py` 的 pytest 参数：脚本位于仓库内时保留 `--rootdir=ROOT --confcutdir=ROOT`；脚本在仓库外或检测到 stray conftest 时使用 `--noconftest --rootdir=<脚本目录>`。未删除根 conftest 功能，未放宽断言。 |
| selector 注册表告警带 `tmp_path` 绝对路径，跨运行告警文案不同 | `core/ui/selector_registry.py` 告警路径改为相对路径（`selector_registry.py:70` 输出 `data/kb/...`） |
| 注册表条目校验依赖 dict/set 迭代顺序 | `core/registry_schema_selectors.py` 按稳定顺序遍历并生成告警 |
| 全局 `MAP_ROOT` 受测试执行顺序/工作目录影响 | `core/ui/selector_map.py`、`core/ui/selectors.py` 支持显式 `root` 隔离；selector 单测用独立 root，不污染全局 |
| 按钮排序同 rank 时无次级键 | `core/ui/smoke.py` 排序增加确定性次级键 |

### 证据

- 修复前：`data/eval/flaky_hunt_20261216/precheck/full_fallback_1.log`（1 failed，`/var/agentx`）；`collect_fallback.log`（`PermissionError`）；targeted 10 次中告警路径不一致（`precheck/targeted_*.log`）。
- 修复后：定向测试全绿；同一 HEAD 5 次全量均 3230 passed（见 ④）。

## ④ 可复现性门禁

- 实现：`scripts/check_reproducible.py`。
  - 默认 `--runs 3`，本轮实跑使用 `--runs 5`；可传 `--out DIR`、`--python`、`--target`、`--timeout`。
  - 每次执行 `pytest tests -q -p no:cacheprovider --junitxml=run_N.xml`，解析 passed/failed/skipped 与失败用例名/traceback；从 `warnings summary` 提取告警集合；比对计数与告警集合。
  - 任一轮退出码非 0、有失败、计数不一致或告警集合不一致 → `FAIL`，退出码 1，`result.json` 保留 `mismatches`、`failing_tests`、`errors` 与每轮日志路径；同时在 `result.json` 记录被验证的 `head`（git HEAD）。
- 单测：`tests/test_reproducibility_gate.py`（4 passed）：3 次一致 PASS、计数不一致 FAIL、告警文案不一致 FAIL、失败用例名与 Traceback 保存并退出 1。
- 实跑（最终 HEAD `cf3e43b`；`result.json.head` 同值）：`data/eval/p0_repro_20261216/result.json`。

| run | returncode | passed | failed | skipped | pytest warnings | 参与比对的去重告警记录 |
|---|---|---|---|---|---|---|
| 1 | 0 | 3230 | 0 | 2 | 10 | 6 |
| 2 | 0 | 3230 | 0 | 2 | 10 | 6 |
| 3 | 0 | 3230 | 0 | 2 | 10 | 6 |
| 4 | 0 | 3230 | 0 | 2 | 10 | 6 |
| 5 | 0 | 3230 | 0 | 2 | 10 | 6 |

> 注：pytest 输出 10 条 warning occurrence，但按 warnings summary 去重后为 6 条记录（同一告警被多个测试复用）；门禁比较的是去重后的告警集合（每次相同），不是 occurrence 数。

结果：`status=PASS`，`mismatches=[]`，`failing_tests=[]`，`errors=[]`，`EXIT:0`（`data/eval/p0_repro_20261216.log`）。

## ⑤ 七条不变量逐条实测

| # | 不变量 | 结果 | 证据 |
|---|---|---|---|
| 1 | 指标集≡交付集（最终 xlsx 行数=指标用例数） | 是（v7 已达成，未回退） | v7 归档 `data/eval/gen_upgrade/enum_ab_v7/summary.json`：`delivered_case_count_consistent=true`，r1 150 / r2 197；相关代码未改，v8 全量测试含 `test_enum_ab_metrics.py` |
| 2 | 交付覆盖全部有效点（有效点缺失=0） | 是（v7 已达成，未回退） | 同上：`effective_points_missing=[]`；`effective_points_missing_zero=true` |
| 3 | 项目根单源+契约指纹唯一 | 是（v7 已达成，未回退） | v7 归档 `project_roots_consistent=true`，`contract_fingerprint=0b0abb9c...b2651e5`；v8 `ci_gate` 契约漂移维按指纹匹配通过 |
| 4 | 交付零不可溯源 | 是（v7 已达成，未回退） | v7 归档 `traceability` r1 138/12/0、r2 185/12/0（有效 TP/专项补充/不可溯源） |
| 5 | 占位点不渲染/不落库/不计 missing/不进分母 | 是（v7 已达成，未回退） | v7 归档 `effective_points_missing=[]`、`missing_points=[]`（TP-26 不计）；`tests/test_review_render.py`、`tests/test_review_gate.py`、`tests/test_enum_ab_metrics.py` 回归通过 |
| 6 | 补渲染走 `write_cases` 漏斗落库 | 是（v7 已达成，未回退） | `scripts/enum_ab_delivery.py` 复用 `append_via_funnel`；v7 归档 r1 首轮缺 TP-25 自动补渲染 5 条后缺失归零；`test_enum_ab_metrics.py` 回归通过 |
| 7 | 同一提交多次运行 passed/failed/skipped 与告警集合完全一致 | 是 | `data/eval/p0_repro_20261216/result.json`：5 次均 3230/0/2、退出 0、6 条去重告警记录一致 |

## ⑥ ci_gate 全维结果与 min_passed

- 日志：`data/eval/v8_ci_gate_final_20261216.log`（最终验收执行结果以此日志为准）。
- `config/ci_gate.json::min_passed`：3214 → 3230（只升不降，提交 `afbb580`）。
- 全量单测：`3230 passed / 0 failed / 2 skipped`，退出 0。

| 维度 | 结果 | 阈值 | 证据/说明 |
|---|---|---|---|
| 单测 | PASS | ≥3230 条全绿 | `ci_gate` 实跑 3230 passed / 0 failed |
| 生成审计 | PASS | 违规 ≤0 | 7105 行 / 违规 0 |
| 可判定率 | PASS | ≥70.0% | 79.8%（total 396 / todo 80；按用例口径 TODO 86/118） |
| 全量通过率 | FAIL | ≥75.0% | `runs/` 下没有 `result.json`，`require_run=true` 未改 |
| 契约漂移 | PASS | 漂移接口 ≤0 | 自动发现最新 enum 归档，指纹 `0b0abb9c274b` 与 live frozen 对比一致，0 个测试点漂移 |

- 通用性：`data/eval/v8_verify_generality_final_20261216.log`：电商订单 6/6、支付交易 5/5，审计违规 0，两个域均通过。
- 干净 worktree：`data/eval/v8_worktree_verify_20261216.log`：在临时 worktree（HEAD `cf3e43b`，路径以 `test-platform` 结尾；仅合并运行时 `config`、`data`，跟踪文件为干净检出）执行全量 pytest 3230 passed / 2 skipped，`ci_gate` 单测维 PASS（整体 4/5，同主仓）；验证后 worktree 已移除。
- 交付归档校验：`data/eval/v8_archive_check_20261216.txt`：真实 v7 归档 `rounds.file` 两 xlsx 行数 150/197、文件 SHA-256 前缀 `83d2b22533030817` / `5d089a21e0c76400`、`contract_fingerprint=0b0abb9c...b2651e5`，`archive_delivery_check(..., state_root)=True`（历史 v7 归档未带 stamp 字段，实跑时在内存按现行规则 stamp 后校验，不改归档文件）。

## ⑦ 未达标与风险

### 待环境

- `ci_gate` 全量通过率 FAIL：缺 `data/eval/.../runs/result.json`，`require_run=true` 与 75% 阈值均未改。
- 解除条件：内网环境完成一次覆盖率达标的真实全量运行并产出 `runs/result.json`，再跑 `scripts/ci_gate.py`。

### 待人工

- `/cases/review` 真实人工改/删/增评审，以及 v7 未用 PRD 元素 36/107、未处置 36 的三态处置，仍待人工完成。
- 解除条件：按 `docs/guides/review_page_operation_20261216.md` 人工完成任务并保存；未用脚本或模拟评审冒充。

### 待用户

- gold 候选 N=10 基线是否冻结待用户决定；`baseline.json` 未改。
- 解除条件：用户确认后按流程冻结并复跑金标。

### 残余风险

- 可复现性门禁比较 warn 去重集合而非 occurrence 数（pytest 输出 10、去重 6）；若同一告警重复次数发生漂移而集合不变，门禁不会报出。解除条件：如需要 occurrence 级稳定，给 pytest 增加 `-W always` 并扩展解析/比对字段。
- 历史 enum 归档（v7 及以前）没有 `rounds.file` stamp/hash 字段；新校验在真实 v7 归档上通过内存 stamp 验证，下一次真实 enum 运行起才会自然落盘 `contract_fingerprint`/`file_sha256`。解除条件：下一次默认 25 点真实两轮运行后确认归档字段落地。
- `ci_gate` 契约漂移自动发现依赖 enum 归档目录命名（`data/eval/*/enum_ab*`）及 `summary.json`/`points_frozen.json` 同时存在；多归档同 mtime 时按设计保持 SKIP 并给出原因，不会误报 PASS。解除条件：出现歧义时显式传 `--contract`。

## ⑧ 文档更新、提交与状态

- 文档：`README.md`、`docs/PROJECT_PROMPT.md` 末尾新增 v8 口径段，并将 v7 段标为“历史口径，已被 v8 取代”。
- 提交（按功能拆分）：
  - `bd744be` 修 flaky 根因：selector 告警/排序确定性、按 root 隔离与 pytest 8.1 无根 conftest 污染
  - `c7ebbd0` 新增可复现性门禁脚本与单测
  - `c3ed53d` result.json 记录被验证的 git HEAD
  - `c1fb2cc` ci_gate 契约漂移自动发现最近 enum 归档契约与指纹，歧义保持 SKIP
  - `e997fb9` 交付归档一一对应机器校验
  - `afbb580` min_passed 3214→3230（只升）
  - `192b403` 交付归档校验根改用项目根（xlsx 落盘位置）
  - 本报告与 README/PROJECT_PROMPT 文档提交（紧随其上）
- 未暂存/未提交：工作区原有 `docs/review-prompt-*.md` 等无关删除、`output/` 未跟踪文件；`data/eval/` 归档按约定不入库。
- 状态：本轮任务目标已收口；内网运行、人工评审、gold 冻结三项继续挂起。

## ⑨ 失败与未验证如实报告

- 预检阶段曾复现失败（pytest 8.1.1 的 `test_ui_collect_counts`），不是“从未失败”；该失败已定位并修复，修复后 5 次全量均 0 failed。
- `ci_gate` 全维未全绿（4/5）：全量通过率维因环境缺 `runs/result.json` FAIL，`require_run` 与阈值未放宽。
- 未在真实模型两轮重跑 enum 枚举（本轮任务不涉及模型链/指标口径），v7 的归档数字仅用于核验七条不变量未回退；v8 新增归档校验在真实 v7 xlsx 上以内存 stamp 实跑，未改写历史归档。
- worktree 复验的完整日志见 `data/eval/v8_worktree_verify_20261216.log`，记录 HEAD `cf3e43b` 与 3230 passed / 2 skipped。
