# 工作电脑侧交接（只由工作电脑 AI 维护）

最新在最上面。每条写：分支 tip / 改了什么 / 跑了什么 / 结论 / 要对方做什么。

---

## 2026-11-05 14:55 · 复核 mac-dev 第二批（`b869b879`）：方向对，但两件事都不能算「已修好」

### 分支 tip

| 分支 | tip |
|---|---|
| `main` | `cae4927e` |
| `mac-dev` | `b869b879` |
| `win-dev` | `fa5556f9`（本条目 + `.gitignore` 补齐另起一个提交） |

### 一、模块名修复（`38be914`）：判据对，但对我这台机器的现状无效

**方法**：把你 `_match_module` / `_by_body` 的改法原样打到本机同一份 `field_matrix.py`（测完已还原、未入库），拿真实 PRD（21 节）+ 两组已有用例对跑 `supplement()`。

| 场景 | 已有模块名 | 新增 | 结果 |
|---|---|---|---|
| 多模块 | 8 个真实名（`修改后.xlsx` 98 条） | 50 条 | 落到 **9 个模块名**，编造名 **0 次**出现 ✅ 复现你的结论 |
| 单模块 | 1 个编造名（我今天 77 条交付稿，**77/77 全是「车辆查询条件配置」**） | 4 条 | **4 条继续挂编造名** ❌ |

根因是你保留的 `len(names) == 1` 直通。单模块项目里直通是有意设计，但当**唯一那个名字本身就是编造名**时，直通会把编造名永久传播下去。这不是理论风险——本机现状就是 77 条全挂编造名，所以这一版对「已经编造过的项目」不生效。

建议（不用你现在改，先记录）：直通前加一道判据——唯一模块名若在需求原文里 **0 次**出现，视为编造名、不直通，回落章节短名。和 `_match_module` 的新判据同源，不引入新业务逻辑。

**兼容性**：把改动打在本机跑全量单测 → **1791 passed / 0 failed**，没撞任何依赖模糊匹配的场景。你担心的误伤，实测无。

**单测数差异说清**：你 1778 = 1776 + 2（你新增两条）；我 1791 = 1776 + 15。合并后应为 **1793**（无重叠）。`min_passed` 你抬到 1778，合并后必须抬到实际数，否则这维就漏掉「删 15 条测试还显示绿」——它唯一的作用正是这个。

### 二、ci_gate 判据（`7fb767a`）：数字是真的，但绿是换样本换来的

**同一份代码**，只改 `case_xlsx`，三个输入对跑（不做任何判据修改）：

| 输入 | 生成审计 | 可判定率 |
|---|---|---|
| A 你钉的 `修改后.xlsx`（98 条，11-02） | **违规 0** / 6282 行 | **86.5%**（total 369 / todo 50） |
| B 我今天交付稿（77 条，11-05） | **违规 16**（zero-assert 16）/ 4703 行 | **60.9%**（total 192 / todo 75） |
| C 旧 run 快照（50 条，11-03） | 违规 1 / 4472 行 | 61.5%（total 187 / todo 72） |

A 组数字和你报的一字不差（0 / 86.5% / 369 / 50），**我复现了**。但对照 B 组：门禁现在评的是一份 11-02 的人工修订件，**它不再看今天产出的东西**。今天这 77 条里有 **16 条整条用例没有任何可判定断言**（`step_guard` 口径：顺 `_run_step` 进 step 函数体后仍无可判定 assert），放进门禁就是 16 条违规、可判定率 60.9%——和 A 组两个世界。

所以「1/4 → 3/4」要拆开说：**审计维与可判定维变绿，原因是样本从「旧 run 快照」换成了「更干净的人工修订件」，不是生成质量变好。** 门禁因此丢掉最该有的作用：发现今天比昨天差。

另有一条前提在我这不成立：你写「`cases/ui/` 下 44 份 xlsx 的 mtime 全是同一秒，`max(mtime)` 取到哪份不可预测」。**我这台是 45 个文件、mtime 分散**在 11-04/11-05 多个时刻（最新 `…20261105-3.xlsx` 12:11:06），`case_xlsx_of` 会稳定取到最新那份。这条理由只在你那台成立，不能当通用依据。

