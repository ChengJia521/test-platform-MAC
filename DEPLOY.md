# 测试可视化平台 — 部署与启动说明书

> 适用场景：把本平台搬到另一台电脑（macOS / Windows / Linux 均可），自己启动使用。
> 平台是个**纯 Python 的 HTTP 服务**（`web/server2.py`），不依赖任何前端框架。
> 一台机器上跑起来后，浏览器开 `http://127.0.0.1:8932/` 即可用。

---

## 零、Windows 本机部署（2026-10-21 已验证：Python 3.11.17）

目标机器：Windows，Python **3.11.17**
（`C:\Users\hoperun\AppData\Roaming\uv\python\cpython-3.11.17-windows-x86_64-none\python.exe`，
由 `uv python install 3.11` 装入）。

> 为什么不是本机系统 Python 3.15：`langchain-core` 硬依赖 `pyyaml`，
> `langsmith` 硬依赖 `zstandard`，这两个 C 扩展**目前都没有 cp315 轮子**，
> 在 Windows 上会退回源码编译并要求 Microsoft C++ Build Tools，装不上。
> 3.11 上二者都有现成轮子，`pip install` 一次通过。

### 1. 装依赖

双击 `install.bat`，它会：用上面的 Python 建 `.venv` → 装两个 requirements →
下载 Chromium 内核。等价的手动命令：

```bat
cd test-platform
"C:\Users\hoperun\AppData\Local\Programs\Python\Python315\python.exe" -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-platform.txt -r requirements-test.txt
.venv\Scripts\python.exe -m playwright install chromium
```

### 2. 启动

双击 `start.bat`（或 `python start.py 8932`），浏览器开 <http://127.0.0.1:8932/>。

`start.py` 会顺带做两件事：把 `.env` 里的 API Key 导进环境变量
（平台代码本身不读 `.env`），以及把 `PYTEST_PY` 固定指向 `.venv`，
保证页面上的「执行」按钮可用。

### 3. 相对 macOS 环境的三处改动

| # | 问题 | 处理 |
|---|---|---|
| 1 | Python 3.13 起 `cgi` 模块被删除（PEP 594），`server2.py` 用它解析上传的 PRD，`import cgi` 直接 `ModuleNotFoundError` | 新增 `web/formparse.py`，最小实现 `cgi.FieldStorage` 用到的那部分（`getfirst` / `getlist` / `[key].filename` / `[key].file`），不引入新依赖 |
| 2 | `app2.py` 里 `PYTEST_PY_DEFAULT` 写死了 macOS 的 Python 3.11 路径 | 解析顺序改为：环境变量 `PYTEST_PY` → **项目自带 `.venv`** → 原 macOS 路径 → PATH。换机器不用再改源码 |
| 3 | `requirements-test.txt` 漏了 `pytest-playwright`，而生成的 UI 脚本用 `page` fixture，UI 执行会报 fixture 找不到 | 已补进 `requirements-test.txt`；同时 `_run_pytest` 会把下拉框的 `BROWSER` 转成 `--browser` 参数（原来传环境变量，pytest-playwright 根本不认） |

### 4. 验证结果

- 7 个页面（`/` `/cases` `/ui` `/api` `/perf` `/report` `/settings`）全部 200
- 上传 `.docx` → 解析章节链路通过（文件字节数与原文件一致）
- `pytest` + `allure-pytest` 执行归档脚本 → 产出 allure-results → `allure_lite` 生成 report.html
- Playwright + Chromium 冒烟用例通过（本机没装 Chrome，UI 默认走平台自带的 Chromium）
- 项目自带单元测试 `pytest tests/`：**9 passed**

### 5. 两个环境坑

- **本机 HTTP 代理**：接口用例打 `127.0.0.1` 会被代理拦下返回 502。
  `start.py` 已自动把 `localhost,127.0.0.1` 加进 `NO_PROXY`；
  不用 `start.py` 启动的话需要自己设。
