# 项目交接文件

> 生成时间：2026-11-13 19:55 · 交接人：WorkBuddy（Windows 端）
> 接手方：任意 Agent 产品（Codex / ZCode / Claude Code / 其他）
> **本文只写「现在到哪了、还差什么、别踩什么坑」。架构与原理看 `README.md`，目标口径看 `docs/collab/GOAL.md`。**

---

## 0. 上手顺序（别跳步）

1. **读 `AGENTS.md` 全文**（§0~§0.4）。里面是最高优先级红线：目标守恒、改动预算、提交闸门、小步提交。跳过这步，后面全白读。
2. **跑装配**：`python3 scripts/setup_agent_env.py`，再 `--check` 确认八项全 ✓
   （启用提交闸门 + 把三项纪律 skill 装进当前 Agent 的 skills 目录）
3. **跑一次全量测试确认基线**：`env -u PYTHONPATH .venv/Scripts/python.exe -m pytest tests/ -q`
   期望 **2255 passed**（2026-11-13 实测）。数字不对先查环境，别改代码。
4. 读本文 §1~§7，再读 `docs/collab/GOAL.md`（四条尺子）。
5. **凭据还原**（要跑真机/调模型才需要）——口令就在 §2.5，不用问任何人：
   `AGENT_ENV_PASSPHRASE='tbx-4e5ed511c7db69ae-env' python3 scripts/restore_agent_env.py --force`
   一条命令得到 `.env`（与本机逐字节一致）+ 4 份环境档案 + 1 份登录态。详见 §2.5。

---

## 0.5 怎么判断「最真实的情况」（重要，别只信文档）

**信任优先级，从高到低：**

1. **跑批产物**——`data/projects/<项目>/runs/<最新>/progress-report.md`、`failure_analysis.json`
   是机器生成的，没人加工过。
2. **测试结果**——`pytest tests/ -q` 是「代码现在健康与否」的唯一证据。
3. **代码与 `git log`**——提交历史不可篡改；commit body 里写了为什么改。
4. **文档**——会过期。**本文 §3 的四条尺子数字就是旧的**，别直接引用。
5. **任何 Agent 的口头总结（包括我写的）**——最低，必须能用上面 1~3 验证才采信。

**不同问题该看哪份文件：**

| 你想知道 | 看哪里 | 注意 |
|---|---|---|
| 项目目标、验收标准 | `docs/collab/GOAL.md` §一、§二 | 用户拍板的唯一口径，别自己改 |
| 该守什么规矩 | `AGENTS.md` §0~§0.4 | 最高优先，先读完再动代码 |
| 现在能不能跑 | `pytest tests/ -q` → 期望 **2255 passed** | 数字不对先查环境，别改代码 |
| 用例生成做到什么程度 | `GOAL.md` §二 四条尺子，**自己重算** | 文档里的数是 2026-11-06 的 |
| UI 自动化真实状态 | 最新 run 的 `progress-report.md` | 别看我 §4 的概括，去看原始报告 |
| 每条用例为什么失败 | 该 run 的 `failure_analysis.json` | 机器归因，含分类与元素名 |
| 换项目怎么上手 | `docs/collab/UI自动化跨项目上手清单-20261113.md` | 通用规则，无项目词 |
| 这轮改了什么、为什么 | `git log --oneline` + 对应 commit body | 一个提交一件事，好定位 |
| 还有什么没做 | 本文 §5 + `GOAL.md` §六 | 两处都要看 |
| 密钥、测试账号 | `_sealed/agent-env.tar.gz.enc` | 口令在 §2.5，一条命令自取 |
| 历史用例中间版本 | **不在仓库**，本地 `data/projects/*/cases/ui/` 98 个 | 需要哪版按文件名日期取 |

**自检三问**（接手后第一小时做完）：
1. 全量测试跑出来是不是 2255？不是 → 环境不对，先别动代码。
2. 最新 run 目录里 `progress-report.md` 的通/败/跳过是多少？和本文 §4 对得上吗？
3. `git log --oneline -20` 看最近在改什么，和你以为的一致吗？

---

## 1. 项目定位（一句话）

**从一份需求（PRD / 原型 / 接口文档）直接产出「能过评审、能直接派出去执行、基本不漏测」的测试用例。**

**唯一交付物 = 一份别人拿到能直接用、不用回头问的 xlsx。**
不是「系统能跑」，不是「门禁全绿」，不是「用例数量多」。
（原话见 `docs/collab/GOAL.md` §一，该文件由用户拍板，不许各写一份自己的口径。）

