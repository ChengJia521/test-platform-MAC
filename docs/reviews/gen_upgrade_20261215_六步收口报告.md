# 六步收口报告（外部架构评审裁剪版）· 2026-12-15

> 章节固定 4.2.1~4.2.10（`_eval_gen_upgrade`），模型链固定 `opencode_go:deepseek-v4.1-flash`（关思考+4500+16000+流式，未改 `config/models.json`）。
> 验收归档：`data/eval/gen_upgrade/final2/r1|r2/A_now_stream.{json,log,xlsx}`（同章节连跑 2 次）。
> 已被取代删除：`docs/reviews/gen_upgrade_20261214_AB2_模型链.md`（模型链结论保留在 `README.md` 四开关表与五阶段收口报告）。

## 1. 验收口径逐条

| 验收项 | 结果 | 证据 |
|---|---|---|
| 干净 pytest 0 failed | 3055 passed / 2 skipped / 0 failed | `env -u PYTHONPATH .venv/bin/python -m pytest tests -q -p no:randomly` |
| gold 规则尺不退化 | Y 21/21=100%，N 9/10（未退化；步4后复核） | `scripts/gold_regression.py` |
| 通用性闸 | 电商订单 6/6、支付交易 5/5，审计违规 0 | `scripts/verify_generality.py` |
| 权限用例≥1 或如实标执行受阻 | **部分未达标**：r1 权限用例 0 且无执行受阻标记；r2 权限用例 0，1 条（UI-020）备注已标「执行受阻：项目未登记该角色账号」 | final2 交付稿逐行核对；自检页「C 鉴权与角色：未触发（本批未产出该维度用例）」 |
| 两轮漂移率有数 | 有数：离线 `case_dedup.drift` 按用例编号对齐，模块 27 条可比、标题漂移 23 条（85.2%）、指纹漂移 23 条；链 CH 17 条可比、漂移 17 条（100%）。**注**：ab 驱动未设 `TESTPLATFORM_DRIFT_BASELINE`，自检页该行写「未设基线」；且 85%/100% 远高于任务给的基线 5/27，说明两轮生成场景不稳定 | 离线脚本对 final2 r1/r2 计算；`write_recover.drift_row` 需设环境变量才进页 |
| 契约低置信全标待确认 | 模块级达标：`tests/test_contract_view.py` 3 条通过（low→status=待确认、assertable=False）；**未接入交付稿/自检页**（只在 core 层聚合，无 GUI/落盘消费） | `core/generator/contract_view.py`、测试 |
| 升级前后（未覆盖需求 15+ → ≤8） | 归档基线 `data/eval/gen_upgrade/baseline` 未覆盖 8/75（并非 15+）；现 6~7/75 ≤8。**如实说明：归档里没有 15+ 的基线** | baseline 自检页 vs final2 r1/r2 |

## 2. final2 两轮实测（同章节，A_now_stream）

| 轮次 | 墙钟(s) | 调用数 | 输出 token | 模块用例 | 链 CH | 空心句 | 规则命中(9) | 未覆盖需求 | 流程覆盖 | 测试点大纲(总/覆盖/未展开) | 审计 | 判定 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| r1 | 131.5 | 9 | 10744 | 27 | 18 | 0 | 8/9（缺 导入 Excel 模板字段） | 7/75 | 3/28 | 86 / 25 / 61 | 19/20 | conditional |
| r2 | 143.6 | 10 | 12195 | 27 | 17 | 0 | 8/9（缺 导入 Excel 模板字段） | 6/75 | 2/28 | 86 / 24 / 62 | 19/20 | conditional |

- 前置四要素补全：模块 27/27；自检页「疑似重复 0 对（27/27）」「RAG 命中 1 条：4.2.1 （1）功能描述」。
- 维度终检两轮均报「PRD 要求 7 维，未覆盖维度：D 依赖」；待澄清 r1 7 问、r2 11 问；10 列格式未变。
- 归档路径：`data/eval/gen_upgrade/final2/r1/`、`data/eval/gen_upgrade/final2/r2/`。

## 3. 六步落地与提交

| 步 | 内容 | 提交 |
|---|---|---|
| 1 | 场景指纹 + 两轮漂移率 + 判重（只报不删）；维度 presence 终检（`dimensions.py`） | `1c894e9`、`73ddc87` |
| 2 | V15/V16 权限/角色硬校验 + 无账号执行受阻（`case_validity.py`、`exec_blocked.py`） | `7ccc1ba` |
| 3 | 契约视图统一对象（角色/控件/字段/状态/出处/置信度，低置信标待确认） | `d8b2300` |
| 4 | 规则台账多对多追溯（强/弱/未覆盖/不可页面验证） | `f5a8862` |
| 5 | JobContext 显式任务上下文 + 项目级锁；`_work` 句柄变量修复 | `a260cf4`、`6ccb2ba` |
| 6 | 收口门禁 + README/PROJECT_PROMPT 六步口径同步 | `0ef63f4`、本报告提交 |

## 4. 未达标/遗留（单列）

1. **权限用例**：两轮都没有生成显式权限/角色用例（C 维度未触发）；只有 r2 的 UI-020 因无账号在备注里标了执行受阻，r1 连该标记都没有。
2. **两轮漂移率**：实测 85.2%（UI）/ 100%（CH），远离基线 5/27；且只有在设置 `TESTPLATFORM_DRIFT_BASELINE` 时才写进自检页，本次验收归档未设，页内显示「未设基线」。
3. **契约视图**：仅 core 模块与单测，未接入生成链或自检页；低置信待确认目前不是交付稿上的可见标记。
4. **未覆盖需求下降**：归档基线是 8/75 不是 15+；现 6~7/75 只算不差，无法证明「从 15+ 降到 ≤8」。
5. **模型链/阈值未动**：`config/models.json` 未改（符合红线）；`unit_char_limit`、判定阈值保持原值。
6. `SESSION_STATE.md` 741 行 >150 约定，本轮只追加未压平（需用户确认）。

## 5. 回滚点

每步独立提交：`1c894e9`、`7ccc1ba`、`73ddc87`、`d8b2300`、`f5a8862`、`a260cf4`、`6ccb2ba`、`0ef63f4`，可按步 `git revert`。
