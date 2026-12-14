# 用例生成升级 · 第二轮评审返工说明（2026-12-14）

评审口径：A 持久复跑 / B 前置补全 / C RAG 真命中 / D 备注与大纲闭合 / E 元信息结构判据。
本文件每个数字都出自 `data/eval/gen_upgrade/rework3/` 下的归档产物（同名不覆盖，按 `--ver` 递增）。

## 一、结论表

| 项 | 评审要求 | 本轮结果 | 证据 |
|---|---|---|---|
| A 持久复跑 | 完整副本（含 `config/`）、章节连跑两次、按版本归档 | 已建 `data/eval/gen_upgrade/projects/_eval_gen_upgrade`（由 `data/projects/冷链物流综合平台` 完整复制，含 `config/env_profile.json`）；同一命令连跑 r3e / r3f / r3g，互不覆盖 | `rework3/r3e/`、`rework3/r3f/`、`rework3/r3g/`（xlsx + run.log） |
| B 前置补全 | D≥1/2、verdict≥conditional；仍 reject 要列 reasons | **D 1/2**、verdict **conditional**（修复前 D 0/2、reject） | `rework3/r3g/…-9.xlsx`「自检」页 |
| C RAG | 必须「命中 N 篇」或「已检索未命中」，不许「未执行」 | 显示 **已检索，未命中（本次生成无可检索的需求正文）**；命中态另有实证 | 归档 r3g（未命中态）+ 单测/探针（命中态，见下） |
| D 备注与大纲 | 保 TP、未展开点进自检页、≤80 字、串台与事实核对同口径 | 备注 `TP-xx` 保留、`MAX_NOTE=80`、自检页新增「测试点大纲」行；`scope_guard` 加「原文出现过→只算确认归属」 | `tests/test_rework_20261214.py`（8 条）、`note_slim.py` |
| E 元信息 | 按 FR 头表结构判，撤回裸词 | `doc_meta.is_fr_head_table` + `trace_match` 状态机整表跳过；裸词段已删 | 同上测试 `test_fr_head_table_structural_not_wordlist` |
| 收尾 | 全量 pytest、gold 回归、通用性闸、独立 commit | pytest **3005 passed / 0 failed / 2 skipped**；gold **未退化**（Y 21/21、N 6/8）；通用性双域 6/6、5/5、违规 0；提交 `3381d24` + 本轮 commit | 见「四、验证」 |

## 二、A：持久复跑（前置条件）

- 副本：`cp -R data/projects/冷链物流综合平台 data/eval/gen_upgrade/projects/_eval_gen_upgrade`，
  只清 `cases/ui`，`config/env_profile.json` 原样保留（base_url、login.url、账号角色、data_sets）。
- 生成命令（每次换 `--ver`，产物 `${ver}` 后缀递增，不覆盖同名）：
  ```
  env -u PYTHONPATH PYTHONIOENCODING=utf-8 \
    TEST_PLATFORM_PROJECTS_DIR=data/eval/gen_upgrade/projects \
    .venv/bin/python scripts/gen_cases.py --project _eval_gen_upgrade \
    --chapters 4.2.1,4.2.2,4.2.3,4.2.4,4.2.5,4.2.6,4.2.7,4.2.8,4.2.9,4.2.10 --ver r3g
  ```
- 坑：`--chapters 4.2` 会被判「非功能章节」整章排除（4.2 只是 132 字的元信息表），必须点名 4.2.1~4.2.10。
- 归档：每次跑完 `mkdir -p rework3/r3x && cp <产物> <run.log> rework3/r3x/`。

## 三、B/C/D/E 改动清单

1. **项目根目录单一来源**（B 的前提）
   `core/project_config.project_dir()` 读 `TEST_PLATFORM_PROJECTS_DIR`；
   `core/ui/recon_env.py`、`core/generator/exec_blocked.py`、`core/ui/test_data_guard.py`、
   `core/ui/storage_state.py`、`core/ui/skip_rules.py` 全部改走它。原来硬拼
   `os.getcwd()/data/projects`，评估区读不到环境档案 → 前置只能退化成通用兜底。
