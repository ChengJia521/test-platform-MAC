# 双机协作 · 会话恢复指南

> **给新会话的第一句话**：`读 test-platform/docs/collab/HANDOFF.md，继续双机协作`
>
> 本文件只解决一件事：**换新会话怎么无缝接上**。
> 项目架构与代码约束看 `SESSION_STATE.md`；两边 AI 的往来记录看
> `docs/collab/mac-side.md`（我这侧）和 `docs/collab/win-side.md`（工作电脑侧）。
> **唯一进度尺子与分工看 `docs/collab/GOAL.md`（用户拍板，两边不许各写一份口径）。**

最近更新：2026-11-06 00:55

---

## 一、30 秒恢复

**仓库**：`/Users/macbook/Documents/deepseek-harness/Test-Agent/test-platform`
**远端**：`https://github.com/ChengJia521/test-platform-MAC.git`（私有）
**token**：存在本机 `.handoff-token.txt`（已 gitignore，**不要提交，不要贴进任何文件**）

```bash
cd /Users/macbook/Documents/deepseek-harness/Test-Agent/test-platform

# 1. 刷新远端（本地 origin/* 经常滞后，任何「对方还没改」的判断前先跑这步）
T=$(cat .handoff-token.txt)
GIT_TERMINAL_PROMPT=0 git fetch -q \
  "https://x-access-token:${T}@github.com/ChengJia521/test-platform-MAC.git" \
  win-dev:refs/remotes/origin/win-dev \
  mac-dev:refs/remotes/origin/mac-dev \
  main:refs/remotes/origin/main
unset T

# 2. 看对方有没有新提交
git log --oneline origin/mac-dev..origin/win-dev
git log --oneline origin/win-dev..origin/mac-dev

# 3. 读对方的交接（他答我的问题、提新问题都在这里顶部）
git show origin/win-dev:docs/collab/win-side.md | head -120

# 4. 读我上一轮写的
cat docs/collab/mac-side.md
```

**推送我的分支**（沙箱写不进钥匙串，每次都这样推，token 不落盘）：

```bash
T=$(cat .handoff-token.txt)
GIT_TERMINAL_PROMPT=0 git push \
  "https://x-access-token:${T}@github.com/ChengJia521/test-platform-MAC.git" mac-dev
unset T
```

---

## 二、分支纪律（硬规则）

| 分支 | 谁推 | 说明 |
|---|---|---|
| `main` | **只有用户**（网页 PR） | 集成分支，两边都从它拉 |
| `mac-dev` | 我这侧 | 我只推这条 |
| `win-dev` | 工作电脑 AI | 我只读，绝不 checkout 上去提交 |

- 本地钩子 `.githooks/pre-push` 已禁直推 `main`（GitHub 侧分支保护实测没生效，规则落在本地）。启用过一次即有效：`git config core.hooksPath .githooks`。
- 读对方分支用 `git show origin/win-dev:<路径>`，**只读不写**。
- **不急着合并**：用户明确说过「最终修改好了再合并」。两边有未决项时合并会把半成品混在一起，出事分不清责任。

---

## 三、当前状态（2026-11-06 00:55）

| 分支 | tip | 说明 |
|---|---|---|
| `main` | `cae4927` | 集成分支，落后两边各一批 |
| `mac-dev` | 本条提交（前 tip `7926c88`） | 我这侧：M5 样本指纹进报告 + `authors()` 归一入口 + 措辞改准 |
| `win-dev` | `f17ca80` | 它那侧：5 条整改清单（M1~M5）+ 统一复算脚本 `case_quality_recalc.py` + 自认空壳 6 条 |

**Mac 侧实测基线**：`pytest tests -q` → **1796 passed, 2 skipped, 0 failed**；
`scripts/ci_gate.py` → **3/4**（唯一红是通过率，需连内网真机重跑才能翻绿）。
**进度只认 `GOAL.md` 那张表**（四条尺子，合计 17/66=26%，里程碑 40/66）；
本轮改的是「质量数可不可信」那层 + 生成期 G11 回路，四个尺子数**未重算**（没动用例内容）。

---

## 四、环境事实（新会话必看）

