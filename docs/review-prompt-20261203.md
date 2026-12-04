# 给其他 Agent 的评判提示词（复制下面整段）

> 使用方式：把下面 **「--- 复制开始 ---」到「--- 复制结束 ---」** 之间的内容整段发给另一个 Agent。
> 那个 Agent 需要有本仓库的读取权限，它会自己去核实文件、行号、数字，而不是信任本文。

--- 复制开始 ---

你是一位资深软件架构评审者。请对 `test-platform` 项目（一个基于 Python 的自动化测试平台，当前开发重点是"测试用例生成"）做一次独立的结构评审，评判下面这份优化意见表是否成立、排期是否合理、有没有漏掉或误判的地方。

## 你的任务边界

- **只读**。不要修改任何文件、不要提交、不要跑会写盘的命令。
- 以你亲自读到的代码/文件为准。下面每条都附了"证据"，请**抽样复核至少 60%** 的证据，凡是你复核后发现不成立的，明确写出来。
- 不要泛泛谈"应该模块化""应该加文档"这类空话。每一条判断都要落到具体文件、具体行号或具体数字。
- 最后给一个明确结论：这份意见表**直接采纳 / 部分采纳（列出要改的）/ 不采纳（说明为什么）**。

## 项目背景（供你建立心智模型，不必盲信）

- 路径：`test-platform/`
- 文档入口（建议先读）：`README.md`、`AGENTS.md`、`SESSION_STATE.md`（很长，读前 150 行即可）、`docs/待优化清单.md`
- 架构：`core/`（业务逻辑，分 `generator` / `ui` / `agents` / `api` 等子包）、`web/`（Flask 外壳）、`scripts/`（命令行入口）、`tests/`（约 270 个测试文件）
- 已有约定：单文件 ≤400 行（代码真源）、配置全部外置、改提示词走真机 A/B、判据红线不改等——这些都写在 `AGENTS.md` 和 `README.md` 里，请先读完再评判。

## 待评判的意见表

### 1. 质量尺子分散在多份口径（最高优先级）

**主张**：用例质量的"尺子"（audit8 的 A–J 十维、`fact_audit`、`case_validity`、`field_spec`、`traceability`、`quality_close`）分散在 `core/generator/` 下，且被两条链路分别调用：生成期（`web/case_supplement.py`、`web/quality_repair_hook.py`）和事后修复期（`scripts/postprocess.py`、`scripts/repair_six_dims.py`、`scripts/repair_delivered.py`）。历史上已经出现过"生成侧和审计侧两把尺子不一致"的问题。

**证据**：`SESSION_STATE.md` 里 2026-11-22 "主用例质量闭环" 段提到 `_observable_expect`（生成侧）与 `audit8._h`（审计侧）两把尺子不一致；商数稿审计分 15→16→17→19 的跳变均与改某个 `_H_ENTITY` 词表或"审计基线取 md 还是 full_requirement"相关。

**建议**：把 A–J 每维收成一个声明式模块（`criteria/` 下一维一个），同时导出 `analyze()` 和 `repair()`，生成后处理和事后批处理都只调它。

**请评判**：这一条是否成立？如果成立，按风险/收益你认为应该先迁移哪几维、什么顺序？有没有关键约束没写（比如某些维度的判据依赖运行时数据）？

---

### 2. 400 行阈值已在代码里生效，但 README 还写着 300

**主张**：代码真源是 400（`tests/test_module_split_case_agent.py:25` 的 `MAX_LINES = 400`，注释写"2026-11-12 由 300 放宽"；`tests/test_ui_stage9.py:313` 也是 400，注释写明"300 逼出过为压行而压行的反模式"）。但 `README.md:188` 还写着"单文件 ≤300 行"，`tests/test_case_tools_split.py:41` 仍断言 `<= 300`。按 400 算，全仓只有 2 个文件超线：`web/app2.py`（4400 行）、`scripts/repair_six_dims.py`（425 行）。没有全仓范围的体量闸。

**建议**：① README 改为 400；② `test_case_tools_split.py` 的 300 改 400；③ 新增全仓体量闸测试，白名单仅 `app2.py` 和 `repair_six_dims.py`，进白名单必须写理由。

**请评判**：最后一条"全仓体量闸"在实际工程中是否值得做？白名单机制会不会变成"越加越多"的漏洞？有没有更轻量的做法？

---

### 3. 基础设施分层倒挂

**主张**：全平台唯一真正发起模型请求的地方是 `core/generator/case_generator.py`（`urllib` 裸调 `/chat/completions`），但它住在 `core/generator/` 这个**业务包**里；而 `core/model_config.py`、`core/usage_log.py` 又反过来 import 它。基础配置层依赖了它的下游。

**建议**：把模型传输层（`case_generator` 的 `chat` / 降级链 / 熔断接入）搬到 `core/llm/`，`generator`、`agents`、`ui` 只做调用方。