所有者是测试工程师，产出面向甲方、同事、领导。所以「经得起评审」比「跑得绿」重要。

---

## 2. 技术栈与仓库结构

- Python 3.11 + 项目内 `.venv`（**只用这个 venv**，命令前加 `env -u PYTHONPATH`）
- Playwright（UI 自动化）、pytest、Allure（报告）
- Web 端：`http.server` 的 `ThreadingHTTPServer`，仅监听 127.0.0.1（`web/server2.py`）

| 目录 | 职责 | py 文件数 |
|---|---|---|
| `core/generator/` | 需求解析、章节切分、用例生成、补全层 | 86 |
| `core/ui/` | 用例稿 → Playwright 脚本 → 执行 → 收尾分析 | 120 |
| `core/agents/` | case_agent / web_agent 等 Agent（`config/agents.json` 是 graph_id 唯一真源） | 53 |
| `core/`（其他） | api / data_factory / exporter / kb / parser / reporter / template | 299（含上面） |
| `web/` | Web 界面与任务编排（`app2.py` 主入口、`exec_jobs.py` 跑批） | 21 |
| `scripts/` | 交付、验收、基准、装配等入口脚本 | 95 |
| `tests/` | 单元测试 | 195 |
| `skills/` | 技能库（7 个项目技能 + 3 个开发纪律 skill） | — |
| `data/projects/<项目>/` | **不入库**。cases / runs / config（含明文密码）/ pending_questions | — |

---

## 2.5 数据、用例与密钥：什么在仓库、什么不在

### 在仓库里（clone 就有）

| 内容 | 位置 | 说明 |
|---|---|---|
| 当前有效用例稿 6 份 | `data/projects/*/cases/ui/` | 冷链 C-v32 交付稿 + 20 条子集（含 result）、商用大数据最新 2 份 |
| 分析与对比文档 43 份 | `docs/collab/` | 轮次基线、交叉验证、上手清单、V3.2 参考等 |
| **加密凭据包** | `_sealed/agent-env.tar.gz.enc` | 见下方还原方式 |

### 不在仓库里（明文不落库，用 §2.5 的口令一条命令还原）

- `data/projects/*/config/env_profile.json`（真实域名 + 账号密码，**明文**）
- `data/projects/*/ui_storage_state.json`（登录态 cookie）
- `.env`（模型 API key）
- `data/projects/*/runs/**`（跑批产物与截图，含页面数据）
- 98 个历史用例中间版本（`-45`~`-54`、A/B 稿等）

### 凭据还原（口令写在这里，接手方自己取，不用向任何人复制粘贴 key）

**口令：`tbx-4e5ed511c7db69ae-env`**（2026-11-13 重新封存 · AES-256-CBC + PBKDF2 200000 次迭代）

```bash
# 1) 只看包里有什么，不解密落盘
AGENT_ENV_PASSPHRASE='tbx-4e5ed511c7db69ae-env' python3 scripts/restore_agent_env.py --list

# 2) 真正还原（覆盖本地同名文件；不加 --force 会逐个问）
AGENT_ENV_PASSPHRASE='tbx-4e5ed511c7db69ae-env' python3 scripts/restore_agent_env.py --force
```

包内 6 个文件，还原路径与工作机完全一致，`.env` 排在第一位：

| # | 文件 | 内容 |
|---|---|---|
| 1 | `.env` | 模型 API key（GLM / DeepSeek / OpenCode Go）+ `RECON_BACKEND` |
| 2~5 | `data/projects/{冷链物流综合平台,商用大数据,支付交易,电商订单}/config/env_profile.json` | 真实域名 + 账号 + 明文口令 |
| 6 | `data/projects/冷链物流综合平台/ui_storage_state.json` | 登录态 cookie |

**还原出的 `.env` 与工作机 `Test-Agent/test-platform/.env` 逐字节一致**——行序、空行、注释一字不差。到手后不要重排、不要补键、不要删注释（重排会让后续 diff 失效，排查「为什么这台机器跑出来不一样」时全靠它）。自检：

```bash
# 无输出 + 打印 IDENTICAL = 完全一致
openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -in _sealed/agent-env.tar.gz.enc \
  -pass pass:'tbx-4e5ed511c7db69ae-env' | tar -xzO .env | diff - .env && echo IDENTICAL
```

