# 给其他 Agent 的评判提示词 · 第二份：用例生成主链路（PRD → 用例）

> 使用方式：把下面 **「--- 复制开始 ---」到「--- 复制结束 ---」** 之间的内容整段发给另一个 Agent。
> 那个 Agent 需要有本仓库读取权限，它会自己去核实文件、函数、行为，而不是信任本文。
>
> 与第一份（`docs/review-prompt-20261203.md`，结构评审）**互不重复**：第一份讲"项目结构层面"的问题；
> 这一份只讲 **从 PRD 输入到用例产出的这条主链路**内部的问题。两份可以前后发给同一个 Agent。

--- 复制开始 ---

你是一位资深 QA 平台架构评审者，同时具备自动化测试平台的产品视角。请对 `test-platform` 项目的 **"PRD → 测试用例"生成主链路**做一次独立的评审，评判下面这份优化意见表是否成立、排期是否合理、有没有误判或漏掉的地方。

## 你的任务边界

- **只读**。不要修改任何文件、不要提交、不要跑会写盘的命令。允许运行只读的 `grep` / `sed` / `wc` 等查看。
- 以你亲自读到的代码为准。每条意见都附了"证据"，请**抽样复核至少 60%** 的证据。凡是你复核后发现与事实不符的，明确写出你看到的实际情况。
- 不要泛泛谈"应该加测试""应该优化 prompt"这类空话。每一条判断都必须落到具体文件、函数名、行号或可观察的行为。
- 最后给明确结论：**直接采纳 / 部分采纳（列出）/ 不采纳（说明）**。

## 项目背景（供你建立心智模型）

- 路径：`test-platform/`
- 相关文档：`README.md`（架构一节有"一条用例的旅程"）、`AGENTS.md`（铁律：不臆造、判据红线不改、改 prompt 走真机 A/B）、`SESSION_STATE.md`（读前 150 行了解当前状态）、`docs/待优化清单.md`
- 生成主链路入口：`web/case_jobs.py::_work()` 与 `_run_batches()`
- 生成 Agent：`core/agents/case_agent/`（LangGraph 版，ReAct 闭环，工具在 `tools*.py`）
- 生成后确定性补层：`web/case_supplement.py::supplement_matrix()`
- 生成后钩子：`web/quality_repair_hook.py`（预期结果返修）、`web/chain_hook.py`（全链路用例）、`web/delivery_hook.py`（V3.2 可选交付）
- 质量判定器：`core/generator/audit8.py` / `audit8_dims.py` / `audit8_judge.py`（A–J 十维，满分 20）
- 需求点覆盖：`core/generator/traceability.py`（`extract_points` / `check`）

## 主链路现状（请先自己读一遍，再判断下面 6 条）

```
PRD docx → core/parser/docx_parser（保留表序）→ chapter_scope 拼装
 → batch_split.split_units 按功能单元切块 → 每块 graph.run（8 轮 ReAct）
 → _run_batches 并发（默认 4 路）+ 合并 + case_dedup 标题精确去重
 → case_supplement.supplement_matrix（20+ 个确定性补层串行跑）
 → quality_check.check_batch（格式自检）→ delivery / chain / quality_repair 三个 hook
 → 落地 xlsx
```

---

## 待评判的意见表（6 条）

### 1. 后处理是"20 层彼此不知情的串行流水"，是"改一处掉多处"的结构根源

**主张**：`web/case_supplement.py::supplement_matrix()`（约 321 行）按固定顺序串行调用 20 多个补层（`flow_matrix` → `special_matrix` → `rule_matrix` → `rule_matrix_more` → `anomaly_backfill` → `fact_guard` → `fact_fill` 系列 → `expect_value` → `module_grounded` → `fact_observed` → `expect_subject` → `expect_clean` → `ask_park`……）。每一层都直接读写同一个 `cases` 列表。后面的层看到的是**已被前面各层改过**的数据，而不是模型原稿。层与层之间没有声明依赖，调换顺序可能不报错但结果改变。

**建议**：改为声明式管道——每层声明 `order` / `reads` / `writes` / 增删改策略，执行器按声明跑，每次写入留痕一行"第 N 层把 M 条用例的『预期结果』从 A 改为 B"。并让 `scripts/repair_delivered.py` 这类"对已交付稿重跑"的场景能够只重跑 `>= 第 k 层`。