2. **生成上下文跨线程可读**（B/C 共用根因）
   `tools_context` 的 ContextVar 在普通 `ThreadPoolExecutor` 里不复制，块线程与写盘线程
   拿到空 box；`set_context` 现在同时 `set_fallback(box)`，`ctx_box()` 读到空 box 补种子。
3. **前置「未登记」在落库时补**（B）
   `tools_io._archive` 调 `fix_preconditions(cases, _env_note_from_profile(project) or DEFAULT_ENV)`。
   以前只有 `delivery_pipeline` 那条路补，CLI/Agent 直写永远「未登记」。
4. **RAG 状态单一实现**（C）
   新增 `tools_meta.rag_status(project, requirement)`；`meta()` 与
   `web/case_supplement.py::supplement_matrix`（会整本重写交付 sheet，以前把 rag 覆盖掉）
   都调它。文档信息页只可能是：`命中 N 篇：…` / `已检索，未命中（…）` / `检索失败（XxxError）`。
   - 实锤过程：`META_DEBUG=1` 打印 box 键（含 project/requirement）→ 说明 `meta()` 已带 rag；
     再在 `sheets_v32_delivery` 打调用栈，发现第二次写盘来自 `web/case_supplement.py:231`，
     其 `merged_meta` 无 rag → 覆盖。
   - 命中态实证（单测/探针，非归档跑）：`rag_status("_eval_gen_upgrade", "4.2.1")`
     → `命中 1 篇：4.2.1 （1）功能描述`。
5. **备注瘦身保 TP 编号**（D）
   `note_slim` 新增 `_TP = TP-\d{1,3}`，截断时优先保 T/TP；超长先剥正文再加「覆盖 TP-…」尾巴。
   漏点进自检页新行「测试点大纲」：`未展开 N 个：TP-03、TP-05…`（`tools_io` 落库时写
   `outline_missing` → `tools_meta.meta()` → `sheets_selfcheck`）。
6. **串台核对与事实核对同口径**（D）
   `scope_guard.check`：控件在需求原文任意位置出现但不在本章节步骤行 → 归入 `weak`
   （确认归属），不再计「编造」。
7. **元信息表按结构判**（E）
   撤回 `doc_meta._META_TERMS` 里的裸词段；新增 `_FR_NO` + `is_fr_head_table(header, rows)`；
   `trace_match` 表格状态机：表头命中后遇「功能编号」行 → 整表按元信息跳过。

## 四、验证

```
env -u PYTHONPATH .venv/bin/python -m pytest tests -q -p no:randomly
→ 3005 passed, 2 skipped

env -u PYTHONPATH .venv/bin/python scripts/verify_generality.py
→ 电商订单 6/6、支付交易 5/5，审计违规 0

env -u PYTHONPATH .venv/bin/python scripts/gold_regression.py
→ 未退化（规则尺 Y 21/21、N 6/8）

env -u PYTHONPATH .venv/bin/python scripts/ci_gate.py
→ [4/5] 全量通过率 FAIL：runs 下没有 result.json（需先跑一次全量）；其余 3 项 PASS
```

## 五、未达标 / 遗留（明写，不粉饰）

1. **账号与角色 8 条缺**（审计 D 的另一半）：环境档案有「角色：平台运营」，但 8 条用例的前置
   只写了角色没写账号口径，`fix_preconditions` 只替换「未登记」，不补缺失要素。
   要真正到 D 2/2，需要「要素级补全」而不是「占位替换」。
2. **覆盖分母回流**：r3g 的自检页又显示「分母=整份需求」（应为本轮章节）。
   补全矩阵重写时也丢了 `scope_keys`，与 C 同一类「后写的 meta 覆盖前面的」问题，尚未修。
3. **RAG 只到「已检索，未命中」**：归档跑里 `requirement` 为空（CLI 未把正文传给
   supplement），查询词退化成「无可检索的需求正文」。要出「命中 N 篇」的归档稿，
   得把章节正文一路带到补全矩阵（同 2，一并修）。
4. **还有 4 处硬拼项目根**：`core/ui/menu_tree_top.py`、`core/ui/state_probe_values.py`、
   `core/intent_router.py`、`core/defect_push.py`。
5. **ci_gate 第 4 维**仍是旧账（需跑一次全量执行），非本轮引入。
6. **评审模型的语义尺度**只到 15/21，`review_model` 依旧不接线（阈值未定）。