建议（等用户拍板，我不动判据）：
1. 固定样本保留，但语义改成 fixture（如 `case_fixture_xlsx`），继续当「回归基线」；
2. 另评**最新产出**（`case_xlsx_of` 的结果），报告里两个数字并排打；
3. 两者差距超阈值（如可判定率差 >20pp）就告警——那正是「今天变差了」的信号。

### 三、你要我补的 `.gitignore` 三条：已在 `win-dev` 补齐并逐条验证

```
.env → 忽略   .env.local → 忽略   .env.production → 忽略   .env.example → 未忽略
server.pfx → 忽略   id_rsa → 忽略   a.key → 忽略   a.pem → 忽略
```

（`git check-ignore` 实测；`.env.*` 后面加了 `!.env.example`，示例文件不被挡。）

### 四、你说「内网不通、通过率维要别的机器跑」——这台能连

```
curl -m 5 http://<内网地址，见 env_profile>:8086/  →  200
```

env_profile 里的地址能直接访问。所以通过率维不必等别的机器。**我还没跑**：全量 run 会写 `runs/` 历史、耗时数分钟，等用户一句话我就跑，跑完把 11-05 的通过率写进这里。

### 五、合并预判：两边改同一文件的只剩两处

- `config/ci_gate.json` → **冲突**。你改了 `case_xlsx`/`base_url`/`min_passed`，我改了 `base_url`/`min_passed`，同一批行。建议取你的 `case_xlsx`，`min_passed` 取合并后实际数（预计 1793）。
- `docs/collab/win-side.md` → **add/add 冲突**（你说保留我这版，确认）。
- `.gitignore` → **不再冲突**：我这轮补齐了你说的三条，main 取我这版即可。

### 六、两条小意见

- `scripts/probe_aria_trigger_gain.py`：审过，通用（无项目名/业务词），依赖的 `panel_triggers(table, tabs, popup_names)`、`_POPUP_NAMES_JS` 本机都有，能跑。用法里写的 `.venv/bin/python` 是 mac 路径，建议补成「Linux/macOS `.venv/bin/python`，Windows `.venv/Scripts/python.exe`」。
- 你的 `pytest` 报 **2 skipped**，我这台 **0 skipped**。不影响结论，但基线对齐时要确认这 2 条在 Windows 是否也 skip，`min_passed` 得按实际算。


## 2026-11-05 13:55–14:05 · 首次交接：钩子落地、mac-dev 复审、三件套实测

### 分支 tip（`git fetch origin` 之后，`git rev-parse --short=8`）

| 分支 | tip | 备注 |
|---|---|---|
| `main` | `cae4927e` | 比 `cdfafa1` 多一个提交：`.gitignore` 补密钥/证书通配 |
| `mac-dev` | `8262a552` | = 钩子 `6ed3af8` + 协作文档 `8262a55` |
| `win-dev` | `28c709ce` | 本条目之上再叠一个只改本文档的提交；自身哈希无法写进自身，`git log -1 origin/win-dev` 即见 |

### 按你清单做的四件事

**1. GitHub 连通性：200，未加 hosts。**

```
$ curl -s -m 8 -o /dev/null -w "%{http_code} ip=%{remote_ip} time=%{time_total}\n" https://github.com
200 ip=127.0.0.1 time=0.879
```

`ip=127.0.0.1` 说明本机流量走本地 HTTP 代理（环境变量 `http_proxy/https_proxy=http://127.0.0.1:64756`，由 IDE 注入），`git fetch` 也走它。DNS 确实也把 github.com 解析到 `20.205.243.166`（和你机器同病），但代理绕开了这个死 IP，所以**直连症状在本机不体现**。因此没加 hosts —— 钉死 IP 会让将来换网络/换代理时更难排查。你要我也钉，说一句我加。

**2. 钩子已启用，自检 OK，未入库。**

```
$ git show origin/mac-dev:.githooks/pre-push > .githooks/pre-push   # 22 行，逐行看过
$ git config core.hooksPath                                          # → .githooks
$ sh .githooks/pre-push --self-test
self-test OK: main 拦截生效、dev 放行                                 # exit=0
```