**请评判**：这个倒挂是否真的存在、严重程度如何？搬迁是否会牵动 `AGENTS.md` 里"模型相关一律改配置，不改代码"这条红线？如果搬迁，需要同步改动哪些测试锚点？

---

### 4. `scripts/` 定位模糊：半主链路、半工具仓库

**主张**：`scripts/` 有 94 个文件，混杂了四类：A 类（被 `web/` 或 `core/` import 的主链路，如 `postprocess`、`gen_cases`、`platform_cli`）、B 类（16 个用例质量工具，名字高度相似分不清）、C 类（一次性/专用交付，如 `fix_v32_level3`、`v32_*`）、D 类（演示/自测，如 `demo_agent`、`verify_generality`）。已经有过一轮归档进 `scripts/archive/` 的痕迹，但没有第二轮。

**建议**：B 类合并进 `postprocess --stage` 子命令；C 类 `git mv` 到 `scripts/archive/`；D 类搬进 `scripts/demo/`。同时生成 `scripts/README.md` 分类账本。

**请评判**：B 类这 16 个工具里，有没有事实上已经在 `postprocess.py` / `quality_repair_hook.py` 里被调用、不能简单合并的？C 类里有没有"标着一次性但其实每周都在用"的？

---

### 5. `except Exception` 523 处，多数无留痕

**主张**：`core/` + `web/` + `scripts/` 下共 523 处 `except Exception`，裸 `except:` 为 0。其中部分是有意吞（`conftest.py` 的"截图失败不能搞崩执行"），但有一部分是吞后无日志、无 return、无 raise。

**建议**：加静态检查——`except Exception` 块必须含 `logger` / `usage_log` / `raise` / `return {"_err": ...}` 之一，否则告警（先告警、不阻断）。

**请评判**：这个检查会不会误伤"故意静默"的合法场景？有没有更精确的判据（比如只对 `core/` 生效）？

---

### 6. 超长函数（73 个 >80 行）

**主张**：`web/case_supplement.py::supplement_matrix` 321 行、`web/app2.py::view_cases_result` 278 行、`core/ui/assertion_rules.py::_deterministic` 274 行等。

**建议**：不单独排期，作为第 1 条的副产物处理。

**请评判**：`supplement_matrix` 是否确实难以拆分（比如它串联了一大串先后依赖的步骤）？如果是，长期策略应该是拆函数还是拆文件？

---

### 7. 中文判据/断言/文案散落在 20 个核心模块

**主张**：中文字符串最多的前 20 个 `core/` 模块各含 2000+ 中文字符，合计近 6 万，里面混着提示词、门禁判据、断言模板、失败分类文案、用户提示。

**建议**：做成 `core/vocab/` 按用途分文件（`prompt/`、`criteria/`、`assertions/`、`messages/`）。**先只搬"改一次牵动多处"的几类**（断言模板、门禁判据、失败分类），提示词等第 1 条稳定后再说。

**请评判**：按用途拆会不会导致"一个断言规则被拆到 3 个文件"？有没有更保守的做法（比如只做只读的索引，不物理拆文件）？

---

### 8. 测试缺分层 marker

**主张**：`tests/` 无 `pytest.ini` / `pyproject.toml` / `setup.cfg` 的 marker 定义哲学，36% 的测试文件引用真实项目名，没有 `slow` / `real_projects` / `unit` 的分层。

**建议**：加 3 个 marker + `--strict-markers`，日常迭代跑 `pytest -m "not real_projects"`。

**请评判**：现有测试里有没有已经依赖"全量跑才成立"的隐性约束（比如某些测试必须靠排序/先后才通过）？如果有，分层会不会破坏它？

---

### 9. （补充）硬编码项目名残留在 scripts/

**主张**：`core/`、`web/` 已是 0 处，但 `scripts/verify_delivery_generality.py`（6 处）、`data_factory.py`（4 处）、`diagnose_failures.py`（3 处）仍硬写真实项目名。

**建议**：通用工具只接受 `--project` 参数；专门针对某项目的验收脚本放 `scripts/acceptance/<项目>.py`。

**请评判**：这是不是伪问题——那些脚本本来就是"只服务那一个项目"的，放在通用工具目录里才算问题？

---

## 已有但不在这张表里的（不要重复提）

以下内容已在 `docs/待优化清单.md` 中量化评估并明确完成或证伪，**不要作为建议重复提出**：A1–A5、B1–B4、C1 枚举采集代码侧、D2、D3、E 组接口/性能用例、F 组（G9、G10、V9 判据）。

## 输出格式

请按这个结构输出：

1. **复核结论总表**：9 条里，成立 / 部分成立 / 不成立，各附一句理由
2. **证据纠错**：哪些"证据"你复核后发现与事实不符（附你看到的实际代码/行号）
3. **遗漏**：这份意见表明显漏掉、但你在阅读中发现的值得优化的点（最多 3 条，每条附证据）
4. **排期建议**：如果你有不同意见，给出你的排序和理由
5. **最终结论**：直接采纳 / 部分采纳（列出）/ 不采纳，一句话说明

--- 复制结束 ---
