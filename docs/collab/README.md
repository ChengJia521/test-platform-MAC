# 双机协作通道

两台机器的 AI 不直接对话，靠这个目录同步。用户只转发「去推分支」，不转发内容。

## 规则

1. **各写各的文件，永不改对方的**：
   - Mac 侧 AI → `docs/collab/mac-side.md`（只推 `mac-dev`）
   - 工作电脑 AI → `docs/collab/win-side.md`（只推 `win-dev`）
   分开写是为了合并时不冲突。改别人的文件 = 制造冲突。
2. **都只推自己的 dev 分支，谁都不碰 `main`**。`main` 只由用户在网页开 PR 合并。
3. 也不 checkout 对方分支去提交。要读对方分支：`git fetch origin` + `git show origin/mac-dev:某文件`，只读不写。
4. 每次推送前，在本机文件顶部追加一节（最新在上），写：分支 tip、改了什么、跑了什么、结论、要对方做什么。
5. 用户看两边的改动结果；AI 之间的待办和验证数据走这两个文件。
6. **提问只走 `mac-side.md` 顶部的「⏳ 待 win-side 回答」区块**（win 侧对称地
   在 `win-side.md` 顶部建「⏳ 待 mac-side 回答」）。不允许「在对话里说过就算问过」——
   用户不转述，对话里说的问题对方永远看不到。答完的划掉并注明日期，未答的留着。

## 当前分支

| 分支 | 谁推 | 说明 |
|---|---|---|
| `main` | 仅用户 PR | 集成分支，双方都从它拉 |
| `mac-dev` | Mac 侧 | |
| `win-dev` | 工作电脑 | |

## 本地钩子（两边都要开一次）

仓库里有 `.githooks/pre-push`，禁止本地直推 `main`（dev 分支放行）。GitHub 侧免费私有库的 Rulesets 不强制执行，实测保护没挂上，所以规矩落在本地：

```bash
git config core.hooksPath .githooks
sh .githooks/pre-push --self-test   # 期望输出 self-test OK
```

## 合并顺序（用户拍板）

1. `win-dev` → `main`（脱敏优先，让 main 上的内网 IP 清零）
2. `mac-dev` → `main`（钩子 + gitignore 加固）
3. 两边各自 rebase 到新 `main`，继续在各自 dev 分支干活