**请评判**：
- 这个"隐式顺序依赖"的问题是否真实存在？请在 `supplement_matrix` 里找出**至少两组**确有数据依赖的相邻层，作为正例；再找**至少一组**实际彼此独立、却因为顺序而"看起来耦合"的例子。
- 声明式管道的改造收益是否被夸大？有没有更轻的做法（比如只加一个"层间断言"检查）？
- 让 `repair_delivered` 从第 k 层开始重跑，在语义上是否安全（前面层可能做过数据裁剪，后面的层依赖裁剪结果）？

---

### 2. 生成后不自动跑 audit8，用户下载时看到"合规"但可能是 15/20

**主张**：`web/case_jobs.py`、`web/quality_repair_hook.py`、`web/case_supplement.py` 里**没有任何一处**调用 `audit8`。`audit8` 只出现在 `scripts/repair_delivered.py`、`scripts/postprocess.py`、`scripts/repair_six_dims.py`、`scripts/case_audit.py` 这几个手工脚本里。用户在 web 上生成完，页面显示的是 `quality_check.check_batch` 的结果（只查格式：步骤句数、预期是否模糊、编号是否重复等），**不是** audit8 十维分。结果是用户可能拿到一份 15/20 的稿子，却以为"合规"。

**建议**：在 `web/quality_repair_hook.py` 末尾补一次 audit8（几秒级），结果写进交付稿的"说明与覆盖自检" sheet，并在页面加状态色（低于 19 变黄）。

**请评判**：
- audit8 的实际耗时是多少？读 `core/generator/audit8.py` 与相关 `tests/`，判断它是否真能做到"几秒"（是否依赖模型调用、外部服务、大量 IO）。
- 把 audit8 放进 `quality_repair_hook` 是否会把"只回写预期一列"这个钩子的职责搞浑？有没有更好的位置（比如 `_work` 的 `_finish` 之前）？
- audit8 的结论本身是否可信（参见 `SESSION_STATE.md` 2026-11-22 段：`verdict=conditional`，门槛 ≥19 是自造指标）？如果把一个"可信度存疑"的分数放进产品页面，是帮助还是误导？如果采用，是否需要明确的措辞（如"参考分，非交付依据"）？

---

### 3. 需求点覆盖账本的分母是"本块片段"，不是"本章全集"

**主张**：`_run_batches` 里每块模型看到的只是 `ch + _batch_hint(...) + unit_evidence.block(...)`（**本块片段**）。`tools_gate.py::_points()` 用 `get_context()["requirement"]` 抽需求点——在并发块里就是本块片段。门禁 G9（需求点覆盖）用这批点算覆盖率。但**最终合并稿的全集覆盖没有在 `_work` 里重算一次**。

后果：如果两章覆盖了同一需求点，两块的 G9 各报"1/1 覆盖"，合起来其实是 1/2。这与 `SESSION_STATE.md` 里记录的"`A 随喂哪份文本摇摆=刷分陷阱`"是同源问题的一个变体。

**建议**：在 cross-block 去重之后，用 `fact_source`（完整需求原文）对合并后的全集跑一次 `traceability.check`，把 `uncovered` 写进交付稿的"说明与覆盖自检"，有未覆盖点时在页面提示。

**请评判**：
- `traceability.check` 的耗时是否可接受？它是纯正则抽取，还是也调模型？
- "合并后跑一次全集"与 `docs/待优化清单.md` 里 **F1 "G9 需求点覆盖缺口 → 自动补用例：不接"** 是否冲突？（F1 的结论是"不接自动补生成执行器"，但"只做检测、不做补全"呢？）
- 有没有"分母本身就有问题"的情况——例如 `extract_points` 把 PRD 的表头、设计稿链接也算成需求点？`docs/待优化清单.md` F1 里提到过这类问题，请复核 `extract_points` 的实际抽取逻辑。

---

### 4. 主链路缺"预检产物"——用户看不到平台对需求的理解，只能等生成完

**主张**：从 PRD 进 `case_jobs` 到模型开始生成之间，用户没有机会看到"平台把这段需求理解成了哪几个功能、挑出了哪些字段、判定有哪些异常分支"。`core/generator/gen_plan.py` 存在、`scripts/plan_generation.py` 存在，但 `web/case_jobs.py`**没有 import 它们**，web 主链路不做"先出计划、人审、再生成"。

**建议**：加一个"预检产物"——不调模型，只跑 `chapter_scope` + `batch_split` + `field_spec`，产出一份"本次生成计划"表：每个功能单元 → 识别到的字段清单 → 预计条数上限 → 依赖哪些章节。用户看一眼确认再点生成。

