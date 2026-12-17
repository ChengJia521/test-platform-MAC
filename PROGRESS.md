# 功能用例质量提升 · 总进度

> 维护规则：每轮交付提交后，由执行方更新本文件；不依赖评审账号。方案与验收规格的原文一并存档到本仓库，避免只存在于外部路径。
> 最后更新：2026-12-17（Asia/Shanghai）

## 当前阶段

- 主线：PRD → 功能用例质量提升（方案见 `docs/superpowers/plans/2026-12-16-functional-case-quality.md`）。
- 当前节点：**3A-R1 第一批已完成并提交，等待评审**；尚未进入第二批、3A-R2、3B。
- 仓库 HEAD：`cf97f44 fix(3a-r1): 行数覆盖判定归属与超限策略修复，阻止误判与重复补全`

## 已完成

| 阶段 | 内容 | 提交 | 证据 |
|---|---|---|---|
| 第 0/1 轮 | 权限拒绝方向修复（`pre_fill`） | `17f2e95`、`b701d33` | `data/eval/gen_upgrade/functional_case_quality_20261216/report.md` |
| 3A-R1 冻结 | 112 项验收样本 + 独立基线验证器 | `4d56bf5`、`c9c65b4`、`5b25877` | `.../round3a_r1_freeze_20261217_141515/REPORT.md` |
| 3A-R1 V1.1 | 样本纠正、基线偏差清单 | `b4b991b` | `.../round3a_r1_v11_20261217_145025/REPORT.md` |
| 3A-R1 第一批 | 行数输入归属、超限策略、补全与幂等修复 | `cf97f44` | `.../round3a_r1_impl_batch1_20261217_155243/REPORT.md` |

（`...` 指 `data/eval/gen_upgrade/functional_case_quality_20261216/`，该目录在 `.gitignore` 内，仅本机保留。）

## 下一步

1. 等评审方按 V1.1 验收 3A-R1 第一批（A01–A18 与四组真实数据回放）。
2. 通过后再决定是否进入第二批 / 3A-R2 / 3B；不提前扩范围。
3. 遗留：`ci_gate.py` 的“全量通过率”因 `runs` 下缺少真实全量运行的 `result.json` 仍失败，属既有环境数据缺失。

## 验收规格存档

- 3A-R1 V1 规格已从仓库外 `~/.codex/visualizations/2026/12/17/01a2822d-b542-7ce3-bf53-951b30a814f2/3A-R1-V1.md` 原样归档到仓库内 `docs/superpowers/specs/2026-12-17-3A-R1-V1.md`，SHA-256 `4f4506edcbccec22db5c2c940ad66f9e9bd6fa490608b9b257430f8f72b0b636`（与原文件一致）。
- 冻结样本：`tests/fixtures/threshold_coverage_v1.json`；独立验证器：`tests/test_threshold_coverage_baseline.py`。
