# 交接文件：冷链 UI 第 5 步（真机执行与失败分流）— 2026-11-17 夜

> 换新会话第一句发：**「读 docs/collab/HANDOFF-20261117-COLDCHAIN-UI-STEP5.md，接着做第 5 步；先跟我说你要从哪条收益最大的改动动手」**。
> 本文件替代 `HANDOFF-20261117-COLDCHAIN-UI.md` 里已过期的执行计划（那份写的是 V3.2 三件套，**平台真实入口不是它**，以本文件 §3 为准）。
> 项目仍是**冷链物流综合平台**，商用大数据的一切结论不适用。

## 0. 一句话现状

按 V3.2 顺序跑到第 5 步（真机全量执行）：449 条脚本已生成、全量跑完 **21 通过 / 397 失败 / 31 跳过**；导航层根因已修（提交 `73c3fd5`），12 条代表用例单点验证把导航类失败从 8 条降到 **0**；失败点整体后移到「断言口径 / 下拉选值 / 元素定位」三类，**尚未逐类修**。

目标口径不变（用户原话，不许替换）：按 V3.2 顺序在冷链上跑一遍、先规范后脚本；**不把通过率当目标**。

## 1. 硬约束（违反当轮点名补救）

- **铁律 3 目标守恒**：不把通过率/覆盖率/审计分当目标；过程指标只描述进展。
- **铁律 1 先问**：需求不清先问；改 core 前声明「改 X 因为 Y，本轮第 N 处」。
- **改 core 预算**：一轮 ≤2 文件，超出要用户 `[approved]`，且必带测试。
- **通用型**：项目词只能进 `data/`（`verify_generality.py` 口径）；`data/`、`data/kb/` 都被 `.gitignore` 忽略，侦察数据不入库。
- 工作区有两条「商用大数据」历史 xlsx 删除，**用户要求不碰、不要 stage**。
- 每次可验证交付后写 `test-platform/SESSION_STATE.md`（已写「十四」）。

## 2. 环境与路径

| 项 | 值 |
|---|---|
| 环境 | `https://zsl-dev.e6gpshk.com/`（`coldchain.uat.unidatachina.com` 已 NXDOMAIN，勿再用） |
| 账号 | `admin / admin123` |
| 仓库 | `/Users/macbook/Documents/deepseek-harness/Test-Agent/test-platform`（git 根在此，分支 `mac-dev`） |
| 生成脚本 | `data/projects/冷链物流综合平台/cases/ui/【冷链物流综合平台】-UI测试用例-20261117-V3.2重生成-全量-单sheet.xlsx`（1061 条） |
| 生成器 | `/tmp/gen_coldchain_ui.py` → `/tmp/coldchain_ui/script.py`（449 条，**/tmp 会丢，重生成命令见 §6**） |
| 登录态 | `data/projects/冷链物流综合平台/data/ui_storage_state.json` |
| 侦察产物 | `data/kb/selectors/冷链物流综合平台/`（`bsk_menu_tree.json` / `bsk_routes.json` / `nav_alias.json` 等，约 396 文件，不入库） |
| 日志 | `/tmp/coldchain_ui/run_full.log`、`shard_{1..6}.log`、`v_g{1,2,3}.log` |

## 3. 平台真实执行链（不是 V3.2 三件套）

xlsx → `web/app2.py:1975-2060` 读表头（**模块 = sheet 名**）→ `is_automatable` → `:2061 ui_subset.select` → `:2238 gen_ui_script(...)` → `:2246-2252` 落 run → 执行入口 `web/app2.py:2947 _run_pytest`。
`script_generator.generate(cases, base_url, project, headed, report) -> (script_text, skipped_cases)`。

## 4. 第 4、5 步已修的四个根因（都在 core，均有测试）

1. **预期文案含双引号 → 整批脚本语法错**：`core/ui/assertion_tokens.py` 加 `_lit()`，压平双引号而不是反斜杠转义（`assertion_map._sanitize` 的 `[^"]` 正则会断），12 处插值点全部套用。提交 `35e031a`。
2. **「个人中心」不是一级菜单**：它在右上角头像下拉 `.u-dropdown.action-item` 的隐藏弹层里；「基础信息」进入前不在 DOM。改用路由表深链。提交 `81ba87f`。
3. **两级路径被当叶子名**：`_nav_menu` 候选按 `- > ＞ → / ／` 逐级取尾段；`step_click` 里步骤级导航「进入『X』页面」此前**绕过**入口表，是失败的真正主因 → 加 `_alias_line()`。提交 `73c3fd5`。
4. **字段定位命中弹窗容器**：`[aria-label*="仓库所属"]` 会命中「选择仓库所属」弹窗，点它=点遮罩把弹窗关掉 → 属性匹配排除 `overlay/dialog/modal/mask`，`get_by_label` 改精确。提交 `81ba87f`。

导航入口表（这次的关键资产）：`data/kb/selectors/冷链物流综合平台/nav_alias.json`，`aliases`（用例写法→真机菜单名）+ `routes`（菜单→独立路由 / 页内页签）。`core/ui/menu_tree.py: nav_route(project, top, leaf) -> (path, tab)` 供 `nav_prelude.page_lines` 与 `step_click._alias_line` 共用。效果：脚本里 `_nav_menu` 187 → 62，深链 135 处。`tests/test_ui_*.py` 621 passed。

## 5. 剩余失败三类（第 6 步分流素材，均为真机原文）