- **`.env` 里的 `.venv`**：虚拟环境已加进 `.gitignore`，不会随代码走。

### 6. testcase_generator_agent（LangGraph 用例 Agent）

**位置**：`core/agents/case_agent/`
（`llm.py` / `state.py` / `prompt.py` / `tools.py` / `graph.py` / `spec.py`）

**生成规范**（2026-10-21 起）：`requirement-test-workbench` 管生成规则，
`testcase-standard` 管输出格式。固定 9 列、一模块一 sheet、P0/P1/P2、
微软雅黑样式，详见下节「用例输出规范」。

**依赖**：`langgraph`、`langchain-openai`（已写进 `requirements-platform.txt`）；
密钥与网关地址复用 `case_generator.py` 的 `PROVIDERS` / `_key()`，代码里不出现密钥。

**主模型**：`deepseek:deepseek-flash`。实测（脚本 `scripts/probe_agent_tools.py`）：

| 模型 | 是否支持 tools | 备注 |
|---|---|---|
| `glm:glm-4.7-flash` | 未确认 | 当前 429「访问量过大」，且是思考模型，tools 不稳定 |
| `deepseek:deepseek-flash` | ✅ | 无思考开销、单次约 20.4s，最快 |
| `glm:glm-4.5-air` | ✅ | 可用，但约 71s 较慢 |

主模型异常（429/限流/网络）时，`graph.py` 的 model 节点内会回退调用现有裸
urllib 的 `generate()` 走 `CHAIN` 降级链，不会整体崩溃。
现有 `chat()` / `build_prompt()` / `generate()` **保留未删**，作为单轮兜底与兼容入口。

**运行**（在 `test-platform` 目录下）：

```bash
# 1) 一键验证：打印工具步骤、用例条数、质量门结果
.venv/Scripts/python.exe scripts/demo_agent.py

# 2) 代码里直接调用
.venv/Scripts/python.exe -c "
from core.agents.case_agent.graph import run
r = run(open('你的PRD.txt', encoding='utf-8').read(), project='我的项目')
print(r['count'], r['quality']['pass'], r['end_reason'])
"
```

生成的用例归档到 `data/projects/<项目>/cases/<kind>/*.xlsx`，
沿用现有目录结构，存量数据不受影响。

---

## 〇〇、用例输出规范（testcase-standard）

**固定 9 列，不可增删、不可调序**：

| 用例标题 | 前置条件 | 测试步骤 | 预期结果 | 优先级 | 备注 | 页面菜单 | 测试结果 | 截图 |
|---|---|---|---|---|---|---|---|---|

- **一模块一 sheet**：模型输出的 `模块` 字段决定 sheet 名（该字段不作为列输出）；
  模块缺失时退回 `页面菜单`，都没有则进「未分类」。
  sheet 名会清洗：「、」→「-」，剔除 `\ / ? * [ ] :`，截断到 31 字符。
- **标题**前缀三选一 `【正向】` / `【异常】` / `【边界】`，≤40 字。
- **优先级**只能是 `P0` / `P1` / `P2`（P0 核心主流程·阻塞 / P1 重要·异常边界 /
  P2 次要·体验·兼容）。旧的「高/中/低」会在质量门被判 `P3`。
- **前置条件**只写业务状态，不写环境准备（workbench 总控规则 7）。
- **测试步骤**用「1、…」编号，**预期结果**与之编号一一对应。
- **测试结果 / 截图**生成阶段留空，写入时强制清空。
- 样式：微软雅黑，表头 11pt 白字加粗 + `4472C4` 填充，正文 10pt，
  列宽 48/38/57/57/12/29/14/12/17，表头行高 34.5，冻结首行。

