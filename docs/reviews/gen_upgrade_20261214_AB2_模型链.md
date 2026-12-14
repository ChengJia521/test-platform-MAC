# 同端点模型链 A/B（A 基线 / B 开思考 / C 开思考+大单元）· 2026-12-14

> 章节固定 4.2 FR-UCA-002 运踪授权（4.2.1~4.2.10），项目 `_eval_gen_upgrade`。
> 端点固定 `opencode_go:deepseek-v4.1-flash`，全程未接官方 DeepSeek API。
> 每组连跑 2 次取中位；原始数字与产物在 `data/eval/gen_upgrade/ab2/r1|r2/<组>.{json,log,xlsx}`。

## 1. 对照表（中位；括号内为两轮）

| 组 | 配置 | 墙钟(s) | 调用 | 输出 token | 用例 | 空心句 | 规则覆盖 | 审计 | 未覆盖需求 | 未展开 TP | >150s 单请求 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A 基线 | 流式 + thinking=disabled + unit 4500 + max 16000 | **107**（108.6/105.6） | 10~11 | 9.7~10.4K | 41 / 41 | 0 / 0 | 7~8/9 | 16/20 | 6 / 9 | 17 / 21 | 0 / 0 |
| B 开思考 | 同 A，去掉关思考参数（厂商默认开） | 321（326.9/314.9） | 8~9 | 33.7~38.4K | 41 / **27** | 0 / **1** | 6~8/9 | 16~17/20 | 6 / 11 | 17 / 27 | 0 / 0 |
| C 开思考+大单元 | B + unit 12000 + max 32000 | 513（540.2/485.2） | 7~8 | 39.3~50.5K | 49 / 51 | 0 / 0 | **6/9** | 16~17/20 | 17 / 14 | 27 / 5 | **1 / 1** |
| D 提示词增量 | C + 「按 TP 逐点展开」提示 | 未跑 | — | — | — | — | — | — | — | — | — |

「判定」列三组均为 `reject`、前置补全 0/N —— **不是模型链的问题**：ab 驱动只跑到生成
（`scripts/gen_cases.py`），不含 postprocess 的补全/重拍，D 维自然 0；横向比质量看审计分、
空心句、规则覆盖、条数就够。完整管线下的判定见 `rework6/`（三次全 conditional）。

## 2. 结论：继续用 A（不改 `config/models.json`）

1. **开思考不提质，只涨时间与额度**。B 组墙钟是 A 的 3 倍、输出 token 3.5 倍，审计 16→16~17、
   规则覆盖 6~8/9（不比 A 高），第二轮还少产 14 条并出现 1 条空心预期。
   C 组 4.8 倍时间换来 +20% 条数，但规则覆盖掉到 6/9 且每轮各有 1 个 >150s 请求，
   未覆盖需求从 A 的 6~9 涨到 14~17——**大单元把规则细节吃掉了**。
2. **空心正文的历史坑不再复现**：B 组思考开着、非流式 16000 预算下会「思考吃满 token 正文为空」，
   流式 + 同一预算下正文正常（r1 41 条、r2 27 条均为正常用例）。结论：那坑属于
   「非流式 + 预算小」，不是「端点不支持思考」。
3. **订阅额度**：opencode_go 按 token 计费（`opencode.billing_source=go`）。
   B/C 每轮多烧 2.4~4 万输出 token 却拿不到质量证据，A 组 1 万 token 出 41 条，性价比最高。
4. **因此 D 组不跑**：D 的前提是「B/C 证明开思考有提质」，实测未证明，跑了只是多花额度。

推荐写回（**当前配置都不用改**，保持）：

```json
"streaming": true, "unit_char_limit": 4500, "max_tokens": 16000,
"chain": ["opencode_go:deepseek-v4.1-flash", "glm:glm-4.5-air"],
"providers.opencode_go.thinking": {"param": "thinking", "disabled": {"type": "disabled"}}
```

若将来真要用思考：它能跑通（流式下正文不为空），但必须同时把 `max_tokens` 提到 32000、
`unit_char_limit` 保持 4500 以下（C 组证明大单元+思考会掉规则覆盖），并接受 3 倍墙钟。

## 3. 附带修复：大纲抽取确定性

`test_outline.build` 本身同输入同输出（已加 `tests/test_outline_determinism.py` 三条回归钉住），
真让 TP 数漂的是**登记路径**：

- 老 `ensure_outline` 只在「还没登记」时算一次，而 `read_chapter` 每读一章就覆盖一次登记，
  于是大纲=最后读到的那一章（r6a 6 条 / r6c 1 条）。
- 现改为按勾选章节顺序全量重算、统一编号 `TP-01…`；范围只命中 1 章而 KB 有多章时回落全章。

实测：A/B 两组四轮 TP 恒 27。**遗留**：C 组仍出现 27 / 10 两轮（分批子进程各自登记 scope，
最后一批覆盖；要彻底稳需按批次合并 scope_keys，本轮未做，登记为下一轮）。

## 4. 归档与复跑

```bash
# 每组一次（A/D 本轮名对应 A/B；C 为 C_big_context）
env -u PYTHONPATH .venv/bin/python scripts/ab_gen_upgrade.py \
  --project _eval_gen_upgrade --chapters 4.2.1,...,4.2.10 --rule-chapter 4.2.6 \
  --out data/eval/gen_upgrade/ab2/r3 --only A_now_stream,D_main_thinking_on,C_big_context
# 汇总两轮成表
env -u PYTHONPATH .venv/bin/python scripts/ab2_report.py data/eval/gen_upgrade/ab2
```

- 组名映射：`A_now_stream` = A 基线；`D_main_thinking_on` = B 开思考；`C_big_context` = C。
- 官方端点未用（余额 −0.05 CNY，`ab2/official_balance.json` 留证；且本轮硬约束禁用）。