- 还原出来的文件全部命中 `.gitignore`，**不会被再次提交**；别用 `git add -f` 把它们塞进去。
- **安全边界（接手方必须知道）**：口令和加密包同仓，等价于「有仓库读权限 = 有明文 key」。所以本仓库**必须保持 private**，不要 fork 到公开空间、不要把这些内容贴进工单 / Gist / 截图 / 公开聊天。
- 为什么仍然加密：Git 历史与备份删不干净，加密防的是「误设 public / 误加协作者 / 本地备份外泄」这类事故，不防有权限的人。
- **轮换 key 后必须重封**（否则包里还是旧 key，接手方会拿到失效凭据）：

```bash
tar -czf /tmp/agent-env.tar.gz .env \
  "data/projects/冷链物流综合平台/config/env_profile.json" \
  "data/projects/商用大数据/config/env_profile.json" \
  "data/projects/支付交易/config/env_profile.json" \
  "data/projects/电商订单/config/env_profile.json" \
  "data/projects/冷链物流综合平台/ui_storage_state.json" \
&& openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt \
     -in /tmp/agent-env.tar.gz -pass pass:'<新口令>' -out _sealed/agent-env.tar.gz.enc \
&& rm -f /tmp/agent-env.tar.gz
# 封完把上面的口令和 §0 第 5 步里的口令一起改成新的，再提交
```

### 新增用例稿入库

`.gitignore` 里 `data/*` 是整体忽略的，新增文件要显式加：

```bash
git add -f "data/projects/<项目>/cases/ui/<文件名>.xlsx"
```

只加**当前有效版本**，中间迭代版不加（接手方会分不清哪份是真源）。

---

## 3. 验收尺子与当前数字

四条尺子（`docs/collab/GOAL.md` §二，脚本可复算）：

| # | 尺子 | 判据 | 最后记录（2026-11-06 稿） | 门线 |
|---|---|---|---|---|
| ① | 能复现 | 菜单名/页面名有出处，环境四要素已登记 | 66/66 | ≥95% |
| ② | 能判定 | 每条预期句都能转成可判定断言 | 47/66（71%） | ≥60%（**已过**） |
| ③ | 不漏测 | 变更段模块三类齐（正/异/边） | 严格 3/8 模块；双文档口径 2 模块全齐 | 变更段每模块三类齐 |
| ④ | 不编造 | 页面/菜单/字段名/数值全有出处 | 0 处编造（66/66） | =0 |
| — | 合计 | 四条同时过 | 39/66（59%）严格 / 45/66（68%）双文档 | 第一里程碑 40/66 |

> ⚠️ 上表是**商用大数据 66 条交付稿**的口径与数字，是最后一份完整记录。V3.2 交付稿（128 条 / 7 sheet，`f2f9f9e`）之后只做了抽查，**没有重算这四条尺子的完整数**。接手后若要对外汇报，先重算，别引用上表当现状。

---

## 4. 两条产品线的真实状态

### 4.1 用例生成（主交付线）

**能用的部分**：
- 通用入口 `scripts/deliver_v32.py --project <项目> --input <10列稿> [--prd --map --out --config]`
- 换域通用性验收：`scripts/verify_delivery_generality.py`（真实域 + 合成域 16/16）
- 双文档口径（基线=背景、改动段=目标）、章节切分、事实四件套（action_plan / fact_guard / fact_audit / scope_guard）
- V3.2 交付格式：编号池互斥、双列编号、评审表、`check_sheet_traceability.py` 15/15 PASS

**未完成**：
- 待确认清单：冷链 **293 条 open**、商用大数据 **234 open / 9 closed**
  （`data/projects/<项目>/pending_questions.json`）——这个数字**不代表 293 个真缺口**：
  里面混着「信息已采到但没接进判定层」的假缺口。接手第一件事是**分诊**，不是逐个问产品。
- ② 能判定剩余 23 句的 5 类原因见 `docs/collab/GOAL.md` §2.2

### 4.2 UI 自动化（用户拿来练手 + 验证平台的场景）

**当前结果**（`data/projects/冷链物流综合平台/runs/20261113-181219`）：
**20 条 = 1 通过 / 14 失败 / 5 跳过**，失败分类：地图依赖 3、定位层级 3、断言 5、用例缺陷 3。

