# 同端点模型链 A/B 报告 v2（A 基线 / B 开思考 / C 开思考+大单元 / D0 TP 逐点展开）· 2026-12-14

> 章节固定 4.2 FR-UCA-002 运踪授权（4.2.1~4.2.10），项目 `_eval_gen_upgrade`，端点固定
> `opencode_go:deepseek-v4.1-flash`（未接官方 DeepSeek API）。每组连跑 2 次。
> 归档：`data/eval/gen_upgrade/ab2/r1|r2/`（A/B/C）、`data/eval/gen_upgrade/ab2/rD0_r1|rD0_r2/`（A0/D0）。
> 汇总表：`ab2/report.md`、`ab2/report_D0.md`（`scripts/ab2_report.py` 生成）。

## 0. v2 更正（v1 的三处错误，先认）

| # | v1 写法 | 实际 |
|---|---|---|
| 1 | 「用例」列把模块 sheet 与「全链路用例」加总（41 条 = 26 模块 + 15 CH），于是得出「B r2 少产 14 条」 | **条数口径改为模块 / CH 分列**。B r2 模块 27 ≥ A 的 25/26，**没有少产**；落差全在 CH=0。v1 的「B 少产 14 条」结论**删除** |
| 2 | 「ab 不含 postprocess，所以前置补全 0/N」 | ab **会**跑 postprocess（日志有 `[后处理·refresh] 自检 54 行`）。0/N 的真因是 ab 命令没设 `TEST_PLATFORM_PROJECTS_DIR`，评估项目副本下没有 `config/env_profile.json` → 环境档案读不到，补全无从下手 |
| 3 | 「开思考不提质」只给结论 | 现由**成本 + 规则覆盖**支撑（见 §2），并与「条数」解耦：条数上 B 不比 A 少 |

## 1. 对照表（v2 口径：模块条数 / CH 条数分列）

| 组 | 配置 | 墙钟(s) | 输出token | 模块 | CH | 空心 | 规则 | 审计 | 未覆盖需求 | 未展开TP |
|---|---|---|---|---|---|---|---|---|---|---|
| A 基线 | 关思考+unit4500+max16000 | 108.6 / 105.6 | 10.4K / 9.7K | 26 / 25 | 15 / 16 | 0 / 0 | 8/9 / 7/9 | 16 / 16 | 6 / 9 | 17 / 21 |
| B 开思考 | 同 A，去关思考参数 | 326.9 / 314.9 | 33.7K / 38.4K | 26 / **27** | 15 / **0** | 0 / **1** | 8/9 / 6/9 | 16 / 17 | 6 / 11 | 17 / 27 |
| C 开思考+大单元 | B+unit12000+max32000 | 540.2 / 485.2 | 50.5K / 39.3K | 27 / 26 | 22 / 25 | 0 / 0 | 6/9 / 6/9 | 16 / 17 | 17 / 14 | 27 / 5 |

A/B/C 三组八个单元格里，模块条数 25~27、规则 6~8/9、审计 16~17 —— **质量维度上没有一组明显更好**；
差别全在成本：B 墙钟 3 倍、输出 token 3.5 倍；C 墙钟 4.8 倍、token 4~5 倍，且每轮各有 1 个 >150s 请求。

## 2. 结论：不写回，维持 A（`config/models.json` 不动）

- **成本**：B/C 多烧 2.4~4 万输出 token（订阅按 token 计费），墙钟 3~4.8 倍。
- **规则覆盖**：A 7~8/9，B 6~8/9（未占优），C 6/9（更差）；C 的未覆盖需求 14~17 条也高于 A 的 6~9。
- **条数**：B 27 = A 25/26，不构成「提质」证据。
- **思考能跑通**：B 组正文非空（历史「思考吃满 token 正文为空」只在非流式+16000 下复现）。
  真要开：max_tokens 提到 32000、unit 保持 ≤4500（C 证明大单元+思考掉规则覆盖）、接受 3 倍墙钟。

## 3. 补实验 D0：TP 逐点展开（默认已开）

前提修正：先跑 A0（同 A 配置 + `TEST_PLATFORM_PROJECTS_DIR` 指向评估副本，补全能读到环境档案）作基线。