| 类 | 量级 | 原文样例 | 判据要点 |
|---|---|---|---|
| 断言口径 | 63 | `字段「状态」显示 '请选择'，期望 '正常'`；`菜单权限里找不到「可分配角色」` | 用例文案与真机文案不同字（「车辆分布统计看板」vs 真机「车辆分布看板」；「车牌选择」vs「请选择车牌号」）；或断言时机早于字段渲染（点「租赁」后 `租赁库容=0`，点「下一步」后才出现） |
| 下拉选值 | 84 | `点开下拉「授权状态」…选项未出现`（`容器 class=u-select；下拉弹出层=有（combobox aria-expanded=true）`） | 弹出层已开但选项未渲染 → 需按 combobox 事件 + 选项容器双条件等 |
| 元素定位 | 28+ | `找不到可点击的「X」（已试：role=button/menuitem/link/tab/option/checkbox/radio/switch / label / text / title-a…）`；`主体资产信息-仓库` tab、工具条【矩形】、地图 hover 30s 超时 | 非标准控件（纯文本节点可点、canvas 地图）→ 需文本节点点击 + 坐标/hover 策略 |
| 数据缺口 | - | `【数据缺口】表格里没有可解析的日期`；`页面上没有任何表格体可断行数（期望至少 13 行）` | 环境无数据，非脚本缺陷，记录即可 |

## 6. 复现命令

```bash
cd /Users/macbook/Documents/deepseek-harness/Test-Agent/test-platform
# 生成（449 条 → /tmp/coldchain_ui/script.py）
PYTHONPATH=. .venv/bin/python /tmp/gen_coldchain_ui.py
# 单条批跑（改 IDS）
TEST_USERNAME=admin TEST_PASSWORD=admin123 PYTHONPATH=. .venv/bin/python -m pytest \
  /tmp/coldchain_ui/script.py -v --tb=line -rf --no-header --browser=chromium \
  -p no:cacheprovider --confcutdir=$PWD -k "test_02"
# 6 片并行全量 → /tmp/shard_coldchain.sh；分流 → /tmp/triage_coldchain.py
# 回归
PYTHONPATH=. .venv/bin/python -m pytest tests/test_ui_*.py -q
```

坑：`-k` 表达式里写中文用例标题会 `expected end of input; got identifier`（用显式 node id）；给 pytest 传空参数会收集整个仓库并撞 `scripts/archive/test_glm.py`；无 xdist。

## 7. 市面成熟平台怎么做（用户问过，结论保留）

一句话：**差别不在技术栈在资产组织**。底层都是 Playwright / WebDriver / CDP / Appium。

1. **元素与页面是独立资产**：定位器集中在元素库/页面对象，用例只引用 ID；改版改一处。
2. **多用定位 + 自愈**：同一元素挂 CSS / XPath / 文本 / 视觉特征，失效自动换策略，并把成功策略回写元素库（本质是候选池 + 历史统计）。
3. **等待、重试、数据交给引擎**：不做固定 sleep，自动等待可交互、步骤级重试、数据外置参数化（所以换数据就能跑 N 条）。
4. **并行 + 自动归因**：多浏览器/真机网格并行，失败按「元素未找到 / 断言不匹配 / 环境超时」分类并附截图、DOM 快照。

对照我们：我们是**先写用例，再让生成器猜真机**；成熟平台是**先把真机结构与数据建成资产，用例写在上面**。

## 8. 收益排序（最值得先做的排前面）

| 序 | 借鉴点 | 收益 | 成本 | 落点 |
|---|---|---|---|---|
| ① | **入口可解析性闸门**（用例「页面菜单」解析不到真机入口 → 生成期打回） | 最大：导航/菜单是失败里最大单一类（日志签名合计 300 余条，含 tb 与摘要重复），且已由 `nav_alias.json` 证明可修（12 条验证里 8→0） | 低：在 `case_audit` / `ui_subset` 加一道判据，复用 `menu_tree.nav_route` | 生成期拦，别等真机 |
| ② | **断言文案可判定性检查**（文案须命中 `page_texts` / 枚举，否则标「需人工核对」） | 大：断言口径 63 条 + 大量假失败 | 低-中：接现成的 `fact_observed.verify` | 生成期标注 |
| ③ | **等待/兜底引擎化**（下拉弹出层双条件、纯文本节点点击、地图 hover 坐标） | 中：下拉 84 + 元素定位 28+ | 中：改 `locator_select` / `locator_blocks`，需真机探针先确认 DOM | 运行期 |
| ④ | **数据准备与断言分离**（借那条抖音视频：一单 30 行一次提交，别 30 次全流程） | 中-低：提速与稳定，但会牺牲逐条失败定位，与「失败四类分流」目标有冲突 | 中 | 只用于前置造数，不用于断言用例 |

量度只用描述性指标：**入口可解析率**、**断言文案可命中率**、各类失败条数；**不得升格为验收目标**。

## 9. 建议的下一步（按顺序，每步可验证）

1. 做 ①：`ui_subset`/`case_audit` 加「入口可解析」判据 → 生成期打出不可解析清单（附真机候选名）。验收：跑一遍现有 1061 条，出「可解析 / 不可解析 + 建议名」两列，不通过率不参与验收。
2. 用 ② 的命中率复查断言文案，把「需人工核对」标注回写用例稿（另存，不覆盖定版稿）。
3. 再决定 ③：先写只读探针确认下拉弹出层与纯文本节点的真实 DOM，再改 core（一轮 ≤2 文件）。

## 10. 未核实 / 待用户定

- `bsk_menu_tree.json` 把「个人中心」记成一级菜单是采集错误，是否重采菜单树（未定）。
- 规划文档 `docs/collab/冷链UI自动化-规划-20261117.md` §2 base_url 仍写 coldchain.uat、§8 仍写 V3.2 三件套，**未更正**。
- 31 条 skip 里含 140 处 `@pytest.mark.skip`（unimplemented/manual），未逐条定性。