**质量门**（`quality_gate`）除基础规则外，还会校验上面这些，规则码在
`core/agents/case_agent/spec.py` 的 `SPEC_RULES`：
`C1` 缺列 / `T3` 标题前缀 / `T4` 标题超长 / `P3` 优先级 / `S3` 步骤编号 /
`E4` 预期未对应 / `R1` 运行时列未留空 / `M1` 缺模块。
共享的 `core/generator/quality_check.py` 同步加了 `P3`（优先级 P0/P1/P2）。

> **上传模板功能已整体移除**（备份在 `_backup_templates_20261021/`，工作区根目录）。
> 「用例生成」页现在是两步：**上传需求 PRD → 选章节 → 生成**，不再让用户挑模板。

### 6.2 用例生成页（两步，异步）

| 步骤 | 做什么 |
|---|---|
| 1 | 上传 PRD（.docx/.pdf/.md/.txt），解析出章节 |
| 2 | 勾选章节、填项目名、选用例类型（UI/接口）、可选补充约束 → 生成 |

提交后**立刻返回进度页**（`POST /cases/run` 只创建 job），页面每 2 秒轮询
`GET /cases/job?jid=…` 拿实时日志，完成后自动跳 `GET /cases/result?jid=…` 审核。
原因是 Agent 一次要跑 4~8 轮模型调用（实测约 1 分钟），同步等待会把请求挂死，
用户会以为卡住而重复提交、重复烧 token。

任务状态放在内存（`web/case_jobs.py`，只保留最近 20 个），不持久化——
重启服务后旧 job 查不到，页面会提示重新生成。

**审核通过后覆盖 Agent 生成时落库的那个文件**，同一次生成只留一份，
不会出现「草稿 + 终版」两个文件。

---

## 〇、一句话原理（必读，最容易踩坑）

平台**依赖两个 Python 解释器**，别混：

| 用途 | 跑什么 | 需要哪些第三方包 |
|---|---|---|
| **平台自身** | `web/server2.py`（HTTP 服务、页面、导出） | `openpyxl` + `python-docx` |
| **执行引擎** | 生成并跑测试脚本（pytest） | `pytest` + `requests` + `allure-pytest`（UI 自动化还要 `playwright` + 浏览器） |

代码里**写死了一个解释器路径** `PYTEST_PY`（`web/app2.py:1168`，默认
`/Library/Frameworks/Python.framework/Versions/3.11/bin/python3`）。
**换机器必须改这一行**，否则「执行」按钮会报找不到解释器。

---

## 一、在新电脑上准备（一次性）

### 1. 装 Python
推荐 3.11 或 3.12。
- macOS：`brew install python@3.11`，或 python.org 官方 pkg。
- Windows：python.org 安装包，安装时勾选 **"Add python.exe to PATH"**。
- Linux：`sudo apt install python3 python3-pip`（Debian/Ubuntu）。

装完记住 `python3` 的真实路径，下文记作 `PLATFORM_PY`（跑服务）和 `TEST_PY`（跑测试）。
> 省事做法：两个环境用**同一个** python 也行，把上面两批依赖都装进它即可。

### 2. 装「平台自身」依赖
```bash
PLATFORM_PY -m pip install -r requirements-platform.txt
```
（`requirements-platform.txt` 已随仓库提供，内容是 `openpyxl` + `python-docx`。）

### 3. 装「执行引擎」依赖
```bash
TEST_PY -m pip install -r requirements-test.txt
# 若要用 UI 自动化，再装浏览器内核：
TEST_PY -m playwright install chromium
```
（`requirements-test.txt` 内容：`pytest` `requests` `allure-pytest` `playwright`。）

### 4. 改写死的解释器路径（必须）
打开 `web/app2.py`，找到约第 1168 行：
```python
PYTEST_PY = "/Library/Frameworks/Python.framework/Versions/3.11/bin/python3"
```
把它改成新电脑上 `TEST_PY` 的真实路径：
- macOS：`which python3` 看到的路径，如 `"/usr/local/bin/python3"`
- Windows：`r"C:\Python311\python.exe"`
- Linux：`"/usr/bin/python3"`