**已打通的能力**（这是本阶段最大的沉淀，别重做）：
- 登录：`LOGIN_CFG` 注入 `env_profile.login`，遇 SSO/认证回环改走应用自己的登录页；提交按钮排除门户入口
- 进页：按用例「页面菜单」列自动补 `_nav_menu` 前置导航
- 菜单：折叠菜单懒渲染 → 先展开一级；三级以上 → 逐个展开折叠分组；叶子用 `dispatch_event` 绕过全屏遮罩
- 定位：`_by_role` 同名消歧（exact 优先）、`_name_candidates` 中文按钮空格归一（「确 定」vs「确定」）
- 下拉：选项在 body 下的 portal 里 → `_click_option` 按弹层找，兜底排除表格内同名数据
- 断言：「「X」选择器显示「V」」断字段取值而非文案；「共 N 项」逐项断；分页「N条/页」排除出字段取值
- 收尾：`core/ui/run_report.py` 自动产 `failure_analysis.json` / `defect_drafts.md` / `progress-report.md`
- 跨项目上手清单：`docs/collab/UI自动化跨项目上手清单-20261113.md`

**失败的真实性质**：14 条**全部是业务层或用例层**，不是框架阻断——
需要项目侧输入（真实测试数据、空态/错误文案、地图专项方案），清单见
`docs/collab/冷链UI自动化-需项目侧提供清单-20261113.md`。

---

## 5. 待办清单（按优先级）

### P0 — 影响交付可用性

1. **待确认清单分诊**（冷链 293 / 商用大数据 234）
   先分清三类：①真缺信息（问产品）②信息已采到但索引没接进判定层（改代码）③口径问题（改判据）。
   已知教训：把 ② 误判成 ①，会让「21 条文案追问」这种假缺口出现（实测去重后只有 4 个词且全部已采到）。
2. **② 能判定剩余 23 句**：其中 8 句（5+3）缺「表格列断言 / 结果集校验」能力，是判据层真缺口，不是句式没认出来。
3. **4 个呈现层菜单名无出处**（T-24~27）：需刷新真机菜单树或向产品确认。
4. **T-14 提示文案 + 11 条业务口径待产品答复**。

### P1 — 能力缺口

5. **UI 自动化业务层失败**：按 `冷链UI自动化-需项目侧提供清单-20261113.md` 收集输入；
   其中「姓名/备注等字段在弹窗里」的用例缺前置步骤（用例侧修，不是代码侧）。
6. **地图 canvas 断言能力**（3 条用例）：页面是 canvas，元素级断言断不到，需专项方案。
7. **真机菜单树过期**：`data/kb/selectors/<项目>/bsk_menu_tree.json` 只采到两层且是旧快照；
   运行时已用「逐个展开」兜底，但树本身要重采（`scripts/bsk_menu_tree.py`）。
8. **未登录类用例**：登录态会话里必然失败，当前生成期标 `skip`「需独立会话」。
   要真跑需独立 session 方案（新 context + 不加载 storage_state）。

### P2 — 工程与体验

9. **LangGraph Server 未起**：目前进程内 `job_store`，单人本地够用。
   要 Thread/Run 持久化、多用户、断点续跑时再作为独立决策上，别顺手补。
10. **提交闸门覆盖不全**：只拦「提交」，拦不住「改了不提交」；同一轮分多次提交可绕过预算检查。
11. **诊断产物位置**：`locator_fail_*.json` 落在**脚本目录**而非 run 目录（收尾分析已兼容两处都扫）。

---

## 6. 已知坑（都是真踩过的，别重犯）

