# 生成升级 2026-12-14 五阶段收口报告

> 对照任务书逐阶段交付；每个数字都能在 `data/eval/gen_upgrade/` 或提交里复核。阈值与判定未动。

## 阶段表（改动 / 验证 / 回滚点）

| 阶段 | 关键改动 | 验证数字与归档路径 | 回滚点 |
|---|---|---|---|
| 0 基线 | 只跑不改，记录既有基线 | 评审包 `docs/reviews/gen_upgrade_20261214_评审包.md`；基线归档 `data/eval/gen_upgrade/baseline/` | 无代码改动 |
| 1 流式+计量台账 | SSE 累积；`需求追溯映射` 页（用例号↔REQ）；`rule_ledger` 规则真覆盖核验；流式解除长输出 504 | 长输出不再 504（`scripts/analyze_latency.py` 实测）；提交 `0e80d25` | `git revert 0e80d25` |
| 2 路径/上下文一致性 | `project_config.project_dir` 统一读 `TEST_PLATFORM_PROJECTS_DIR`；`ensure_outline` 按批次 scope 并集重算 TP；LLM 链参数 B/C/D 对照 | 同章节 A/B 4 轮 TP 恒 27（`data/eval/gen_upgrade/ab2/`）；报告 `docs/reviews/gen_upgrade_20261214_AB2_模型链.md`；提交 `336d86f` | `git revert 336d86f` |
| 3 KB/RAG + T-xx 闭环 | `lesson_inject.kb_recall` 强制注入并写明零命中原因；`txx_close.py`/`web/txx_views.py` 答复补用例（默认 dry-run、带 req_id 走漏斗） | `tests/test_stage3_txx_kb.py` 4 passed；报告 `docs/reviews/gen_upgrade_20261214_评审返工说明_第五轮.md` 相关段；提交 `a70c3b1` | `git revert a70c3b1` |
| 4 金标+有效性+大纲 | `case_validity` V13（前置条数 vs 预期绝对数）、V14（无权限/未授权却预期放行）；金标 G30/G31（Y21+N10）；`test_outline` 按表行/段落前缀抽取 | `scripts/gold_regression.py`：Y 21/21=100%、N 9/10；`data/eval/gold/gold_cases.json`、`data/eval/gold/STATUS.md`（G30/G31 待审）；4.2.1~4.2.10 共 86 TP；提交 `7040cc9` | `git revert 7040cc9` |
| 5 Web 拆分 | `web/app2.py` 4425→371 行；拆 19 个职责模块（均 ≤400）；门面导出 + `_mp` 动态代理保 monkeypatch；`PROJECT_PROMPT` 修补栈冻结 | `wc -l web/app2*.py`：app2.py 371、各模块 117~365；pytest `3033 passed / 2 skipped / 0 failed`；提交 `31dfda1` | `git revert 31dfda1`（拆分前备份 `/tmp/app2_before_split.py`） |

## 最终门禁（2026-12-14 收尾）

- `env -u PYTHONPATH .venv/bin/python -m pytest tests -q -p no:randomly` → **3033 passed, 2 skipped**（0 failed）。
- `env -u PYTHONPATH .venv/bin/python scripts/verify_generality.py` → 电商订单 **6/6**、支付交易 **5/5**，审计违规 **0**，命中 3。
- `env -u PYTHONPATH .venv/bin/python scripts/gold_regression.py` → 规则尺 **Y 21/21 = 100%**、**N 9/10**，未退化。
- 模型链最终口径：`opencode_go:deepseek-v4.1-flash`，关思考 + `unit_char_limit=4500` + `max_tokens=16000` + 流式；TP 逐点展开默认关（`ab2/rD0v2` 复测 2/6、3/6 低于 A 的 4/6、2/6）→ 不写回 `config/models.json`。
- 最终验收归档：`data/eval/gen_upgrade/final/r1|r2`（同章节 4.2.1~4.2.10，`TESTPLATFORM_PROJECTS_DIR=data/eval/gen_upgrade/ab2/eval_projects`，`A_now_stream` 各自连跑一次，取两次记录）；`data/eval/gen_upgrade/final/r1/report.md`、`r2/report.md`。

## 待用户决策 / 不做项

1. **金标冻结**：`data/eval/gold/gold_cases.json` 新增 G30/G31 待用户确认后重新 `--record`；现值 Y 21/21、N 9/10 未改基线。
2. **`review_model` 接线**：模型尺口径修正后 `opencode_go:deepseek-v4.1-flash` 13/21，未达接线门槛（≥15/21），暂不接入。
3. **多模态评估**：仅整理材料，未接入生成/判定链路。
4. **不做**：真机 UI 侦察、`ci_gate` 第 4 维全量、模型随机波动逐条追责、C 组 TP 27/10 漂移按批合并（原因记录在 `ab2` 报告，需另开任务）。
5. **维护项**：`SESSION_STATE.md` 731 行超 150 约定，压平需用户确认清单后执行。

## 回滚说明

- 各阶段独立提交（`0e80d25`/`336d86f`/`a70c3b1`/`7040cc9`/`31dfda1`），单阶段可 `git revert <hash>`；
- 阶段5 拆分不改任何 URL/函数入口（`web.app2` 门面与 `server2.py` 路由不变），回滚提交即可恢复 4425 行原文件；
- 所有数据归档（`data/eval/gen_upgrade/`、`data/eval/gold/`）不参与 git 回滚，随时可复核。
