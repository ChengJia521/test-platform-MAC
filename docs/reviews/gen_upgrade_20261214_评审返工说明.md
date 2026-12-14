# 2026-12-14 评审返工结果（第二轮）

上一轮评审判「有条件通过」，列了 6 项返工。本文逐项给处置与证据；数字都可复跑。

## 第 0 步：安全快照（评审指出的回滚风险）

- 分支 `snapshot/pre-gen-upgrade`，提交 `3ca2a1b`，含 12-09~12-12 未提交工作 + 本轮改动。
- 副作用（已验证）：切回 `mac-dev` 会把工作区里「只存在于快照分支」的改动撤掉，
  我从快照提交整份恢复（`git checkout snapshot/pre-gen-upgrade -- .`），现工作区与快照一致，
  再补回快照之后新增的 `TEST_PLATFORM_PROJECTS_DIR` 改动。
- 回滚点：`git checkout snapshot/pre-gen-upgrade -- .`（整份）/ 单个文件同名用法。

## 返工 1：台账分母同源

- 新增 `core/generator/chapter_scope.py::scoped_requirement(项目, scope_keys)`；
  `sheets_selfcheck` 的需求点账本改用勾选章节正文；`scope_keys` 由前端一路透传
  （`web/case_jobs.py` → `web/case_batches.py` → `graph.run` → `graph_run.run_impl`
  → `tools_io.set_context` → `tools_meta.meta`）。
- `doc_meta._META_TERMS` 补 `优先级/所属/模块/用户/故事/涉及/页面/功能/类型`，元信息行不再进需求点。
- 实测（冷链 4.2.1~4.2.10）：需求点 **151 → 90 条**，元信息点 4 → 0，分母 90 vs 缺口统计 90（同源）。
- 顺带修掉一个自相矛盾：`traceability.check` 的 `point_case_counts` 以前只回显显式 req_id，
  相似度/字段表覆盖的点一律算 0，导致自检页「账本 50/75 有用例」与「规则台账 uncovered 90」
  并排出现。现在台账 **covered 50 / uncovered 40**，与账本一致；`tests/test_rework_20261214.py::test_ledger_state_agrees_with_coverage` 钉住。

## 返工 2：备注瘦身

- 新建 `core/generator/note_slim.py`（上限 80 字，只留 `T-xx` + 【待确认】一句 + 清理句），
  在 `repair.repair()` 末尾执行（放 spec_io 会顶 400 行红线）。
- 实测同一章节：备注**均长 43.1 字、最长 71 字、>80 字 0 条**（返工前单条 230~273 字）。

## 返工 3：事实核对用整章原文

- `case_marks._unclear_pending` 把分批片段与 `chapter_scope.full_requirement()` 拼接后再核对。
- 实测：「通知渠道」「永久」在 PRD 有字面原文（偏移 15135 / 15109），现在**不再进待澄清**；
  新稿待澄清 7 条，含「通知渠道」0 条、含「永久」0 条。

## 返工 4：测试点大纲接线

- `read_chapter` 现算 `TP-xx` 且登记到生成上下文；`render()` 写明「备注写覆盖的 TP 编号」；
  `write_cases` 用 `coverage_missing()` 把没被任何用例覆盖的点逐条点名（`未展开测试点`）。
- **未做**：让模型先交大纲再逐点展开（需要改 system prompt 的 token 预算，属 §0.5 双层闸的事，
  本轮不动）。现状是「大纲随章节返回 + 落库校验」，不是两段式生成。

## 返工 5：RAG 真闭环

- 根因不是检索坏，是**生成路径从没调用**：文档信息页写死「无命中（检索词：本次变更段关键词）」。
- 现在 `tools_meta.meta()` 用本次需求真调 `rag.search(项目, 需求, k=3)`，结果写进
  `meta["rag"]`；`sheets_v32_delivery._sheet_doc_info` 优先读它，缺了写「未执行检索」。
- 实测：`命中 3 篇：4.2.3 （3）主流程、4.2.4 （4）分支与异常流程、4.22.5 （5）页面与交互说明`。
- 另：`rag.ensure` 合并进来的旧文档打 `built` 时间戳 + `merged_from_old`，同一章节改版后
  可据此在检索结果里标「可能过期」（**标注已加，检索结果尚未主动过滤旧文档**）。

## 返工 6：规则缺口与项目区

- 项目区：`data/projects/_eval_gen_upgrade` → `data/eval/_tmp_projects/gen_upgrade`；
  新增 `TEST_PLATFORM_PROJECTS_DIR` 环境变量（`core/store.py`），评估时指到临时区。
  KB 副本（`data/kb/*/_eval_gen_upgrade.json`）没搬：它是按项目名的索引文件，搬了检索会断，
  已在 README 说明。
- 规则缺口：导出/批量复制/通知/3-7-90 快捷效期/同车重复授权 在本次新稿里**仍未覆盖**
  （关键词命中：导出 0、批量复制 0、永久 0、168 0、3/7/90 天 0）。诚实结论：**未达标**，
  它们是「未覆盖需求点清单」里的真实条目，没有靠改金标掩盖。

## 金标（评审指「考卷是考生改的」）

- N 标 3 → **8 条**（新增：通知重复发送、导出条数写死 1061、无权限账号预期正常打开、
  必填留空提交成功、只有一步的「变更生效时间」）。
- 规则尺：**Y 21/21、N 6/8**（G26 绝对计数、G27 权限盲区判不住 —— 尺子盲区，没为变绿改判据）。
- 模型尺 13/21（`opencode_go:deepseek-v4.1-flash`），**仍不接 review_model**。
- 状态写进 `data/eval/gold/STATUS.md`，**冻结权在用户**。

## 通用性 / 规模闸

- `config/vocab_budget.json` 改按**文件**记账（117 个文件、合计 386 张表），`dirs` 目录合计废弃；
  新增 `test_directory_cap_is_retired` 防回潮。此前账本记 346、实测 376 的欠账已当场补齐并留痕。
- 全量：**3002 passed / 0 failed / 2 skipped**；`verify_generality.py` 双域 6/6、5/5、违规 0。

## 仍未做到（明写）

1. 两段式生成（先大纲、再逐点展开）没改 prompt，只做了大纲校验。
2. 导出/复制/通知/永久效期等规则缺口没被生成出来。
3. 检索结果里旧文档只打标不过滤。
4. 本轮两次生成波动明显（27 条 vs 24 条，第二轮还出现过 2 个单元结构阻断未落盘）——
   单次生成不作质量结论。
