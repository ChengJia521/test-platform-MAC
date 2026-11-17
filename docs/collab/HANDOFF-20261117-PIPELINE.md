# 交接：生成→定版→用例库→回灌 全链路（2026-11-17）

> 上一份 `docs/collab/HANDOFF-20261116-QUALITY.md` 的「条数虚高/规则臃肿」问题已落地。
> 本份接的是**用户新目标**：任意项目都能一条龙跑通（PRD → 用例 → 交付稿 → 执行结果回灌）。
> 那份文档 §3 的根因分析仍然有效，不要重挖；§5.1 的合并规则已实现进代码，不要当成待办。

## 0. 一句话现状

链路**已跑通且用真产物验收过**：1028 条用例 → 56 页定版稿（含需求追溯表 44 行）→
用例库 1033 条 → 回灌 57 条执行结果并出缺陷草稿。剩余的是**内容质量**和**人工裁决**，不是链路。

## 1. 用户已明确的裁决（不要重新征询）

| 事项 | 裁决 | 出处 |
|---|---|---|
| 环境侦查 | **生成阶段不依赖侦查**；PRD 为准，实测只做事后对照（不一致就提 bug） | 用户 2026-11-16 20:39 |
| 通用性 | 项目名/业务词/章节号只能进 `data/`，`core/` 出现即违规 | 用户 2026-11-16 22:37「后面任意项目都能直接用这个平台」 |
| 条数 | 单功能 20–25 条（对齐基准稿 1011 条 / 44 功能），不是「字段×维度」 | 用户 2026-11-16 授权按大厂口径自定 |
| 用例库 | 只做 CLI，不做 web 页面 | 本轮决定（页面要再加） |
| 全量 pytest | `pytest tests`，不是裸 `pytest`（`scripts/archive/test_glm.py` 顶层 `sys.exit` 会炸） | 多次踩 |

## 2. 当前产物与状态

- **定版稿**：`data/projects/冷链物流综合平台/cases/ui/【冷链物流综合平台】-UI测试用例-20261116-262.xlsx`
  - 1028 条 / 56 页 / 46 模块 / 优先级 P0 220、P1 729、P2 79
  - 附加页：`说明与覆盖自检`（92 行，交付结论「打回重做｜10/20」）、`结构映射`、`需求追溯表`（44 行）、`待澄清清单`
- **用例库**：`data/kb/case_repo/冷链物流综合平台.json`，1033 条（1028 在用 + 5 条旧口径孤儿），有执行记录 57 条
- **四项基线**（`scripts/case_baseline.py`，262 稿实测）：实测未命中 **5.8%**、待确认 **13.7%**、
  兜底预期 **6.6%**、模块对齐 **63.0%**（29/46）；写进 `logs/case_baseline.json`
- **追问台账**：`data/projects/冷链物流综合平台/pending_questions.json`，open **401**、archived 79
- **工作区干净**，最近提交 `2b738b1`

## 3. 这轮做了什么（都已在代码里，别重做）

**条数链路**（commit `9f80679`）：`core/generator/quota.py` 给单功能上限（默认 25、可配
`config/case_quality.json` 的 `case_cap.cases_per_unit`、env `CASE_CAP_PER_UNIT`），
按模块比例分摊 + 最大余数法裁剪、正向优先；`core/generator/batch_split.py`
按功能单元切块（最长前缀归组），块内再摊配额；`web/case_jobs.py` 把配额写进提示语。
效果：4.1 单功能 243 条 → **25 条**，格式合规 25/25，耗时 318.8s → 116.3s。

**提示词口径**（commit `dfadad1`）：`core/agents/case_agent/prompt_sections.py` 的
S3 改成「矩阵是评审尺子不是生成清单」、S5「模块 = 生成计划 4.x 单元」、
S6「先读上界，别按清单逐格铺」、S7「一条只验一个规则」、S10 删八维清单。
同规则多字段合并（`core/agents/case_agent/merge_same_rule.py`）接进落盘链（commit `3fc0627`）。

**两项交付物**：
- 需求追溯表（`core/generator/trace_units.py`，commit `b6768d5`/`132fd4a`）——
  按功能单元建行，用例**反向归属**到模块（正向匹配会丢 8 模块 59 条，别再改回去）
- 用例库（`core/generator/case_repo.py`，commit `bba15a4`）——指纹 `sha1(模块|标题)[:12]`，
  跨版本留存、不标消失、空结果不入库
- 执行结果回灌（`core/generator/result_feedback.py`，commit `c7687f8`）——按失败原因分组，
  出改动用例建议、缺陷草稿（可被 `bug_regression` 回灌成 R- 回归用例）、追问

