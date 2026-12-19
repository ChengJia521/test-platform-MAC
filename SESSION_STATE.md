2026-12-19 会话恢复指南（SESSION_STATE · 已压平）

> **用途**：DSH 会话过长后开新会话，读本文件即可恢复上下文。
> **给新会话的第一句话**：`读 test-platform/SESSION_STATE.md，继续开发`
>
> 📎 **配套文档**：
> - `ARCHITECTURE.md` —— 长期架构、核心不变量（42 条踩坑结论）、文件速查、用户偏好（由本文件原「一～十」提炼并入，长期维护）。
> - `docs/ARCHIVE-SESSION-STATE-20261219.md` —— 本次压平前本文件 762 行**全文**（零删改，2026-12-19 之前所有历史段与原文）。
> - `docs/ARCHIVE-SESSION-STATE-20261203.md` —— 更早归档（2026-11-15～12-03 完结段）。
> - `docs/PROJECT_PROMPT.md`、`docs/HANDOFF_20261018.md`、`docs/collab/HANDOFF-20261117-PIPELINE.md`（需要更完整上下文时再读）。

> ⚠️ **本文只写「现在是什么状态」，不写历史流水账。** 长期不变量已迁入 `ARCHITECTURE.md` §4；任何仍可能再次踩的约束只在那里维护，不在本文件重复。

---

## 一、项目一句话

**测试可视化平台**（Python，单人本地使用，macOS；工作目录即唯一 git 仓库）。被测项目：物流车船轨迹可视化查询（中数联冷链平台）。
核心链路：上传 PRD → AI 生成用例（按用户模板）→ 人工审核（P0/P1 必审）→ 生成 Playwright/requests 脚本 → 执行 → Allure 报告 → 按用户模板导出 Word/Markdown。
关键决策（语言/形态、模型链、关思考写法、评审模型、覆盖驱动、性能与禅道占位、编码规范）见 `ARCHITECTURE.md` §1。

## 二、怎么跑起来（改代码前先对基线）

```bash
./start.sh          # 等价 .venv/bin/python start.py 8932；访问 http://127.0.0.1:8932/
env -u PYTHONPATH .venv/bin/python -m pytest tests/ -q -p no:randomly   # 全量基线
.venv/bin/python scripts/verify_generality.py                          # 双域 6/6、5/5，违规 0
```

- `config/ci_gate.json` 的 `min_passed` 必须等于实测通过数——防「测试被删掉还显示绿」的唯一抓手。
- 解释器只有一个：`.venv` Python 3.11.17（误用系统 3.15 会在 `web/app2.py` 顶层 `import openpyxl` 报 `ModuleNotFoundError`，是解释器错不是代码错）。
- `start.sh` 需要可执行位；`start.py` 三件事（`.venv` 优先、`.env` 进环境变量、`PYTEST_PY` + localhost 进 `NO_PROXY`）见 `ARCHITECTURE.md` §2。
- 提交闸门 `.githooks/commit-msg`、换机器/换 Agent 的 `python3 scripts/setup_agent_env.py --all` 与 `--check` 见 `AGENTS.md` §0.2/§0.4。

## 三、当前状态（最新在上；更早全文在归档）

