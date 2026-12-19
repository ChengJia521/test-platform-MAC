# 2026-12-19 批次落地与全局 Agent 环境同步汇总

> 用户拍板目标：按 Batch 0 → 3 + 全局同步依次落地，每步汇报修改文件、提交哈希、真实退出码。
> 分支：`mac-dev`（相对 `origin/mac-dev` ahead 348，均为本地提交未推送）。

## 一、提交记录（全部 `commit exit=0`）

| 批次 | 提交哈希 | 修改文件 | 内容 |
|---|---|---|---|
| 文档治理（执行前已在 HEAD） | `6e2005b` | `ARCHITECTURE.md`（新建 179 行）、`SESSION_STATE.md`（762→71 行）、`docs/ARCHIVE-SESSION-STATE-20261219.md`（762 行全文）、`tests/test_file_size_budget.py` | 长期条款提炼入 ARCHITECTURE；历史全文归档；体量硬上限 400→550（400 保留为软警报） |
| Batch 0（执行前已在 HEAD） | `2c43384` | 21 个 `docs/review-prompt-*.md` 删除（3102 行） | 已废弃的一次性评审提示词 |
| Batch 2 | `1e18f1e` | `skills/reviewer-gate/SKILL.md`（新建）、`AGENTS.md`、`CLAUDE.md`（新建，仅 `@AGENTS.md`） | 三文件 `[approved]` 原子提交：新增 reviewer-gate 评审闸；AGENTS 改动预算两档（日常 2 文件 / 契约档 `[approved:<plan-id>]`）、路由表新增 reviewer-gate、体量口径；技能全文模型中性 |
| 计划文档去模型名 | `53e9eec` | `docs/superpowers/plans/2026-12-16-functional-case-quality.md` | DeepSeek-V4.1-flash-1214 → 执行 Agent（2 处），不改约束 |
| Batch 3a | `954ba85` | `scripts/ci_gate.py`（300→310 行）、`tests/test_ci_gate.py`（+2 测试） | 新增 `--mode offline`：仅全量通过率维标 `SKIPPED (offline)`，其余维照常判；`config/ci_gate.json` 零改动 |
| Batch 3b | `0d5c169` | `scripts/setup_agent_env.py`（148→224 行） | 主目录固定 `~/.dsh/skills`；`--all` 为已存在客户端目录建软链，跳过同名独立技能，内容一致跳过，旧软链冲突则替换；`--dest` 仅单目录 |
| 收尾 1 | `05ee7ad` | `.githooks/commit-msg` | 正则改为 `\[(approved(:[A-Za-z0-9._-]+)?|bulk|scope-ok)\]`，放行 `[approved]` 与 `[approved:<plan-id>]`；临时仓库实测 3 文件无标记 rc=1、带 `[approved:test-plan]` rc=0 |
| 收尾 2 | `83c2b2a` | 12 个 `docs/reviews/*.md` 删除 | `[approved]` 一次提交清理 |

## 二、Batch 0 遗留：12 个 `docs/reviews/` 删除（已由 `83c2b2a` 提交清理）

工作区中仍为 ` D`（已从磁盘删除、未暂存提交）：

1. `docs/reviews/enum_review_gate_fix_report_v2_20261216.md`
2. `docs/reviews/enum_review_gate_fix_report_v3_20261216.md`
3. `docs/reviews/enum_review_gate_report_20261216.md`
4. `docs/reviews/gen_upgrade_20261214_五阶段收口报告.md`
5. `docs/reviews/gen_upgrade_20261214_评审包.md`
6. `docs/reviews/gen_upgrade_20261214_评审返工说明.md`
7. `docs/reviews/gen_upgrade_20261214_评审返工说明_第二轮.md`
8. `docs/reviews/gen_upgrade_20261214_评审返工说明_第三轮.md`
9. `docs/reviews/gen_upgrade_20261214_评审返工说明_第四轮.md`
10. `docs/reviews/gen_upgrade_20261214_评审返工说明_第五轮.md`
11. `docs/reviews/gen_upgrade_20261215_PRD审计返工报告.md`
12. `docs/reviews/gen_upgrade_20261215_六步收口报告.md`