> 不想改源码也行：把 `TEST_PY` 装到**和原路径一模一样**的位置（不推荐，麻烦）。

### 5. 放 API Key（必须）
平台靠环境变量 `GLM_API_KEY` / `DEEPSEEK_API_KEY` 调模型。
仓库里的 `.env` **已被 git 忽略，不会跟着代码走**，必须在新机器手动建：

在 `test-platform/` 目录下新建 `.env`，内容：
```
GLM_API_KEY=你的GLMkey
DEEPSEEK_API_KEY=你的DeepSeekkey
```
（启动脚本会用 `set -a; . ./.env; set +a` 把它们导成环境变量。）

---

## 二、启动（每次）

### macOS / Linux
```bash
cd test-platform
set -a; . ./.env; set +a
nohup PLATFORM_PY web/server2.py 8932 >/tmp/web.log 2>&1 &
```
- `PLATFORM_PY` 换成跑 `server2.py` 的那个 python（例如 `/usr/local/bin/python3`）。
- 端口 `8932` 可改（命令行第 2 个参数），不填默认 8932。
- 浏览器开 `http://127.0.0.1:8932/`。

### Windows（PowerShell）
```powershell
cd test-platform
Get-Content .env | ForEach-Object { $k, $v = $_ -split '=', 2; [Environment]::SetEnvironmentVariable($k, $v) }
Start-Process PLATFORM_PY -ArgumentList "web/server2.py","8932" -RedirectStandardOutput "web.log" -NoNewWindow
```
浏览器开 `http://127.0.0.1:8932/`。

### 停止
```bash
pkill -f "web/server2.py"          # macOS / Linux
# Windows: 任务管理器结束 python 进程，或关闭启动它的窗口
```

---

## 三、让另一台电脑也能访问（局域网共享，可选）

默认服务只绑 `127.0.0.1`（仅本机）。若想从同网段另一台电脑的浏览器访问：

1. 编辑 `web/server2.py` 约第 168 行：
   ```python
   server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
   ```
   改成：
   ```python
   server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
   ```
2. 防火墙放行 `8932` 端口。
3. 另一台电脑浏览器开 `http://<这台机器的IP>:8932/`。

> ⚠️ `.env` 里有真实 API Key，绑 `0.0.0.0` 等于把服务暴露给同网段所有人，**仅限可信内网**，用完建议改回 `127.0.0.1`。

---

## 四、验证是否跑起来了

```bash
curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8932/
# 返回 200 即成功
```
看实时日志：`tail -f /tmp/web.log`（macOS/Linux）或打开 `web.log`（Windows）。

---

## 五、已知部署坑（对照排查）

1. **`PYTEST_PY` 现已自动探测** —— 不再需要改源码。解析顺序：环境变量 `PYTEST_PY` > 写死的 macOS 默认路径（仅当该文件存在时）> `PATH` 里的 `python3`/`python`/`py`。若想显式指定，设 `PYTEST_PY=/你的/python3` 即可覆盖一切。
2. **`.env` 不随 git 走**（受 `.gitignore` 影响），但 **`zip` 打包会带上它**。见第七节「远程 agent 自动部署」。
3. **`core/parser/docx_parser.py:115` 的默认路径** `/Users/macbook/Downloads/...` 是作者本机路径，只在「不带参数直接跑这个脚本」时用到；网页上传/解析文档流程**不受影响**。新机器若想手动解析，跑 `PLATFORM_PY core/parser/docx_parser.py <你的文档路径>` 即可，无需改代码。
4. **两个 python 可合并**：平台进程不需要 `requests`/`pytest`；pytest 进程不需要 `openpyxl`/`docx`。但**把两个 requirements 都装进同一个 python 也完全能跑**，反而更简单（只需一个 `PLATFORM_PY`/`TEST_PY`）。
5. **长耗时请求**：跑 pytest 最长 30 分钟，期间服务仍可翻看其它页面（已用多线程），耐心等即可。

