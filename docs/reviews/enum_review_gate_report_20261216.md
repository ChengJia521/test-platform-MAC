# 确定性场景枚举 + 测试点人工评审门 · 实施报告（2026-12-16）

## 一、结论

**达标。** 确定性场景枚举、测试点人工评审门、模型逐点渲染、断言防回声、PRD 元素双向追溯均已落地；4.2 章节两轮真实模型渲染验收全部通过，全量 `pytest` 0 failed，gold 无退化，mac-dev 独立提交。

## 二、交付物

| 交付 | 路径 | 说明 |
|---|---|---|
| 确定性场景枚举器 | `core/generator/scenario_enum.py` + `scenario_parse.py` | 权限矩阵角色×操作正/负、边界 min-1/min/max/max+1、状态机合法+非法、跨章节旅程主/分支、BR 决策表；每场景带稳定 ID `SCN-<dim>-<hash>`、PRD 元素 ID 与出处 |
| 测试点人工评审门 | `core/generator/review_gate.py` + `review_build.py` + `review_trace.py` | 场景折叠为 ≤25 个测试点；改/删/增、前后 diff、冻结生成契约；人工修改回流 `golden_cases`；双向追溯与未用元素清单 |
| 模型逐点渲染 | `core/generator/review_render.py` | 冻结测试点 → 既有模型链 `case_generator.generate` 逐点渲染，缺失/无效点逐点点名，统一走 `write_cases` 漏斗；校验角色级前置、编号步骤、可观测预期、无回声 |
| 防回声断言 | `core/generator/rule_ledger.py::observable_expected` | 仅复述规则关键词/「必须包含XX」判 weak/无效，避免假强覆盖 |
| CLI / 页面 | `scripts/review_testpoints.py`、`web/review_views.py` + `/cases/review` | 测试点改/删/增、diff、冻结、追溯与「未用 PRD 元素清单」 |
| 自检页追溯行 | `core/agents/case_agent/sheets_selfcheck.py` | 输出 PRD 元素/已用/未用及未用清单 |
| 验收脚本与归档 | `scripts/enum_ab_check.py`、`data/eval/gen_upgrade/enum_ab/` | 同章节两轮真实模型渲染归档：scenarios/points/contract/r1/r2（cases、coverage、render）、trace、page.html、summary、report |
| 单测 | `tests/test_review_gate.py`、`tests/test_review_render.py` | 枚举维度与稳定 ID、边界解析、评审编辑、冻结契约、渲染校验、缺失点名、防回声 |
| 文档同步 | `README.md`、`docs/PROJECT_PROMPT.md` | 写入「LLM 抽规则 + 算法枚举场景 + 测试点人工评审」范式 |

## 三、4.2 章节验收结果（真实模型两轮）

| 验收项 | 目标 | 实测 | 结果 |
|---|---|---|---|
| 权限场景 | ≥6，正/反 + 多角色 | 18 个：正向 8、负向 10，3 角色 | 通过 |
| 多选 / 永久场景 | 出现 | 多选 3、永久 7 | 通过 |
| 状态迁移 | 合法+非法 | 合法 5、非法 8 | 通过 |
| 旅程路径 | ≥主流程全路径 | 主路径 1 条覆盖 11 步 + 分支 13 条 | 通过 |
| 测试点数量（草稿→冻结） | 紧凑 ≤25 | 24 → 25（评审改 1 增 1） | 通过 |
| 两轮模型渲染 | 每点≥1用例 | 120 / 119 条，missing_points 均空，模型 `opencode_go:deepseek-v4.1-flash` | 通过 |
| 两轮强覆盖（防回声断言计） | ≥24/36 | 30/36、31/36 | 通过 |
| 冻结后场景漂移 | <30% | 0.0%（测试点-维度场景签名；契约漂移 0.0%） | 通过 |
| 评审前后可 diff | 可 diff | added=1 / removed=0 / changed=1 / unchanged=23 | 通过 |
| 未用 PRD 元素清单 | 在页面 | 36/107 未用，page.html 含清单 | 通过 |
| 通用性（禁业务词） | 0 违规 | 双域审计 0 违规 | 通过 |
| gold 回归 | 不退化 | Y 21/21，N 判住 9/10，未退化 | 通过 |
| 全量 pytest | 0 failed | 3179 passed / 2 skipped / 0 failed | 通过 |
| mac-dev 独立 commit | 完成 | 本任务独立提交 | 通过 |

> 口径：两轮渲染走 `review_render.render_and_write` → 既有模型链 `case_generator.generate` → `write_cases` 漏斗；强覆盖按 `rule_ledger.link_atomic` + `observable_expected` 防回声校验计。归档见 `data/eval/gen_upgrade/enum_ab/{summary.json,report.md,r1/,r2/}`。

## 四、红线核对

- 模型链未改：未动 `config/models.json` 与 `case_generator` 链配置；仅复用既有 `generate`。
- 不臆造：场景与测试点均从 PRD 章节/表格/规则/流程解析；渲染提示要求需求原文未给出的值写【待确认】。
- 阈值未放松：强覆盖阈值 ≥24/36 不变，新增防回声校验更严格。
- 通用禁业务词：共享层无新增业务词表（`test_no_new_hardcoded_vocab` 通过）。
- 数字出自持久归档：全部数字见 `data/eval/gen_upgrade/enum_ab/summary.json`、`report.md`、`r1|r2/render.json`。

## 五、未达标项

无。遗留观察：r1 有 1 条模型输出因「预期未写出可观察结果」被判无效并由同测试点其他有效用例覆盖，未静默计入；两轮 xlsx 同日路径后一次覆盖前一次，逐轮证据以 `r1/cases.json`、`r2/cases.json` 为准。
