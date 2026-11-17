# 交接文件：冷链 UI 自动化（按 V3.2 顺序重跑，2026-11-17）

> 换新会话后，第一句发：**「读 docs/collab/HANDOFF-20261117-COLDCHAIN-UI.md，按里面执行计划开工；环境地址先跟我确认」**。
> 本文件自包含：目标、输入、已裁决、V3.2 规范、平台现状、执行计划、硬约束、未核实项。
> ⚠️ 项目是**冷链物流综合平台**，**不是**商用大数据。此前所有商用大数据的结论（样例稿 118 条、打回重做 11/20、车船可视化环境）一律不适用。

## 0. 一句话目标（用户原话口径，不许替换）

用户 (m01508)：**「按照 V3.2 的顺序来一遍，用冷链项目，不要用商用大数据，环境我上面有发给过你」**。
用户 (m01478)：**「不能上来就是写脚本开干，要有规范」**。

= 按 V3.2 的 UI 自动化规范顺序（**分析 → 规划 → 精简单元 → 转化 → 生成脚本 → 执行 → 失败分流/自愈**）在冷链项目上完整跑一遍。目标不是"把脚本写出来"，是**先定规范、再筛可自动化子集、再写脚本**，让每一步挂了能分清是用例问题还是脚本问题。

## 1. 输入（全部已核实到位）

| 项 | 位置 / 值 |
|---|---|
| PRD | `data/uploads/中数联-冷链物流综合平台-PRD-V1-20261105.docx`（34.6MB；与 `/Users/macbook/Documents/测试项目/冷链物流综合平台/需求文档/` 下同名文件同大小，疑为副本） |
| 当前定版用例稿 | `data/projects/冷链物流综合平台/cases/ui/【冷链物流综合平台】-UI测试用例-20261116-定版.xlsx`（`config/current_cases.json` 指向它，ver=20261116-定版） |
| UI 自动化子集（旧） | `data/projects/冷链物流综合平台/cases/ui/【冷链物流综合平台】-UI自动化子集-20261113-20.xlsx`（20 条，第五轮真机基线用它） |
| 环境地址 | ⚠️ **两个都发过，开工前必须用户定**，见 §7 未核实项 |
| 账号 | `admin / admin123`（两个地址都用这个） |
| 仓库 | `/Users/macbook/Documents/deepseek-harness/Test-Agent/test-platform`，git 根在此（外层 Test-Agent 不是仓），分支 `mac-dev`，HEAD `d9f453e` |
| 项目配置 | `data/projects/冷链物流综合平台/config/`（env_profile / current_cases / baseline_alias / observed_names / vocab_alias） |

历史真机基线（读，不重跑）：
- `docs/collab/冷链UI自动化-首轮效果基线-20261113.md`：R1 旧地址 `zsl-dev.e6gpshk.com` 前端 JS 无限重载；R3 新地址 `coldchain.uat.unidatachina.com` 全 20 条在业务页卡菜单导航（12 条菜单/按钮定位 + 3 条字段定位 + 5 条连带）。
- `docs/collab/冷链UI自动化-五轮真机基线-20261113.md`：20 条第五轮 15 失败 / 5 跳过。
- ⚠️ 这批脚本是**当时 core 的生成快照，不随 core 变**。用它评估当前 core 等于刻舟求剑——本轮要用当前 core 重新生成。

## 2. 状态快照（回答用户三个问题）

1. **当前 core 是最新的吗？** 是。HEAD `d9f453e`（2026-11-17「三问进提示词」收尾），全套 `pytest tests -q` = **2481 passed / 2 skipped / 5 warnings**（既有 warning）。三处生成期闸全部实测生效：检查点三问硬闸、空菜单 T-xx 闸、两链提示词三问口径。
2. **平台用例用当前 core 全量重新生成过、看过质量吗？** **没有**。手上的定版稿是 11-16 生成的，早于本轮三道闸。旧稿质量结论不能代表当前 core——本轮执行计划第 1 步就是重新生成 + 审计。
3. **UI 自动化流程？** 用户理解的"抽取用例 → 编写脚本 → 执行"方向对，但 V3.2 前面多了「规划」，中间多了「精简 / 转化筛选」，后面多了「失败分流 / 自愈」。详见 §3。

## 3. V3.2 规范（借鉴真源，写脚本前必须先读）

实体：`/Users/macbook/Documents/deepseek-harness/Test-Agent/.cmp/skills-专业版V3.2/UI-skills/`。