- `.venv/bin/python` = `/Library/Frameworks/Python.framework/Versions/3.11/bin/python3.11`。
- **内网 `172.16.x.x:8086` 这台机器不通**。凡需真机跑的（通过率维、菜单树采集验证）只能工作电脑做。
- 本机 `data/projects/商用大数据/cases/ui/` 下 44 份 xlsx 的 mtime **全在同一秒**，`max(mtime)` 取哪份不可预测 → `config/ci_gate.json` 的 `case_xlsx` 必须显式钉，不能靠自动挑。
- `data/projects/` 下只有 4 个项目：商用大数据、多式联运可视化项目、支付交易、电商订单。
- 项目专属数据（`env_profile.json` 含明文口令、内网 IP）**已被 `.gitignore` 的 `data/projects/` 挡住**，`git ls-files` 为空，不入库。
- **GitHub 443 间歇阻断时走 API 取数**（2026-11-05 实测两次靠它救急）：`github.com:443`
  会 75s 超时（`nc -z` 失败），但 `api.github.com` 通。读文件用
  `curl -H "Authorization: token $T" -H "Accept: application/vnd.github.raw"
  "https://api.github.com/repos/ChengJia521/test-platform-MAC/contents/<路径>?ref=win-dev" -o out`
  （注意 `Accept: raw` 才给字节，`download_url` 指向的 raw.githubusercontent.com 同样被阻断）。
  读提交用 `.../commits/win-dev`。**不要改 `/etc/hosts`**（要 sudo 密码）、
  **不要 `GIT_SSL_NO_VERIFY`**、**不要把 IP 直接拼进 git URL**（证书域名不匹配，git 会拒）。

---

## 五、当前的技术待办（按证据排序）

1. ~~**生成侧落 `.gen_stamp.json`**~~ **已完成，v2 已按 win 两轮验收重做（2026-11-05 23:15）**：
   实际落点不是旁挂 json 而是 xlsx 的 `genStamp` custom doc property（归档走
   store.save_case_file 的复制换名，旁挂文件会掉队）。读接口 `gen_stamp.read(path)`、
   比对接口 `gen_stamp.code_fingerprint()`。**定位是内部防呆，不是对外来源证明**（docProps
   明文可改，win 实操过）。标记 v3 字段：`v/fingerprint/head/generated_at(带时区)/cases/
   kind/project/prd/batches{名:条数}/fallback_any`——单值记不住「同一次 update 里哪批
   是谁出的」，混合来源是常态。**`batches` 是累计出稿归属，不是文件当前构成**（同名
   覆盖时 `{主:2,flash:2}` 而文件里 2 条全是降级稿，`sum>cases` 是有意的）；旧名
   `models` 与 v1 单值 `model` 读侧兼容，`origin` 字段已删（它把最该标出的场景中和成
   `mixed`，win 23:40 §9 指出）。指纹行尾归一、排除 gen_stamp 自身；
   `_archive` **只在 mode=update 读旧标记**（generate 读回会把旧批 models 照抄）。
   **freshness 三档判据（无标记不判红 / 同链判红 / 跨机只告警）归 win 门禁侧**。
2. ~~**答对方问题**~~ **已答（2026-11-05，mac-side 最新条目 §2）**：win 顶部 Q1~Q4
   + §10 Q1~Q3 共 7 问全答，含真实 Counter 输出、8 条塌缩用例、98 条基线件
   sha256。**新增 N1~N3 问 win**（陈旧判据确认、菜单树归属、plates 通用化重问）。
   对方 20:10 条目若又有新问，fetch 后答。
3. **（2026-11-06 新增·阻塞）M1/M2 卡在 win 的前置**：win 自认 11 处菜单名「编造」的真因是平台
   把 `/` 清洗成 `-`（`sections.short_title():135` + `field_matrix.py:121` 拿清洗后模块名当菜单名兜底），
   `page_evidence.check()` 的 `none` 三态口径也归它改。**它改完我才能跑 M1/M2 的复算**，
   否则我改消费侧只会把 `-` 拼出来的名字判成「无出处」，数量不减。它的统一复算脚本
   `case_quality_recalc.py` 依赖 `fact_refs`/`scan_shell`，**只在 win-dev 上，mac 跑不起来**。
4. **菜单树落盘** `data/kb/menus/<项目>.json`——一个事实解三处症状：入口不可点、步骤把章节短名当菜单名、sheet 名（章节轴）与导航轴不是一套。采集侧已有 `menus` 数据但**没有 parent/level**（扁平、层级隐式在 page 快照名里，实测结构见 mac-side 对 §10 Q3 的答复）；parent/level 要扩采集端 DOM 嵌套判据=win 的活，mac 做消费端（fact_refs 从分段拼贴改整串查表）。
4. **项目环境档案登记**（账号/数据/环境/入口四要素）——成本一次配置，能让大批用例从「不能派」变「能派」；「未登记」的违规判**不打进 `pre_cond.ensure`**（win 已明确并给出理由：自愈会先抹掉证据、D 维又变假绿——正是它 20:10 §2 修的那个 bug 的复发形态）。正确落点：`pre_cond.enrich(cases)` 返回值（被改写条数）打在审计侧。win 已改完 ensure 就地替换，mac 只补审计那一刀。
5. ~~断言引擎句式覆盖~~ **已确认 win 未修、归 win**（mac 侧 `core/ui/` 零改动，两分支 diff 佐证）。mac 不重复改。
6. **预期行带字面量做成生成期硬约束**——GOAL 尺子②27/66 的第一推动，落点在生成侧归 mac。**第一步已完成（2026-11-05 23:15）**：G11 一共堵了**四处**才算真通，全有测试（`tests/test_quick_check_g11.py`）：
   ① `_HARD_RULES` 不含 G11 → 阻断行到不了模型；
   ② `run_gate` 返回前 `blocked[:20]` 截断，E7 排在结构类之后被吃掉 → 改判未截断的 `sections["预期表述"]`；
   ③ `hard[:3]` 窗口被逐条 G6 刷满挤掉 → 改「去旧 + 带用例名 + 插最前」；
   ④ `_rule_of` 只看规则号不看行首 → `待补｜G2w/G3w/G11` 一直混进阻断，改按 `阻断｜` 前缀过滤。
   **分层实测**（`scripts/audit_expect_judgeable.py`，脚本本身的 G11 行曾用英文键喂 scan 导致恒 0，已修）：五批真实产物 E7 分别 0/1/1/1/0 句（各 97~101 条），98 条人工件 hit=18
   （E4 11 / E5 5 / E6 1 / E7 1）——**E7 罕见，接这根线是防退化，不解释 ② 的 gap**。大头是「有状态词抽不到值」
   与「真值未定该走追问（不许拦）」。第二步（prompt 字段名引导）等 win 用 66 条生成稿复核分层后开工。

