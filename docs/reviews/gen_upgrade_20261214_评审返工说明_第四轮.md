# 第四轮评审返工说明（2026-12-14）

> 结论先说：**验收未达标（0/3 达标，1/3 只过了一半）**。本轮四项改动代码已落，
> 单测全绿，但「三次跑全部 conditional 以上 + 前置四要素 0 缺 + 大纲不再未登记」
> 这条验收线没跨过去。下面把所有数字和证据放在归档路径上，不粉饰。

## 1. 本轮改了什么（一支提交 `106fff0` + 去调试 `8343d9c`）

| # | 改动 | 文件 | 要点 |
|---|---|---|---|
| ① | 单一写盘漏斗 | `core/agents/case_agent/write_meta.py`（新）、`core/agents/case_agent/spec_io.py`、`web/app2.py` | `write_workbook` 入口只调一次 `prepare(cases, meta)`：装配 meta（project/requirement/scope_keys/source_doc/version + RAG 缓存）→ `pre_fill` → 大纲标记。`assemble` 只在 meta 非空时补上下文，避免测试互相污染（早一版空 meta 也注入，`test_sheets_v32_delivery` 红过）。`_append_case` 旁路写盘改传 `context_meta()` |
| ② | 大纲在写入口现算 | `core/agents/case_agent/write_recover.py::ensure_outline`、`tools_io.py` | `write_cases` 落库前，按勾选章节从 `prd_baseline_chapters` 直接 `test_outline.build` 登记 TP，不再依赖模型是否先 `read_chapter` |
| ③ | 跨批疑似重复 | `write_recover.py::dup_pairs / dup_row`、`sheets_selfcheck.py` | 标题归一化同题 + 场景操作对象重合 ≥2 判重；自检页一行「疑似重复 N 对（去重前 X / 去重后 Y）」，只报不删 |
| ④ | 证据与测试 | `tests/test_rework3_20261214.py`、`tests/test_ui_exec_decode.py`、上一轮报告 | 用 r3g 现场 8 条被拦用例回放，断言「留下+留档=总数守恒」；删掉 `test_env_inherits_os_environ` 里依赖父进程 `PYTHONIOENCODING` 的断言；更正上一轮报告把 r4c 清单误写成 r4h 的那句 |

验证：`env -u PYTHONPATH .venv/bin/python -m pytest tests -q -p no:randomly` → **3011 passed / 2 skipped**；
单文件行数闸 0 违例（`write_recover.py` 134 行、`write_meta.py` 69 行、`spec_io.py` 397 行）。

## 2. 验收对照（`data/eval/gen_upgrade/rework5/`）

| 轮次 | 可交付判定 | 审计 D 前置可复现 | 前置要素覆盖 | 测试点大纲 | 疑似重复 |
|---|---|---|---|---|---|
| r5a（27 条） | conditional | —（无 D 行 = 2/2） | 无缺项行 | **未登记** | 无 |
| r5b（32 条） | reject | 0/2 | 账号 26 缺 / 数据 32 缺 / 入口 28 缺 | **未登记** | 无 |
| r5c（33 条） | reject | 0/2 | 账号 26 缺 / 数据 30 缺 / 入口 29 缺 | **未登记** | 无 |

- 判据要求「3/3 全订」→ **实际 0/3**（r5a 只是 conditional，且大纲仍未登记）。
- 归档：`data/eval/gen_upgrade/rework5/r5a/`、`r5b/`、`r5c/`（各含交付稿 + run.log）。

## 3. 没达标的原因（已钉死的证据 + 未钉死的假设）

**已钉死**：

1. 写盘漏斗本身**是生效的**：直调 `write_workbook(cases, path, meta={"project": ...})` 能补齐四要素；
   整轮跑里 `/tmp/sp_fill3.log` 记录最后一次写盘 `n=27 fill=4`。
2. 但交付稿 `【_eval_gen_upgrade】-UI测试用例-20261214-运踪授权-27.xlsx` 里 **33 行、0 条补全**
   （`grep "账号与角色："` 计数 = 0），生成器自报却是「用例=27」。
   → **有写盘之后的再写者，把行数从 27 改到 33，并回落到无补全版本**。
3. 该再写者不经过 `spec_io.write_workbook`：整轮跑只产生 4 次 prepare 日志（14/13/25/27），
   没有 33 那次。剩余裸写盘点：`core/generator/case_semantics_fix.py:318`、
   `core/generator/audit_backfill.py:271`、`web/quality_repair_hook.py:30`（只改预期列）、
   `scripts/boundary_fill.py` 的 `repair_six_dims.write_delivery`（脚本自写盘，注释里自己承认「不过 spec_io」）。
4. 大纲：`ensure_outline` 在 `write_cases` 入口被调用了，但交付稿仍「未登记」——
   说明交付稿的 meta 不是由这条链产出（与第 2 点同因），或 `outline_registered` 被后写者覆盖。

**未钉死（下一轮第一步，别重复猜）**：究竟哪一处再写者改了行数。建议做法是给
`store.save_case_file` 与三处裸 `wb.save(path)` 各加一行「谁调的」写日志（`traceback` 栈顶两帧），
一次跑就能定性；在此之前不建议再改补全算法。

## 4. 回滚点

- 本轮代码全部在 `106fff0` 与 `8343d9c`；要退回上一轮：`git revert 8343d9c 106fff0`。
- 上一轮稳定点 `0fe40d3`（第三轮，r4f 曾达到 conditional + D 2/2）。
- 生成器侧无破坏性改动：`write_meta.assemble` 对空 meta 直接返回，导出/临时文件行为不变。

## 5. 明确没做的（避免下次重复踩）

- 没有为了让 D 过闸去调判定阈值（`delivery_verdict` 阈值未动）。
- 没有为过门禁删 `audit8`、没有改 `data/projects/` 真实数据；本轮全部在 `data/eval/` 临时区。
- 疑似重复只报不删（删错比多一条更贵），去重前后条数写在同一行供人工取舍。