## 三、全局同步（用户主目录，不在 git 内）

- 备份：`~/.codex/AGENTS.md.bak-20261219`、`~/.dsh/AGENTS.md.bak-20261219`（`cmp` 校验与原文件一致）。
- `~/.dsh/AGENTS.md`：46 → 59 行，标题改为「对本机所有 Agent 会话生效」，新增「双角色协作（评审 / 执行，角色与具体模型无关）」小节（评审职责/执行职责/五步流程/验收标准），模型名全部中性化。
- `~/.codex/AGENTS.md` → 软链指向 `~/.dsh/AGENTS.md`（`readlink` 已核实）。
- `~/.claude/CLAUDE.md` 不存在，未创建。
- 技能分发：13 个仓库技能进入 `~/.dsh/skills`（8 个已有且内容一致跳过，5 个新装：case-verdict-judging、mattpocock-essentials、playwright-script-from-cases、reviewer-gate、stepwise-ui-flow）；并软链到 `~/.codex/skills`、`~/.claude/skills`、`~/.agents/skills`、`~/.workbuddy/skills` 四个已存在目录，各 13 个软链。原有独立技能（ego-browser、deep-research、hindsight-coding-agent、ponytail*、totorosir-workbuddy-score 等）未动。
- 自检：`.venv/bin/python scripts/setup_agent_env.py --all --check` → 「结果：全部就位」，exit 0。

## 四、验证结果（真实退出码）

| 命令 | 结果 | 退出码 |
|---|---|---|
| `.venv/bin/python -m pytest tests -q -p no:randomly` | `3305 passed, 2 skipped, 10 warnings in 39.97s` | 0 |
| `.venv/bin/python scripts/verify_generality.py` | 电商订单 6/6、支付交易 5/5（100%），审计违规 0，命中 3，TODO 0；报告 `logs/generality_report.json` | 0 |
| `.venv/bin/python scripts/ci_gate.py --mode offline` | `[1/5]` 单测 PASS 3305/0；`[2/5]` 生成审计 PASS 7105 行/违规 0；`[3/5]` 可判定率 PASS 79.8%；`[4/5]` 全量通过率 SKIP `SKIPPED (offline)`；`[5/5]` 契约漂移 SKIP 无归档契约；`RESULT: PASS (3/3)` | 0 |

注：系统 `python3`（无 openpyxl）跑 `ci_gate.py` 会在 `core/agents/case_agent/spec_io.py:15` 报 `ModuleNotFoundError: No module named 'openpyxl'`，必须用 `.venv/bin/python`。

## 五、最终 `git status -sb`

```
## mac-dev...origin/mac-dev [ahead 351]
?? output/
```

## 六、收尾核查（2026-12-19 22:45）

- 基线：`.venv/bin/python -m pytest tests -q -p no:randomly` → `3305 passed, 2 skipped, 10 warnings in 40.60s`，exit 0。
- `~/.claude/CLAUDE.md` → 软链 `~/.dsh/AGENTS.md`（`readlink` + `cmp` 核实一致）。
- `output/`（未跟踪，180K，未删）：`output/architecture_review_20261215_0930/`（stage1 草稿 `final_draft.md`/`draft_review.md`、`working/render_review_html.py`、stage2 评审材料 HTML、stage3 docx、`.DS_Store`）与 `output/delivery_sheet_slim_20261215/B_full-slim.xlsx`，均为 2026-12-15 生成的一次性评审/交付产物；未被 `.gitignore` 忽略。建议加入 `.gitignore`（如 `output/`），待用户确认后执行。
- 新会话首句中的遗留项已清空；下一步可改为：读本文件与 `ARCHITECTURE.md`，确认是否把 `output/` 写入 `.gitignore`。

## 七、新会话首句（可直接复制）

```
读 test-platform/docs/collab/SUMMARY-20261219-BATCHES-AND-AGENTS-SYNC.md 与 test-platform/ARCHITECTURE.md；先只做一件事：确认是否把未跟踪的 output/ 加入 .gitignore；已完成的历史提交（含 05ee7ad、83c2b2a）不要重做，改动前先跑 .venv/bin/python -m pytest tests -q -p no:randomly 验证基线。
```