- **2026-12-19 双 Agent 治理底座 + 文档压平**：新增 `skills/reviewer-gate/`（评审 Agent 证据式评审）；`AGENTS.md` 增补评审路由、跨 Agent 交接、只读评审不写仓库；`CLAUDE.md` 指向 `AGENTS.md`；`scripts/setup_agent_env.py` 支持 `--all` 分发全部仓库技能到本机各客户端；`~/.dsh/AGENTS.md` 合并通用协作条款；`~/.codex/AGENTS.md` 备份后软链到 `~/.dsh/AGENTS.md`；`scripts/ci_gate.py` 新增 `--mode offline`；本文件压平（762 → ≤150 行，全文归档）；`tests/test_file_size_budget.py` 硬上限 400 → 550（400 保留为软警报）。
- **2026-12-16 确定性场景枚举 + 测试点人工评审门**（提交 `4090f4c`、`d6cf2a5`、`ca9a41d`）：场景枚举 `core/generator/scenario_enum.py` + `scenario_parse.py`；评审门 `review_gate.py` + `review_build.py` + `review_trace.py`；模型逐点渲染 `review_render.py`；防回声 `rule_ledger.observable_expected`；CLI/页面 `/cases/review`、自检页追溯行。验收归档 `data/eval/gen_upgrade/enum_ab/`：133 场景、25 测试点、两轮真实模型渲染 120/119 条、防回声强覆盖 30/31 与 36、场景漂移 0%、未用元素 36/107 在页。门禁：全量 pytest 3179 passed / 2 skipped / 0 failed；gold_regression 未退化；verify_generality 双域通过。
- **2026-12-15 PRD ground-truth 审计返工**（提交 `0dc3898`、`92e4f0e`、`e725150`、`680af3b`、`03ac0cf`、`a589e9f`、`18bac12`、`602d981`、`cf1fe02`、`e2ecf60`、`5e95611`、`cbc684b`、`87c05e2`、`f0dc37f`、`67dd402`、`d3dc2ff`）：权限硬门、环境分层（`pre_fill` 只写权限要求，账号可用性交独立「执行就绪」sheet `exec_blocked.readiness`）、审计防假绿、规则契约（冻结 36 条原子规则；`TESTPLATFORM_CONTRACT_AB` 默认开）、`rule_ledger.link_atomic` 四档；final2/final3 均 reject。逐条见归档。
- **2026-12-14 生成升级 / AB2 A/B / 第二轮 / 第三轮 / 阶段 0~3**：见归档（含各轮验收数字与未达标项）。
- **2026-12-04 及更早**：全部完结段与「近期已完结」索引见归档。

## 四、已知待修（当前有效）

| 事项 | 状态 |
|---|---|
| 接口执行引擎 `view_api_exec` | 已接入：生成 requests 脚本 → `_run_pytest` → Allure 报告 |
| UI 侦察 + selector 映射 | 已可用（`/ui/recon`、`/cases/env`）；**真机采集卡在无可访问被测环境** |
| 测试报告深化 | 概述+执行环境+失败明细+覆盖度全自动（`deepening.py`）；版本/人员无数据源，留空 |
| 接禅道/Jira | 占位按钮 |
| 用例库 web 入口 | 未做（CLI 够用，要页面再说） |

## 五、待办

| # | 事项 | 卡在什么 |
|---|---|---|
| 0 | **UI / 接口自动化「参考技能包再超越」**（用户 2026-11-02 明确）：以 `requirement-test-workbench` + `testcase-generator` 为下限，两块都要做出它没有的（真机回归/断言证据链/可判定率/门禁）。先只打磨用例生成 | 用例生成这一环尚未收口 |
| — | **长期项（已挂 15 天，2026-11-02 起未动）**：`0` 参考技能包、接口脚本请求体/断言深化（需真实接口文档+可访问环境）、接禅道/Jira（等平台稳定） | 三项都等外部条件，不是本机可推进的事 |
| 1 | 待确认分诊后的三方答复（产品 48 / 执行 193 / 平台 160） | 需人工/真机，`--apply` 只是打标签 |
| 2 | 模块对齐剩下 10 个模块 | 真没写进 PRD，需补章节树或在 `data/kb/prd_baseline_chapters/` 补页面级小节 |
| 3 | **`ci_gate` 第 2 维 zero-assert 26 条**（`core/ui/step_guard.py:9`：整条用例无可判定断言） | 真代码缺陷；要改先看这 26 条是哪类用例、`script_generator.py:112` 那段取舍要不要翻 |
| 4 | **`ci_gate` 第 4 维通过率 10.7%**（读商用大数据 `20261103-165145` 旧 run） | 不是代码坏，是没新数据：重跑商用大数据（便宜）或跑冷链全量 503 块（真开销，未跑） |
| 5 | 待确认里「长度上限」37 条 | 代码已能吐 `长度≤N`，但 `data/` 的 262 稿是旧产物，要**重跑一代稿**才会消失 |
| 6 | 工作区 12 个 `docs/reviews/*.md` 删除待用户单独确认（Batch 0 第 1 点） | 非临时文档（历史验收报告），等用户拍板 |

## 六、指针

- 长期架构 / 核心不变量 / 文件速查 / 已完成能力索引 / 用户偏好 / 恢复后第一个动作：**`ARCHITECTURE.md`**。
- 本文件压平前全文（2026-12-19 之前全部历史）：**`docs/ARCHIVE-SESSION-STATE-20261219.md`**。
- 更早归档：`docs/ARCHIVE-SESSION-STATE-20261203.md`。
- 开发协作协议：仓库 `AGENTS.md`（目标守恒/改动预算/路由表/提交闸门/ponytail）；跨项目：`~/.dsh/AGENTS.md`。