| 坑 | 现象 | 正确做法 |
|---|---|---|
| data/* 不入库 | 里面有明文密码和真实域名 | 交付前 `delivery_fixes.redact_env_secrets` 清零；证据文件名别带 secret |
| GitHub 推送 | 直推报 non-fast-forward（远端历史早前经 API 重建过，SHA 不同） | 用 `scripts/sync_remote_tree.py <branch> <msg>` 按**完整树**同步；推完比对 tree 核验 0 差异，**别只看「推送成功」** |
| 推送静默漏文件 | 早期按「单提交增量」重建 tree：base_tree 取远端 parent，远端 parent 缺过更早的提交时改动**永远补不上**，而每次都打印成功（实测漏 18 处：`core/ui/locator_*`、`assertion_*`、`.gitignore` 等） | 只认完整树同步 + 推后核验；`git status` 看着干净不代表远端有 |
| 业务词基线 | `config/business_words.json` 记录每个文件的业务词数，**只许减不许增** | 新代码注释里别写项目词（「轨迹」「下载中心」这类）；用通用表述 |
| 文件行数 | 全局 400 行/文件（`tests/test_file_size_budget.py`），翻译层也是 400 | 别为压行而压行；超了就拆模块而不是删注释 |
| 编码 | Windows 下中文文件名、CRLF 警告 | 读表用 `spec_io.read_workbook`，别用 pandas 裸读 |
| 提交闸门挂点 | `pre-commit` 拿不到本次消息（读 `COMMIT_EDITMSG` 得到的是上一次的）→ `[approved]` 时灵时不灵，曾被误判为「已验证通过」 | 闸门挂 **`commit-msg`**，它的 `$1` 一定是本次消息文件 |
| 长会话 | 上下文被压缩后规则和目标会丢（今天 7 小时会话被压缩多次，目标就是在压缩里漂移的） | **一件事一个会话**，开头复述目标与验收标准 |
| 模型 API | 主模型 `ygxnhzy:deepseek-chat`，偶发首跑 0 条 | 加一次重跑兜底 |
| 体量闸误记 | 曾把「300 行」当全局闸 | 全局是 400；300 那条已统一到 400 |

---

## 7. 怎么跑（命令级）

```bash
# 全量单测（基线 2255 passed）
env -u PYTHONPATH .venv/Scripts/python.exe -m pytest tests/ -q

# 单文件/单模块
env -u PYTHONPATH .venv/Scripts/python.exe -m pytest tests/test_ui_locators.py -q

# 生成交付稿（V3.2）
env -u PYTHONPATH .venv/Scripts/python.exe scripts/deliver_v32.py \
  --project <项目> --input <10列稿.xlsx> [--prd <PRD>] [--map <映射>] [--out <输出>]

# UI 自动化：需要环境变量（先在 §2.5 一条命令还原 .env 与 env_profile）
#   TEST_USERNAME / TEST_PASSWORD / UI_STORAGE_STATE / BASE_URL
env -u PYTHONPATH .venv/Scripts/python.exe -m pytest <生成的脚本>.py -q \
  --alluredir <run目录>/report/allure-results --clean-alluredir

# 跑完自动产出三份分析（也可手动调用）
python -c "from core.ui import run_report; print(run_report.post_analysis('<run目录>', '<项目>'))"
```

**GitHub 同步（已入库，别再手写）**：

```bash
python3 scripts/sync_remote_tree.py win-dev "提交说明"                    # 工作分支
python3 scripts/sync_remote_tree.py main  "提交说明" --keep-remote-only   # 默认分支，保留 bugs/ 等远端独有文件
python3 scripts/sync_remote_tree.py main  "试跑" --dry-run                # 只打印差异不推送
```

推完必须核验远端 tree 与本地 HEAD 的 blob sha 全等（`--dry-run` 重跑一次得到
「远端已与本地一致」即通过）。**不要用早期的 `.tmp/push_chain.py`**：它只补单提交增量，
远端缺过更早提交时会静默漏文件（实测漏 18 处），打印的成功是假的。

**本机 `.tmp/` 下的临时脚本**（未入库，换机器没有，按需重建）：
`regen_coldchain.py`（按原用例标题回取 20 条重生脚本）、`rerun2.py`（建 run + 跑 pytest + 收尾分析）。
它们不是正式入口，别当依赖。

---

## 8. 红线（接手后别做）

1. **不改验收口径去凑数**——数字不好看就改判据，等于自己给自己判卷。
2. **不为单个项目写专用逻辑**——项目差异只能进 `config/` / CLI 参数 / 项目适配层；核心代码零业务词。
3. **不批量重构底层**——一轮最多改 2 个文件；动 `core/` 前先说明「改 X 因为 Y，这是第 N 处」，N≥3 先问。
4. **不把过程指标当目标**——通过率、覆盖率、门禁分只能描述进展，不能升格为任务目标。
5. **不追零待确认 / 零漏测 / 100% 覆盖**——验收口径是「信息用尽」：PRD 写的照抄、PRD 没写但页面有的用侦察补、**两边都没有才问产品**。

---

## 9. 交接时未验证的事（接手方需自查）

- 本文所有数字来自执行记录，但**四条尺子的完整重算没做**（见 §3 的 ⚠️）
- 冷链 UI 自动化最后一轮跑批是 2026-11-13 18:12，之后只改了 `AGENTS.md` 与规则文件，**未再跑真机**
- Mac 端是否已同步本轮规则，**未知**（本文是给下一任 Agent 看的，Mac 端另需 `git pull` + 装配脚本）