| 顺序 | 技能 / 文件 | 本步要做什么 |
|---|---|---|
| 索引 | `UI-skills/索引.md` | 严格按 **分析 → 规划 → 执行 → 自愈** 读，不要跳 |
| ① 规划 | `UI-skills/规划/SKILL.md` | **写脚本前**：定范围（做哪些页/主路径、明确写"不做"哪些）、浏览器与视口、定位策略（L1 `data-testid` → L2 `role+name` → L3 带父级 CSS → L4 纯位置/截图，原文「全员堆 L3 迟早崩」）、断言口径（看文案/URL/关键控件，不许全是"没报错就行"）、数据来源与脏数据隔离；同操作只差输入值用 `parametrize 合并`，不许复制多条 case id |
| ② 精简单元 | `testcase-skills/UI精简/SKILL.md` | 完整 `*_testcases.md` → `*_ui_cases.md`，**只筛 P0/P1 且可点击可填表**的子集。铁律原文：**禁止把完整 `*_testcases.md` 直接喂给 `md_cases_to_ui_spec.py`**（会解析失败或产出错误步骤） |
| ③ 转化 | `UI-skills/转化/SKILL.md` | 三件套（用例 md + 截图清单 + 按页元素库）联合筛选 → 评审 → `ui_automation` JSON → spec → pytest → 执行 → 失败分流（Step 0~8）。输入必须是②的精简版 |
| ④ 执行 | `UI-skills/执行/SKILL.md` + `references/ui_pipeline.md` | 默认 A 标准路径 Step 0~7：环境/登录态 → spec 草稿 → 对齐 DOM（`playwright codegen`）→ 评审 → spec → `run_spec.py` 生成脚本 → `run_pytest_ui` 执行 → trace/报告 → 失败分流 |
| ⑤ 自愈 | `UI-skills/自我修复/SKILL.md` + `执行/references/locator_degradation_chain.md` | 定位降级链 CACHE→L1→L2→L2.5→L3(AI)→L4，`locator_healer.py` + 失败截图 |

**V3.2 的灵魂**：先规划、先筛可自动化子集、先把定位/断言规范定死，**最后才写脚本**。本轮不得跳过①②③直接进④。

## 4. 平台现状对照（已有能力，别重造）

| V3.2 环节 | 平台对应 | 状态 |
|---|---|---|
| UI 精简 / 转化筛选 | `core/ui/ui_subset.py`（U1~U10，`core/optional/exclude`，`_DEFAULT_PER_MODULE=8`、`_BUDGET_SCALE=0.4`、`_ENV_DEP`） | ✅ 有 |
| spec → pytest 脚本生成 | `core/ui/script_generator.py:137 generate(cases, base_url, ...)` + `script_templates.py` | ✅ 有 |
| 定位降级链 / 断言守卫 | `core/ui/` 下 selectors / step_guard / diagnose-repair（V3.2 的 `locator_healer.py` 平台是自研等价） | ✅ 有 |
| 冒烟入口 | `scripts/ui_smoke.py`（登录态/目标页/关键按钮连通性；地址账号走环境变量，不硬编码） | ✅ 有 |
| 闭环自验 | `scripts/verify_ui_closed_loop.py`（本地假站真开 Chromium 真跑 pytest，不耗真机登录次数） | ✅ 有 |
| 用例生成入口 | `scripts/gen_cases.py`（PRD 解析 → 分章 → case_jobs 生成 → `_coverage()`） | ✅ 有 |
| **成文"规划"规范** | 散在代码/测试里，**没有一份写脚本前先定范围/定位/断言的文档** | ⚠️ 缺，本轮补（§5 第 2 步） |

平台注意：`scripts/` 下**没有** V3.2 同名的 `run_spec.py` / `run_pytest_ui.py`，平台用 `script_generator.generate()` 直接产 pytest；别去 V3.2 目录找可执行入口套用，它的脚本依赖 V3.2 自身目录结构。

## 5. 执行计划（按 V3.2 顺序，逐条可验收；顺序固定不可调换）