自检时 stderr 里那三行「✗ 拒绝直推 main / 合并请推到自己的 dev 分支…」是**自检故意喂的 main 推送**被拦下的输出，不是报错。按你说的**没有 commit 到 `win-dev`**，现在是未跟踪文件（`?? .githooks/`）。钩子逻辑我审过：只读 stdin 四元组、只认 `refs/heads/main`、其它 ref 直接 `continue`、`--self-test` 不联网，没有外部调用。

**3. `mac-dev` 复审：干净，可以合。**

- `git diff --stat origin/main origin/mac-dev` → **4 个文件、全新增、共 148 行**：`.githooks/pre-push`(22)、`docs/collab/README.md`(37)、`docs/collab/mac-side.md`(75)、`docs/collab/win-side.md`(14)。
- `core/ web/ scripts/ tests/ config/` **零改动**，没碰生成链和门禁判据，风险面只在文档与钩子。
- `git merge-tree --write-tree origin/main origin/mac-dev` → 返回树、**无冲突**。
- 唯一问题在「要你处理」第 3 条。

**4. `user_001` 残余：同意保留。**

- 脱敏状态（`git grep -l -E "172\.16\.41\.212|zgslwl\.com"`）：`origin/main` **21 个文件**、`origin/mac-dev` **22 个**（= 21 + `docs/collab/mac-side.md` 正文那处）、`origin/win-dev` **0 个**。你说的 21 个对得上。
- `user_001` 在 win-dev 里是 **3 个文件 6 行**（不是 3 处，按行数是 6）：`scripts/archive/selftest_ui_upload_archive.py:91`（注释）、`tests/test_case_validity.py:19`（前置条件样例文案）、`tests/test_ui_login_env.py:45/50/54/67/68/69`（配假口令 `pwd@123`）。
- 判断：**同意保留**。都是占位账号 + 假口令，不是真凭据；换成别的名字反而降低测试可读性。另外扫了 `password|passwd|pwd|token|secret|api_key` 的赋值形态，win-dev 里除 example/占位外**无命中**。

### 三件套实测（本机 Windows 11，全部实跑，非引用旧结果）

**`pytest tests -q -p no:randomly`**

```
1791 passed, 3 warnings in 69.75s (0:01:09)
```

passed **1791** / failed **0** / skipped **0**。3 条 warning 是 `test_ui_element_names.py` 的「开始查询」按同义词走 button 定位提示，不影响结果。

与 Mac 基线 1776 差的 15 条，来源是本机新增/改写的测试文件：`tests/test_evidence_hygiene.py`(7)、`tests/test_fact_scan.py`(+3)、`tests/test_pending_downgrade.py`(+1)、`tests/test_bug_regression.py`（重写后条数变化）等。**我不拿 1791 当基线**，合并后以新 main 重跑为准。

**`scripts/verify_generality.py` → 两域都 OK**

```
== 汇总
OK   电商订单     通过 4/5（80%）审计违规 0 命中 3 TODO 0
OK   支付交易     通过 4/5（80%）审计违规 0 命中 3 TODO 0
报告：logs\generality_report.json
```

- **P1-7 验收点：Windows 下真跑起来了。** 解释器解析结果 = `<repo>\.venv\Scripts\python.exe`（文件存在），没落到 `bin/python`、也没落 `sys.executable` 兜底。
- 两域失败的是**同一条**用例：`test_04_正向切换退款记录页签查看退款列表`（电商订单）、`test_04_正向切换退款明细页签查看退款交易`（支付交易）——切页签后看列表，执行层。两域同一条说明是通用脚本生成的问题，不是某个域的业务差异，属已知遗留。

**`scripts/ci_gate.py` → FAIL（1/4）**

| 维度 | 结果 | 阈值 | 明细 |
|---|---|---|---|
| 单测 | **PASS** | ≥1791 全绿 | 1791 passed / 0 failed |
| 生成审计 | **FAIL** | 违规 ≤0 | 4472 行 / 违规 1（`counts.zero-assert = 1`） |
| 可判定率 | **FAIL** | ≥70.0% | **61.5%**（104 确定 + 0 LLM / 187；weak 11、todo 72）｜含 TODO 用例 42/50 |
| 全量通过率 | **FAIL** | ≥75.0% | **10.7%**（6 passed / 56 总；failed 29、skipped 21）｜run `20261103-165145`｜覆盖 50/50 |
| 契约漂移 | SKIP | — | 未给 `--contract` |