| 组 | 墙钟(s) | 模块 | CH | 空心 | 规则 | 判定 | 审计 | 前置补全 | 未覆盖需求 | 未展开TP |
|---|---|---|---|---|---|---|---|---|---|---|
| A0 r1 | 137.3 | 27 | 17 | 0 | 7/9 | conditional | 18/20 | 27/27 | **17** | 20 |
| A0 r2 | 101.3 | 25 | 12 | 0 | 7/9 | conditional | 19/20 | 25/25 | **12** | 20 |
| D0 r1 | 128.4 | 27 | 12 | 0 | 7/9 | conditional | 19/20 | 27/27 | **10** | 20 |
| D0 r2 | 122.5 | 26 | 14 | 0 | 5/9 | conditional | 18/20 | 26/26 | **8** | 17 |

**v3 降级**：本节只能说明「软覆盖缺口数下降（17/12 → 10/8）」，**不是**真覆盖提升 ——
`_rule_coverage` 是 4 字子串近似，六条 P0 规则逐条抽检见 §6，D0 不达标 → **默认已改回关**。
（旧结论「D0 有提质已默认开启」作废。）

实现：`core/generator/test_outline.py::render` 里一行硬要求（「每个 TP 至少 1 条用例、备注以 TP-xx 开头」），
只在读章节的工具返回里出现、**不进 system prompt**（§0.5 形式闸：SYSTEM_PROMPT token 不变）；
关闭时提示词逐字不变。回归见 `tests/test_outline_determinism.py::test_render_tp_expand_default_on_and_switchable`。

## 4. 登记：B r2 的 CH sheet 为何是空的

- 日志只有 `[全链路] 跳过：未产出用例`，没有更细的原因（原实现只写 `stats.reason`）。
- 同配置复跑一次：`raw 28 / kept 21` 正常出链路用例 ⇒ **偶发空返回或解析失败**，不是超时、不是端点拒绝思考。
- 已改：跳过日志补 `原文 N 条 / 闸门留下 M 条`（`web/chain_hook.py`），下次能一眼分清「模型没写」还是「闸门全砍」。
- 遗留：CH 生成没有重试，偶发一次就整张 sheet 缺失，建议下一轮加一次重试（本轮未做，避免扩大改动）。

## 5. 复跑命令（含本轮更正的环境变量）

```bash
# A/B/C 三组（评估副本，补全能读到环境档案）
TEST_PLATFORM_PROJECTS_DIR=$PWD/data/eval/gen_upgrade/ab2/eval_projects \
env -u PYTHONPATH .venv/bin/python scripts/ab_gen_upgrade.py \
  --project _eval_gen_upgrade --chapters 4.2.1,4.2.2,4.2.3,4.2.4,4.2.5,4.2.6,4.2.7,4.2.8,4.2.9,4.2.10 \
  --rule-chapter 4.2.6 --out data/eval/gen_upgrade/ab2/r3 \
  --only A_now_stream,D_main_thinking_on,C_big_context,D0_tp_expand
# 两轮汇总
env -u PYTHONPATH .venv/bin/python scripts/ab2_report.py data/eval/gen_upgrade/ab2 r3,r4
```

- 组名映射：`A_now_stream`=A；`D_main_thinking_on`=B 开思考；`C_big_context`=C；`D0_tp_expand`=D0（自动带 `TESTPLATFORM_TP_EXPAND=1`）。
- 评估副本必须整目录含 `config/`（本轮从真实项目拷了 `env_profile/chapter_scope/baseline_alias/vocab_alias`）；
  只拷 cases 会重演「补全 0/N」。
- 口径：模块条数只数表头含「用例标题」的 sheet 且排除 `CH-` 行；规则覆盖仍是诊断口径（`_rule_coverage`）。


## 6. v3 定向修正（2026-12-14 晚）

### 6.1 计量同源
- `scripts/ab_gen_upgrade.py::_run` 产物定位改走 `core.project_config.project_dir()`（兼容
  `TEST_PLATFORM_PROJECTS_DIR`），条数/覆盖由 `_measure(xlsx)` 从 xlsx 直算，与 `ab2_report.py` 同口径（模块/CH 分列）。