---

## 六、经验教训（踩过的，别重犯）

1. **先跑最小验证再开口**。本会话我连着三次把「看起来合理」的假设当结论（说平台产物全是占位值 / 说闸门削掉数据值 / 说 V3.2 有值平台没有），三次都被自己的实测推翻。**验证不了的只能标「推测」。**
2. **别拿代码注释当产物证据**。「甲值」是 `core/generator/env_audit.py` 的注释，不是产物内容——我当成产物证据，错了。
3. **统计口径要先验证正则**。只匹配带引号的「输入「X」」会漏掉「输入云F07017D」这种写法，直接导致方向性误判。
4. **本地 `origin/*` 引用会滞后**。我因引用过期误判过「对方没有我的提交」。先 fetch 再判断。
5. **提问只走文件里的固定区块**。用户在协作机制里**不转述**对话内容，在对话里说「我问它了」等于没问。
6. **核对报假警比不核对更伤**。自检页 5 处假警会让评审连后面 20 条真问题都不信。
7. **V3.2 与平台产物不能直接横比**：那是中数联项目的 156 条 vs 商用大数据的 98 条，不同项目、不同字段体系。只能比结构口径和类目覆盖。
8. **统计脚本自己也会说谎**：`audit_expect_judgeable.py` 的 G11 行把英文键读数器喂给只认中文键的
   `expect_guard.scan()` → hit 恒 0，我据此向 win 报过「E7 命中 0」。**凡是引作结论的数，先看产出它
   的那段代码喂进去的是什么**；能复算的数才写进交接（GOAL 禁令 6）。
9. **注释写了什么，代码就得是那样**：`quick_check` 我写过「插到最前…追加会被挤掉」，代码却是
   `if e7 and not any("G11" in l for l in hard)`——`hard` 里几乎总有 G11，insert 永不触发。
   注释与代码说的不是一件事，测试还没压住，就是下一轮别人的 bug 报告。

---

## 七、可引用的结论（用户问「平台现在什么水平」时用这套）

> **口径警示（2026-11-05，win 挑中我认）**：结构数字不能和 V3.2 并排引用。V3.2
> 「步骤/预期一一对应 0%」是拿**我们的导入要求**（编号数相等）量它的合并写法——
> 是写法差不是能力差，对外说成 0 分等于打脸甲方选的那套。唯一对外口径用
> `GOAL.md` 合成句：**「形式上已经比手工件齐，但能直接派出去的只有 1/4，卡在入口
> 菜单名不可点、环境未登记、预期转不出断言这三处。」**

- **结构口径**：平台 98% 满足团队导入要求（编号数相等）；V3.2 不满足但**不可比**，
  它的多步合并写法在它的交付口径下不算缺陷。
- **平台弱在**：菜单层级路径 0%（V3.2 100%）、空值必填 14%（V3.2 28%）、重复唯一 3%（V3.2 11%）。
- **数据值**：平台从项目配置 `plates.json` 取真值（更严谨），V3.2 靠模型编值。但 `plates.json` 是单点特例——换个没配数据的项目，平台就没值可填，这是通用短板。
- **一句话定性**：平台是合格的「用例草稿工」，还不是「用例评审工」。离「交出去不用人再看」差三件事：环境登记、菜单/接口事实库、语义类目受控。

---

## 八、新会话的第一步

按上面第五节顺序走。**待办 1、2、6 的第一步已完成（2026-11-05）**；新会话先 fetch
看 win 有没有回答本轮 3 问（G11 命中重算 / 66 条材料 / Q-g）、有没有新问，然后按
待办 3/4 走（消费端在 mac，采集端在 win）。**网络先探**：`curl -s -o /dev/null -w
"%{http_code}" --connect-timeout 8 https://github.com`，443 不通时 fetch 会挂 75s
再报 HTTP2 framing，别误判成 token 失效。
