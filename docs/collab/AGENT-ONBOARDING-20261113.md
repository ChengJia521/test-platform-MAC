# Agent 环境同步清单（Mac 端 / 换 Agent / 新协作者必读）

> 写于 2026-11-13。起因：同一批规矩在本机写了多次仍被违反，换机器或换 Agent 后
> 必须能原样继承，否则等于没写。**读完本文再动代码。**

## 一、先跑一条命令

在仓库根目录：

```bash
python3 scripts/setup_agent_env.py
```

它做两件事：

1. `git config core.hooksPath .githooks` —— 启用提交闸门（**本地配置，clone 不会带过来**）
2. 把 `skills/` 下三个开发纪律 skill 同步到当前 Agent 的 skills 目录
   （自动探测 `~/.workbuddy/skills`、`~/.claude/skills`、`~/.codex/skills`，可用 `--dest` 指定）

自检（只读，不改任何东西）：

```bash
python3 scripts/setup_agent_env.py --check
```

**八项全 ✓ 才算装好**：`core.hooksPath` + AGENTS.md 四个小节 + 三个 skill 就位。
装完新开一个会话，让 Agent 重新扫描 skills 目录。

## 二、AGENTS.md 四个小节，各治什么病

| 小节 | 治什么病 | 硬约束 |
|---|---|---|
| §0 目标守恒与改动预算 | AI 悄悄把用户目标换成自己的指标 | 开工复述用户目标；过程指标不得升格为目标；动 `core/` 前声明「第 N 处」，N≥3 先问；一轮最多改 2 个文件 |
| §0.1 三个常驻开发纪律 | 没查清根因就改、没验证就说通过 | 见表下三行 |
| §0.2 提交闸门 | 改动范围悄悄膨胀 | 暂存 >2 文件拒提交；改 `core/` 无 `tests/` 拒提交 |
| §0.3 提交纪律 | 攒成大提交，问题定位不到单步 | 改完一处立刻 commit，一个提交只做一件事 |

§0.1 的三个 skill 铁律（不是参考资料，是触发即生效）：

| skill | 触发时机 | 铁律 |
|---|---|---|
| `systematic-debugging` | 任何 bug / 测试失败 / 异常行为，动手改之前 | 没查清根因不许提修复方案；只压症状=失败 |
| `verification-before-completion` | 说「完成/修好/通过」、提交、发 PR 之前 | 本轮没跑过验证命令，不许声称通过；证据先于断言 |
| `writing-plans` | 多步任务需求已明确、动代码之前 | 先出 bite-sized 计划（改哪些文件、名字、靠哪条测试证明），再动手 |

## 三、2026-11-13 真实踩过的坑（Mac 端不要再犯）

1. **目标漂移（最严重）**：任务原本是「拿冷链练手 + 沉淀跨项目经验」，被实际执行成
   「让 20 条用例通过数尽量高」，并用自己的指标汇报——用户从产出看不出目标已被换掉。
   根子在于：过程指标（通过率）悄悄升格成了目标。
2. **深层重构**：为修一条用例失败，一天内连续改了 8 个底层模块（菜单导航、断言规则、
   下拉定位、别名表等），违反「最小改动 / 未经同意不许深挖底层」。
   正确姿势：**只有「框架阻断型」失败才动代码，一次一处，改完立刻复跑**；业务层、
   用例层失败只登记，不进代码。
3. **攒提交**：改 8 个文件才提交一次。后果：出问题分不清哪一步引入的、范围膨胀后无法
   回滚单点、改动预算检查形同虚设。
4. **闸门自身的 bug**：`pre-commit` 钩子**不接收参数**（带消息文件参数的是
   `prepare-commit-msg`），原写法 `MSG_FILE="${1:-}"` 恒为空 → `[approved]` 豁免永远
   读不到 → 带豁免的提交被误拦。修法：回退读 `$(git rev-parse --git-dir)/COMMIT_EDITMSG`。

## 四、验收自检

```bash
# 1) 装配状态
python3 scripts/setup_agent_env.py --check

# 2) 闸门真的会拦（造 3 个临时文件，期望被拒且 HEAD 不变）
for f in a b c; do echo x > _ht_$f.txt; done
git add _ht_a.txt _ht_b.txt _ht_c.txt
git commit -m "闸门测试"      # 期望输出「✋ 提交被拦」
git reset -q HEAD -- _ht_*.txt && rm -f _ht_*.txt
```

## 五、注意事项

- `.githooks/` 已入库，但 `core.hooksPath` 是**本地配置**：每次换机器都要跑一次装配脚本。
- 豁免标记 `[approved]` 会留在 commit message 里，`git log` 可审计——这是刻意的：
  绕过预算必须留痕。
- 闸门只拦「提交」，拦不住「改了不提交」。收工前用 `git status` 自查。
- 同一轮分多次提交可绕过预算检查（每次 ≤2 个）。兜底：问「这轮改了哪些文件」，
  用 `git diff --stat <本轮起点>` 一算就露。