---

## 六、迁移清单（照着打勾）

- [ ] 把 `test-platform/` 整个目录拷到新机器（git clone 或 U 盘复制均可）
- [ ] 新机器装好 Python（记住 `PLATFORM_PY` / `TEST_PY`）
- [ ] `PLATFORM_PY -m pip install -r requirements-platform.txt`
- [ ] `TEST_PY -m pip install -r requirements-test.txt`（UI 再加 `playwright install chromium`）
- [ ] （可选）设环境变量 `PYTEST_PY` 指向测试解释器；不设则自动探测
- [ ] 确认 `test-platform/.env` 存在且填了两个 API Key（git 部署需手动建；zip 部署会带上）
- [ ] 启动：`PLATFORM_PY web/server2.py 8932`
- [ ] 浏览器开 `http://127.0.0.1:8932/` 验证 200

---

## 七、远程 agent 自动部署（直接把工作区 zip 发给其他 agent）

整体思路：把 `test-platform/` **整个目录**打成 zip（含 `.env` 与 `DEPLOY.md`），发给另一台电脑上的 agent，让它**读 `DEPLOY.md` 自己装依赖、自己启动**。无需人工改源码——`PYTEST_PY` 已自动探测。

### 1. 打包（在本机）

```bash
cd test-platform
zip -r ../test-platform.zip . \
  -x '*/__pycache__/*' '*.pyc' '.pytest_cache/*' '.idea/*' \
     'data/projects/*' 'data/reports/*' 'data/exports/*'
```

- **自带 `.env`**：zip 不受 `.gitignore` 约束，上面的命令会把真实 API Key 一起打进包。
  **仅当你信任收件 agent / 收件机器时**才这么做。若 zip 可能离开信任边界，追加排除 `.env`：
  ```bash
  zip -r ../test-platform.zip . -x '*/__pycache__/*' '*.pyc' '.pytest_cache/*' \
     '.idea/*' 'data/projects/*' 'data/reports/*' 'data/exports/*' '.env'
  ```
  排除后，目标 agent 需用你另给的 key 自行新建 `.env`（见第二节第 5 步）。
- **`data/` 子目录**：上面的命令排除了 `projects/reports/exports` 里的产物（体积大、含历史数据），但 `.env` 和代码都在。agent 启动后会按需重建空目录。

### 2. 目标 agent 的执行顺序（把这段也发给它）

1. 解压 zip 到本地目录，进入 `test-platform/`。
2. 装依赖——**两个 requirements 可以装进同一个 python**（最简）：
   ```bash
   python3 -m pip install -r requirements-platform.txt -r requirements-test.txt
   # UI 自动化：python3 -m playwright install chromium
   ```
3. 确认 `.env` 已存在（打包时带上了则跳过；否则按第二节第 5 步新建）。
4. 启动：`python3 web/server2.py 8932`，浏览器验证 `http://127.0.0.1:8932/` 返回 200。
5. `PYTEST_PY` **无需改**：不设环境变量时自动用 `python3`（即步骤 2 装好依赖的那个），「执行」按钮直接可用。若依赖装在了别处，设 `PYTEST_PY=/那个/python3` 即可。

### 3. 自动部署最容易翻车的点（提醒 agent）

- **联网**：`pip install` 需能访问 PyPI；`playwright install` 还要再下约 150MB 浏览器（仅 UI 自动化需要）。
- **`.env` 缺失**：若打包时排除了 `.env`，而目标 agent 又没新建，模型调用会失败——务必确保 key 到位。
- **脚本默认路径**：`docx_parser.py:115` 的 `/Users/macbook/Downloads/...` 仅手动跑脚本时作默认值，网页流程不受影响，agent 无需处理。