| # | 步骤（对应 V3.2） | 动作 | 完成判据 | 备注 / 依赖 |
|---|---|---|---|---|
| 0 | 开工前确认 | **向用户确认环境地址**（§7 两个候选），确认本次用哪份 PRD、是否允许真机登录 | 用户明确答复并记录 | 不确认不开真机 |
| 1 | ① 分析 | 用**当前 core** 重新全量生成冷链用例（新批次，不覆盖旧稿）；跑质量审计（`scripts/case_audit.py`） | 新稿产出 + 审计报告；对照旧稿（定版）看三问/空菜单闸是否让"不可判/空菜单"下降 | 生成期三闸本轮才生效，必须先重生成 |
| 2 | ① 规划 | 写一份 UI 自动化规划（本仓内，如 `docs/collab/冷链UI自动化-规划-20261117.md`）：范围（做哪些页/主路径、明确不做哪些）、浏览器视口、L1~L4 定位策略、断言口径、数据来源与脏数据隔离、parametrize 合并规则 | 规划文档成文并经用户过目；后续脚本逐条可追溯到它 | 这是用户"不能上来就写脚本"的落点，不可省 |
| 3 | ② 精简单元 | 从新稿筛 UI 子集：`core/ui/ui_subset.py`，只留 P0/P1 + 可点击可填表 | 产出新的 `*_ui_cases` 子集；完整用例稿**不直接喂** spec 生成器 | 遵守 UI精简铁律 |
| 4 | ③ 转化 | 三件套（用例 md + 截图清单 + 按页元素库）→ 评审 → spec；用 `script_generator.generate()` 产 pytest | spec 与规划文档一致（定位/断言口径）；评审记录留档 | 依赖真机 DOM 对齐（`playwright codegen`） |
| 5 | ④ 执行 | 真机全量跑一轮，**用当前 core 新生成的脚本**（不用旧快照） | 出真实通过率 + trace/报告；挂的逐条归因 | 这是"脚本层真实通过率"第一次有效测量 |
| 6 | ⑤ 失败分流 / 自愈 | 失败按「用例问题 / 脚本定位问题 / 环境问题 / PRD 缺失」四类分流；定位类走降级链 | 每条失败有分类和处置；不把用例错当脚本错去改定位器 | 目标守恒：先看用例对不对，再谈脚本 |

## 6. 硬约束（违反即返工）

- **通用型改动**：项目名/业务词/固定章节号只能进 `data/`，core/web/scripts 出现即违规（`verify_generality.py` / `test_generic_business_words.py` 同类先例）。
- **不覆盖旧稿**：`cases/ui/` 下任何已存在 xlsx 不得覆盖，新批次用新文件名。
- **目标守恒**：用户目标是"按 V3.2 顺序在冷链跑一遍 UI 自动化"，**不替换**成"通过率/门禁分"。过程数字只描述进展。
- **先规划后脚本**：第 2 步规划文档没成文并经用户过目前，不许进第 4~5 步写/跑脚本。
- **git**：提交粒度每笔 ≤2 文件、改 core 必带 tests，超限需 `[approved]`/`[bulk]`/`[scope-ok]`；commit message 里的反引号会被 shell 吞，用 `-F /tmp/msgN.txt`。
- **中文回复**，先给结论说人话；不懂不装、没证据的标"推测"。
- 工作区有两条与本任务**无关**的历史删除（`data/projects/商用大数据/cases/ui/【商用大数据】UI测试用例-20261113.xlsx` 与 `...-20261113-2.xlsx`），**不要碰、不要顺手恢复**。

## 7. 未核实项（开工前必须解决）

1. **环境地址二选一（必须由用户定，不替挑）**：
   - `https://zsl-dev.e6gpshk.com/` + 登录入口 `https://zsl-dev.e6gpshk.com/login?redirect=/index`：`env_profile.json` 当前 base_url；`HANDOFF-20261116-CONTINUE.md:16` 标「用户已确认真实可用」。但 `冷链UI自动化-首轮效果基线-20261113.md:58` 记 R1 该地址前端 JS 无限重载（4~5s 内 71~96 次导航）——可能已修复，也可能回滚，需实测确认。
   - `https://coldchain.uat.unidatachina.com` admin/admin123：首轮/五轮基线实际使用地址；R3 全 20 条卡在业务页菜单导航。
   - 用户说「环境我上面有发给过你」，两个都发过；**先问用户本次用哪个**，再动真机。
2. **PRD 两路径是否同一份**：`data/uploads/` 与外部 `Documents/测试项目/...` 同名同大小（34,590,092 字节），疑为副本，需确认用哪份（建议用仓库内 `data/uploads/` 那份，相对路径可用）。
3. **脚本层真实通过率未知**：旧基线 18 过/85 挂是 core 改造前的快照，不代表当前。第 5 步之前不要基于旧数字下任何"能不能用"的结论。
4. **用例质量仍未闭合**：当前定版稿的质量结论（成立性、可判定、覆盖全不全）是重生成后第 1 步要重新测的；旧稿「打回重做」结论不适用于新稿，也不代表新稿自动 OK。