- 修：产物挑选原来按文件名排序取最后一个，`…授权-2.xlsx` 排在 `…授权.xlsx` 前面，**第二组会归档成第一组的文件**
  （rD0v2 首跑实测 md5 相同）→ 改按 mtime 取最新。
- 已重算旧归档 json：`ab2/r1`、`ab2/r2`、`ab2/rD0_r1`、`ab2/rD0_r2`（`--recompute` 子命令，用归档 xlsx 重算）。

### 6.2 D0 验真（ab2/rD0v2，A0/D0 各连跑 2 次）
| 组 | 轮次 | 墙钟(s) | 模块 | CH | 规则命中(9) | 判定 | 审计 | 软覆盖缺口(未覆盖需求) |
|---|---|---|---|---|---|---|---|---|
| A0 | rD0v2_r1 | 126.9 | 27 | 16 | 6/9 | conditional | 19/20 | 10 |
| A0 | rD0v2_r2 | 116.4 | 27 | 16 | 5/9 | conditional | 19/20 | 10 |
| D0 | rD0v2_r1 | 116.4 | 25 | 18 | 6/9 | conditional | 20/20 | 8 |
| D0 | rD0v2_r2 | 105.9 | 25 | 16 | 7/9 | conditional | 19/20 | 10 |

**结论：软缺口两轮未同降（r2 10→10）；真覆盖见下不达标 → `TESTPLATFORM_TP_EXPAND` 默认保持 0（关）**，
`core/generator/test_outline.py::render` 回到「设 `1` 才加那一行」，回归测试同步改成默认关。

### 6.3 六条规则真覆盖抽检（脚本 `ab2/rD0v2/verify_six_rules.py`）
口径：只看**预期结果**里的可观测行为（步骤/标题出现关键词不算；首版把「勾选通知渠道 → 点提交」误算成
通知发送、「勾选复选框」误算成多选车牌，已收紧）；xlsx 10 列里**没有 req_id 列**，所以这里是关键词 +
逐条人工看步骤/预期的抽检，不是台账自动映射 —— 这一点如实记。

| 规则（PRD 出处） | A0 r1 | A0 r2 | D0 r1 | D0 r2 |
|---|---|---|---|---|
| 多选车牌（4.2.3/4.2.6「车牌号多选…每车生成一条授权」） | ✗ | ✗ | ✗ | ✗ |
| 到期失效（4.2.6「授权状态根据授权效期自动判断」） | ✗ | ✗ | ✗ | ✓ CH-013 |
| 导出（4.2.5「导出走导出中心异步任务」） | ✓ UI-023 | ✗ | ✗ | ✗ |
| 批量复制（4.2.5/4.2.6「复制追踪号/批量」） | ✓ | ✓ | ✓ | ✓ |
| 通知发送（4.2.1/4.2.6「授权生效后产生平台消息/短信通知」） | ✓ CH-001/002 | ✗ | ✗ | ✗ |
| 永久效期（4.2.3/4.2.6「截止时间留空表示永久」） | ✓ | ✓ | ✓ | ✓ |
| **合计** | **4/6** | **2/6** | **2/6** | **3/6** |

真覆盖 D0 未达 ≥4/6（2/6、3/6）且 A0 两轮也大多不到位 ⇒ 维持关；「多选车牌」「导出」「通知发送」
在两组里的裸漏是生成本身的问题，登记为下一轮质量缺口（不是 D0 能治的）。

### 6.4 附带：全链路空返回重试
`web/chain_hook.py::maybe`：模型空返回（`raw == 0`）重试一次，撞闸门（`raw>0 / kept=0`）不重试，日志记「重试一次」；
回归 `tests/test_chain_hook.py::test_empty_return_retried_once`。C 组 TP 批次 scope 合并本轮未做（登记）。

### 6.5 归档
`data/eval/gen_upgrade/ab2/rD0v2/{rD0v2_r1,rD0v2_r2}/`（每组 xlsx+json+log）、`rD0v2/report_D0.md`、`verify_six_rules.py`。
