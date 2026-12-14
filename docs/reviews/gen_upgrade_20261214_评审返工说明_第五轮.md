# 第五轮评审返工说明（收口轮 · 2026-12-14）

> 结论：**三次连跑 3/3 达标**。根因（第四轮只钉死一半的那一半）已闭合：
> postprocess 链三处自行存盘绕过了写盘前的 prepare，重拍又把大纲/判重/检索行冲掉。
> 本轮全部收编到一个出口，并用 AST 门禁钉住。数字全部出自 `data/eval/gen_upgrade/rework6/`。

## 1. 返工 1：收编 postprocess 写盘

| 写盘点 | 原状 | 现在 |
|---|---|---|
| `scripts/repair_six_dims.py::write_delivery` | `wb.save(path)` | `write_meta.save_delivery(wb, path, cases, meta)`（带 project） |
| `scripts/case_gap_fill.py::append_xlsx` | `wb.save(path)` | 同上，带 project |
| `scripts/refresh_selfcheck.py::refresh / refresh_derived` | `wb.save(path)` ×2 | 同上；且**先 `prepare` 再统计再存盘** |
| `core/agents/case_agent/write_meta.py` | 无 | 新增 `save_delivery`：唯一出口，内部 `prepare`（meta 装配 + `pre_fill` + 大纲登记）后再存 |

门禁：`tests/test_delivery_write_gate.py` 用 AST 扫描
`postprocess.py / case_gap_fill.py / repair_six_dims.py / refresh_selfcheck.py`，
出现裸 `<obj>.save(...)` 直接失败；另有 `test_save_delivery_runs_prepare_first` 钉住「先补全后存盘」。

**顺带挖出的第二个真因**（traceback 栈顶六帧一次跑定性）：

```
postprocess.py:162（wording 阶段）→ repair_six_dims.py:119 → save_delivery   n=27 fill=0 have=0
```

`pre_common.common_block` 把重复的环境/账号/入口描述收进公共前置块后，每行前置被清空，
审计 D 逐行读前置 → 恒 0/2（实测 have=0/27）。修法：去重后 `pre_fill.fill` 只补回那四要素行
（公共块仍保留，重复描述不回流）。

## 2. 返工 2：gapfill 决策

- 默认**关**：`scripts/postprocess.py::_gapfill_on()` 只有 `TESTPLATFORM_GAP_FILL=1` 才真跑；
  关闭时该阶段日志写「跳过：未覆盖自动补用例默认关闭（…需带 req_id）」，缺口名字留在自检页。
- 开启时追加必须经漏斗（`append_xlsx` → `save_delivery`），补的用例需带 `req_id` 映射；
  无映射的追加不接受（沿用 backlog F1 口径）。
- 已写进 `README.md`「第五轮」段与 `docs/PROJECT_PROMPT.md` 口径 1~3。

## 3. 返工 3：自检页三行常驻

`rework6` 三次交付稿「说明与覆盖自检」实际行（原文摘录）：

| 轮次 | 测试点大纲 | 疑似重复 | 前置要素覆盖 |
|---|---|---|---|
| r6a（25 条） | TP 总 6 / 已覆盖 5 / 未展开 1：TP-04 | 0 对（去重前 25 / 去重后 25） | 无缺项行（0 缺） |
| r6b（27 条） | TP 总 6 / 已覆盖 6 / 未展开 0 | 0 对（去重前 27 / 去重后 27） | 无缺项行（0 缺） |
| r6c（27 条） | TP 总 1 / 已覆盖 1 / 未展开 0 | 0 对（去重前 27 / 去重后 27） | 无缺项行（0 缺） |

RAG 状态三轮均「命中 1 篇：4.2.1（1）功能描述」。文件内补全条数：25/25、27/27、27/27
（`grep "账号与角色："` 逐行计数）。

## 4. 验收对照（决定项）

| 项 | 要求 | r6a | r6b | r6c | 结论 |
|---|---|---|---|---|---|
| 可交付判定 | ≥conditional | conditional | conditional | conditional | **3/3** |
| 审计 D | 2/2 | 2/2（无扣分行） | 2/2 | 2/2 | **3/3** |
| 前置四要素 | 0 缺 | 0 缺 | 0 缺 | 0 缺 | **3/3** |
| 大纲已登记 | 是 | TP 6 条已登记 | 是 | 是 | **3/3** |
| 判重行在页 | 是 | 0 对 | 0 对 | 0 对 | **3/3** |

审计总分：19/20、19/20、18/20（诊断参考，未改阈值）。空步骤 0、语义残留 S1/S2/S4 全 0。

其他门：干净环境 `env -u PYTHONPATH .venv/bin/python -m pytest tests -q -p no:randomly`
→ **3013 passed / 2 skipped / 0 failed**；`scripts/verify_generality.py` → 电商订单 6/6、支付交易 5/5、
审计违规 0；`scripts/gold_regression.py` → Y 21/21 = 100%、N 判住 6/8、未退化。

归档：`data/eval/gen_upgrade/rework6/r6a/`、`r6b/`、`r6c/`（各含交付稿 + run.log）。

## 5. 交付与回滚

- 提交 `6adddcb`（漏斗 + gapfill 开关 + 门禁测试 + 文档），上一轮 `d388c98` / `106fff0`。
- 回滚：`git revert 6adddcb`；或单独回滚 gapfill 开关把 `_gapfill_on` 默认改回 True（不建议，
  与 backlog F1 冲突）。
- 数据安全：本轮只写 `data/eval/` 临时区，未动 `data/projects/` 真实项目；阈值一个没动。

## 6. 展望（本轮不做）

流式已通（阶段 1 A 组），**下一步回到原 P0：补 B/C 组 A/B**——官方 deepseek 端点、开思考
（thinking 模板按厂商配）两组，记录耗时/输出 token/空心句/规则覆盖，选最优写回 `chain`。
理由：生成稳定之后，质量天花板是模型能力，不是脚手架。