**请评判**：
- `gen_plan.py` 和 `plan_generation.py` 实际是做什么的？它们与"生成前的质量前置"是什么关系？为什么 web 主链路不调用它们（是设计选择还是遗漏）？
- "预检产物"对当前用户（真实项目参数方）是否真的有价值？会不会变成"又一个没人看的中间产物"？
- 是否有成本更低的等价做法（比如先只展示"识别到的模块列表 + 字段数"，让用户确认"模块对了"就够了）？

---

### 5. 并发下"部分失败"仍报 done，用户可能拿到少模块的稿子

**主张**：`_run_batches` 里单块失败返回 `cases: []`，最后 `end_reason: "error" if errors == total else end_reason`。也就是说 4 块里 1 块失败、3 块成功时，状态是 `done`，只在日志里一行"1 块失败"。用户不看日志，会拿到少一个模块的稿子却以为"生成完成"。

**建议**：把"部分失败"作为一等状态 `status: "partial"`，页面黄条告警并列出失败功能单元，同时在交付稿"说明与覆盖自检"写"下列模块未生成，请手动补齐或重跑"。

**请评判**：
- 这个"部分失败静默"是否真会发生？跑一遍 `_one` 的失败分支——除了异常，还有没有**空产出**（成功但 0 条）也会被当成正常？`empty_retry.py` 会兜底，但兜底失败时呢？
- 前端（`web/app2.py`）是否已有部分失败状态？如果没有，改动范围是否只在 `_run_batches` + 一个页面状态字段？
- 这个改动是否与 `SESSION_STATE.md` 里"0 条产出不算成功"（`_work` 里那段）的逻辑重复或冲突？

---

### 6. 同一份 PRD 迭代重跑，没有"增量模式"，会稳定产出大量措辞变体

**主张**：`case_dedup.py` 的取舍是"标题归一后完全相同才删，宁留不删"——这是对的。但代价是：用户每改一次 PRD 重跑一次，会产出大量"意思一样、措辞不同"的用例。项目里已有 `scripts/select_cases_by_diff.py`（变更 → 受影响子集），但它**没进 `web/case_jobs.py` 主链路**。主链路每次都是全量重生成。

**建议**：进入 `case_jobs` 时，如果项目里已有同源旧稿，主链路先调 `select_cases_by_diff` 判断"本次变更影响哪些模块"，只对这些模块重生成，其余保留旧稿。

**请评判**：
- `select_cases_by_diff` 的可靠度如何（`SESSION_STATE.md` 2026-11-24 记录过它的漏洞与修复）？它依赖"产品代码 diff"，但本机通常**没有**产品代码 git diff（只有 PRD docx），这个前提在当前用户场景里成立吗？
- 如果**只有 PRD 迭代、没有代码 diff**，那么"增量"的判据应该是什么？用 PRD 章节文本 diff 行不行？
- 保留旧稿 = 新稿里不包含被保留模块 → 交付文件割裂（新旧混合的验收状态可能不一致）。这个问题 `SESSION_STATE.md` 里有没有埋雷？

---

## 明确不要在本次评审中重复提出的（已在其他材料中覆盖）

- 结构层面问题（尺子分散、目录分层、scripts 分类、300/400 行、`except Exception` 留痕）：见 `docs/review-prompt-20261203.md`
- `docs/待优化清单.md` 中已完成或**量化证伪**的项：A1–A5、B1–B4、C1（代码侧）、D2、D3、E 组、F1–F3
- 提示词本身的 A/B 优化：`AGENTS.md §0.5` 已立规则，不要提"应该改 prompt"
- "应该加更多单测"/"应该加文档"这类非具体建议

## 输出格式

请严格按以下结构输出：

1. **复核结论总表**：6 条里，成立 / 部分成立 / 不成立，各附一句理由（只能引用你读到的代码）
2. **证据纠错**：哪些"证据"与事实不符，附你看到的实际代码与行号
3. **遗漏**：这份意见表明显没覆盖、但你在阅读这条主链路时发现的值得优化的点（**最多 3 条**，每条带证据，且指出可在哪里改）
4. **反例（必答）**：第 2 条（把 audit8 分数放进产品页）与第 6 条（增量重跑保留旧稿），各自最可能"帮倒忙"的场景是什么？
5. **排期建议**：给出你的优先级与理由（与意见表里的排期若有分歧请说明）
6. **最终结论**：直接采纳 / 部分采纳（列出）/ 不采纳

--- 复制结束 ---