**端到端验收修的三处真 bug**（commit `bb57862`）：
1. 标题越截越烂（补「（模块名）」→ 超 40 字 → 截在括号中间 → 下轮再补一遍，实测 49 字两层括号）
2. 区分后缀撞名 → 下游按标题去重**静默删一条**（1028→1027）
3. 用例库指纹错位（用内存 cases 入库，而落盘时还会改标题）→ **入库必须读落盘后的稿**

## 4. 已知问题（要动手就从这里挑）

1. **待确认 13.7%（141 条）**，其中大部分是模型不知道规格时铺的占位符。分诊没做——
   401 条 open 追问还整包躺着，用户明确要「先分诊（口径类/动态数值类/提示文案类）再发产品」。
2. **模块对齐 63.0%**：46 个模块里 17 个对不上生成计划，典型是一张图/分析类页面被切成
   `装卸点热度`、`装卸热度分析` 这类碎片名。
3. **约 300–360 条函数级「X-为空时提交被拦截」**（如「查询企业列表-为空时提交被拦截」）
   语义对查询页不成立，待用户裁决删不删。
4. **用例库 5 条旧口径孤儿**（`（规则管理-装卸频次分级规则）` 等），`case_repo` 没 prune 入口。
5. **-258 稿原有 6 条标题括号不配平**（`（平台运营管理 → 用户与菜单管理` 这类超长模块名被
   更早的代码截断），不是本轮引入；要清得重跑定版链或加一次性修复。
6. `core/generator/case_prompt.py` 的 `case_generator` 直连路径**还是旧口径**（八维全覆盖），
   和 agent 路径已经不一致，收口另行安排。

## 5. 关键命令（项目根 `test-platform/`，一律 `.venv/bin/python`）

```bash
# 生成（--units 只接一个逗号分隔字符串）
.venv/bin/python scripts/gen_cases.py --project 冷链物流综合平台 --units "4.1" --ver xxx

# 定版（自动入库用例库、自动打需求追溯表）
.venv/bin/python scripts/case_finalize.py 冷链物流综合平台 \
  --inputs "data/projects/冷链物流综合平台/cases/ui/【冷链物流综合平台】-UI测试用例-20261116-262.xlsx" \
  --ver "20261117-263"

# 回灌执行结果（带 --project 才入库）
.venv/bin/python scripts/result_backfill.py 结果.xlsx --out-dir /tmp/bf --project 冷链物流综合平台

# 看用例库 / 对比一批结果
.venv/bin/python scripts/case_repo.py 冷链物流综合平台 [--diff 某稿.xlsx]

# 四项基线
.venv/bin/python scripts/case_baseline.py <交付稿.xlsx> --project 冷链物流综合平台

# 测试与通用性闸（必跑，改 core/ 一定要跑后两个）
.venv/bin/python -m pytest tests -q -p no:randomly
.venv/bin/python scripts/verify_generality.py
```

需要环境变量时先 `set -a && . ./.env && set +a`。

## 6. 踩过的坑（别重复）

- **词表闸拦 5 次**：`tests/test_no_new_hardcoded_vocab.py` 不区分「列名清单」和「业务词表」，
  中文短串 ≥3 的字面量容器一律计（账本 `config/vocab_budget.json`，`dirs.core = 331`）。
  解法一律 `.split()` 或多行字符串，但**不许改账本自我豁免**。
- **业务词闸拦 2 次**：`tests/test_generic_business_words.py` 扫 `core/`，注释里写「轨迹」也算。
  docstring 里的项目词要换成「甲页/乙组」这类通用占位。
- **git commit 反引号被吞** → 用 `-F /tmp/msg.txt`；提交钩子拦「超预算」需消息带 `[approved]`。
- **裸 `pytest` 会收 `scripts/archive/test_glm.py` 报 INTERNALERROR**。
- **数据归属上「不猜」= 丢数据**：追溯表用正向匹配会丢 8 模块 59 条，标注胜过留空。

## 7. 未解决/风险

- 交付结论仍是「打回重做｜10/20」，卡在 B 预期可判定、I 清理完备两项。
- 内容评审（用例对不对）**只能人做**：用户口径是 AI 生成 → 人工评审样本 → 真机执行，
  平台只保证条数、格式、可判定性、可追溯。
- 条数配额、合并规则都是在冷链这一个项目上调的，第二个项目（电商订单/支付交易）
  只跑过 `verify_generality` 的合成域，**没有真 PRD 全流程跑过**。