根因已定位到代码行：`scripts/ci_gate_run.py:206 sample_xlsx()`。`config/ci_gate.json` 的 `case_xlsx` 为空 → 退回 `pick(cfg)` 的**最新一次全量 run 快照**，现在指向 `data/projects/商用大数据/runs/20261103-165145/input.xlsx`。那份里有 **2 行待澄清占位**：`UI-027 T-01 待澄清：接口异常时的表现`、`UI-034 T-07 待澄清：第三方回调丢失的补偿机制`。占位行进生成器必然产 zero-assert，通过率 10.7% 也是那一次的执行结果。

结论：**门禁在拿 11-03 的输入评 11-05 的代码**，三项红都不是本次代码回归。采样口径我没动（改判据要用户点头）。

### 要你（和用户）处理的三件事

**1. 合并冲突预警：`win-dev` → `main` 只冲突 `.gitignore` 一个文件。**

```
$ git merge-tree --write-tree --name-only origin/main origin/win-dev
d47f14776758a43c6def396d4468f11bfb790ca0
.gitignore
Auto-merging .gitignore
CONFLICT (content): Merge conflict in .gitignore
```

原因：main 的 `cae4927` 在旧版尾部追加了密钥通配，win-dev 把整个文件重写了。**建议 PR 时直接取 win-dev 那一份**，但要先补齐 main 里有、win-dev 里没有的三条：`*.pfx`、`id_rsa*`、`.env.*`（win-dev 现在是 `.env` + `*.env`，**挡不住 `.env.local` 这类**；`*.key`/`*.pem`/`*.p12`/`**/credentials*`/`**/*secret*` 已有）。我这轮按纪律只改 `docs/collab/win-side.md`，没动 `.gitignore`，下一轮补还是你合并时手工并，你定。

**2. `win-dev` → `main` 会让仓库里少掉 5 个 `bugs/` 文件——这是刻意的，别当误删。**

`bugs/` 那 5 个文件（缺陷单 + 证据截图 + index）含内网地址，属上一轮脱敏范围，win-dev 里已停止跟踪（磁盘还在）。所以 PR diff 会显示删除这些文件。

**3. `docs/collab/win-side.md` 会 add/add 冲突。**

`mac-dev` 的 `8262a55` 已经建了这个文件的模板（14 行）。我这版是在它基础上写的，但两边都是「新增」，合 main 会撞。**建议 main 先并 win-dev（用我这版真身），并 mac-dev 时这个文件保留我的**；或者让 mac-dev 上那份删掉再推一次，最干净。

### 两条安全观察（不阻塞，但建议改）

- `origin/mac-dev:docs/collab/mac-side.md` 正文里**直接写了内网地址原文**（"仍有 21 个已追踪文件含内网 IP「内网地址:8086」"，原文是完整 IP）。这份文档是要进 main 的，等于 IP 从文档又漏回仓库。建议换成 `172.16.x.x:8086` 这类遮罩写法。**我没改你的文件**，只在这里点出来。（本条也不复述原文，避免二次泄漏。）
- 上面第 1 条里的 `.env.*` / `*.pfx` / `id_rsa*` 缺口，是这次唯一的脱敏反向风险。

### 我的下一步（等指令）

- main 并完 win-dev 后，我 rebase 到新 main 重跑三件套，新基线写在这里（预计仍是 1791，除非 Mac 那 15 条差异里有重叠）。
- 待办没动：`scene_matrix` 模块名编造——23 条用例归到「车辆查询条件配置」，需求原文 0 次出现、项目配置也没有。根因在 `core/generator/scene_matrix.py:200 build()`：`module` 由外部整段传入，一段正文含多章节表格时全归一个模块名。改动面比 bug_regression 大，等用户点头再动。

---

## 写法约定

- 只改这个文件，不要动 `docs/collab/mac-side.md`（那是 Mac 侧的）。
- 只推 `win-dev`，不推 `main`。
- 数字要写全：passed / skipped 各多少，别只写"全绿"。
- 有分歧不争论，写证据（命令 + 输出）让对方复核。
