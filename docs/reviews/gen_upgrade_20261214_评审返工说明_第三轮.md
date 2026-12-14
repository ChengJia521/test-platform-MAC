# 第三轮评审返工说明（2026-12-14）

口径：目标 = 用例生成的真实可用性（用户原话），本文件所有数字都出自持久归档
`data/eval/gen_upgrade/rework4/r4*/`（每目录含 `*.run.log` + 当次 `*.xlsx`）。

## 一、改了什么（按返工项）

| 返工项 | 落点 | 做法 |
|---|---|---|
| 1①单元失败进判定 | `core/generator/delivery_verdict.py` | `verdict(..., failed_units=)`：有单元没产出→压到 conditional 并点名；全部没产出→reject。`row()` 透传，自检页判定行与「未生成单元」行同源（`meta["missing_units"]` 现在随文件落：`web/case_batches.py` 合并写盘时带上） |
| 1②整批被拦进恢复路径 | `core/agents/case_agent/write_recover.py::split_by_gate` + `tools_io.write_cases` | 检查点三问拦全批时逐条分拣：能过的落盘、不过的留档进自检页「未落盘用例」（编号+规则+原因）并回给模型改哪条；不再 `return` 整批丢弃 |
| 1③单元追踪不同步 | `web/case_batches.py` | 异常块若已写进草稿，用 `tools_io.current_cases()` 按「部分产出」合并，条数与文件一致（不再「2of2 未产出但产物有条数」） |
| 2 meta 单一来源 | `web/case_supplement.py` | 补全矩阵重写工作簿时继承 `scope_keys/requirement/chapters` 与 `rag`，分母与台账同数 |
| 3 大纲通电 | `tools_io.set_outline/get_outline` + `tools_meta.meta` | 加进程级兜底 `write_recover._OUTLINE`（ToolNode 线程池里 ContextVar 传不过去）；真没大纲时自检页写「大纲未登记」，不再空真写成全覆盖 |
| 4 测试确定性 | `tests/test_ui_exec_decode.py` | `monkeypatch.setenv("DETERMINISM_PROBE")` 显式注入，干净 `env -u PYTHONPATH` 下可复现 |
| 5 前置要素级补全 | `core/generator/pre_fill.py` + `spec_io.write_workbook` | 按环境档案缺哪项补哪项（账号与角色/数据起始状态/环境与版本/入口路径），档案没写的不编；放在写出层是因为链路上有 5 个写盘点 |
| 附带 | `scripts/refresh_selfcheck.py` | 重拍时重算 `rag_status()`，否则整页重建把「命中 N 篇」冲回「未执行」 |

## 二、验证（数据全在归档目录）

- 全量单测：`env -u PYTHONPATH .venv/bin/python -m pytest tests -q -p no:randomly`
  → **3010 passed / 2 skipped**（含新增 `tests/test_rework3_20261214.py` 5 条：分拣保活、全拦留档、未生成单元降级、全单元失败 reject、补全不重复）。
- 通用性闸：`scripts/verify_generality.py` → 电商订单 6/6、支付交易 5/5、审计违规 0；
  `tests/test_no_new_hardcoded_vocab.py` 5 passed。
- 金标：`scripts/gold_regression.py` → Y 21/21、N 6/8，未退化。
- 同章节连跑（`--chapters 4.2.1…4.2.10`，项目 `_eval_gen_upgrade`）：

| 归档 | 耗时 | 条数 | 判定 | 审计 | D | 前置缺口 | RAG |
|---|---|---|---|---|---|---|---|
| r4a | 146.1s | 27 | reject | 17/20 | 未达 | 33 缺数据 | 未执行 |
| r4b | 137.2s | 27 | reject | 15/20 | 未达 | 28 缺数据 | 未执行 |
| r4c | 146.0s | 27 | reject | 16/20 | 未达 | 28 缺数据 | **命中 1 篇** |
| r4d | 141.8s | 27 | reject | 15/20 | 0/2 | 29 缺数据 | 命中 1 篇 |
| r4f | 134.1s | 27 | **conditional** | **18/20** | **2/2** | 无缺项行 | 命中 1 篇 |
| r4g | — | 31 | reject | 17/20 | 0/2 | 31 缺数据 | 命中 1 篇 |
| r4h | 137.5s | 33 | reject | 16/20 | 0/2 | 33 缺数据 | 命中 1 篇 |

  r4f 是「前置四要素补齐 + 判定 conditional + RAG 命中」三项同时达标的唯一一次；
  r4g/r4h 又退回缺项——**前置补全在不同写盘路径上不稳定**，见风险 1。
- 主干用例未随批次消失：**更正（第四轮复核发现原文写错了归档）**——「车牌号多选每车生成一条授权」
  「授权到期后状态自动变为已失效」这两条在 **r4c**（32 条）里，**r4h 只有「创建整车授权不生成
  追踪号 / 新增整车授权不展示轨迹字段」，没有多选与到期两条**。原文把 r4c 的清单写成 r4h，
  已按归档更正；两批的取证命令见 `data/eval/gen_upgrade/rework4/`。

## 三、遗留风险（未达标，如实列出）

1. **前置要素补全不稳定**（决定性风险）：`pre_fill` 在 `spec_io.write_workbook` 里生效
   （直接调用可验证，单测覆盖），但生成主链路 5 个写盘点中仍有路径把 `meta` 换成不带
   `project` 的版本，导致交付稿 33 条里 0 条被补。定位未完成，D 维在 r4f 之后回升到 0/2。
2. **测试点大纲仍「未登记」**：`test_outline.build` 对 4.2.x 实体章节能算出点（4.2.5 → 6 点），
   但生成链路里 `read_chapter` 的 `test_points` 未落到 `meta`；跨线程兜底已加，r4h 仍未见效，
   未确认是调用顺序（先写盘后读章节）还是 box 覆盖。
3. **整批被拦的恢复路径未经真机触发**：r3g 那次 8/8 被拦的现场未复现，目前只有单测证据。
4. **判定仍偏严**：r4h 33 条、审计 16/20 仍判 reject（缺口 8 点 + 流程 3/28），属判据阈值问题，
   本轮未动阈值（动阈值等于刷分）。
