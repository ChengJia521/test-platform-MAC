# 测试平台知识库 / Skill 资产说明

本目录沉淀的是**实测验证过的经验**，不是通用教程。每条结论都标注了验证方式和数据来源，
目的是后续调用时不用重新推理，直接降低 token 消耗。

---

## 一、知识库（RAG 检索素材）

> **存放口径（2026-10-31 起）**：下面这些学习线资产**每个项目一套**——
> `data/kb/<kind>/<项目>.json` 放项目专属，`data/kb/<kind>/_shared.json` 放跟项目无关的
> 通用内容。唯一入口是 `core/kb_store.py`（`load_kb` 兜底 / `load_merged` 叠加 / `save_kb` 写入），
> 业务代码不要自己拼路径。理由是实测出来的：全局单文件时换项目，上一个项目的页面词会被
> 当范例喂给模型，生成出来的用例带着别的项目的说法。

### 1. 用例语料库 `data/kb/golden_cases/<项目>.json`
- **内容**：365 条团队真实用例，12 个 sheet，两套表头规范
- **用途**：生成用例时召回 3~5 条做 few-shot，对齐团队写法
- **为什么有效**：实测召回后生成的标题格式、步骤写法、预期结果风格与人工用例高度一致
- **调用方式**：按 sheet 名匹配召回，优先取步骤长度 > 15 字的用例；
  分项目存放，本项目没有语料时退到 `_shared.json`（通用样例）

### 2. 模板规格库 `data/templates/*.json`
- **内容**：每套模板的表头、必填、填充率、枚举值及出现次数、填写规范
- **用途**：生成时做**硬约束**（如「优先级只能取 高/中/低」），保证导入 Excel 合法
- **注意**：enriched 模式下 `standard_values` 含颜色与中英文映射

### 3. PRD 章节库 `data/kb/prd_chapters.json`（当前上传的主需求缓存）
   槽A（完整需求）的章节另存 `data/kb/prd_baseline_chapters/<项目>.json`
- **内容**：21 个章节（含 29 张表格转 Markdown）
- **用途**：避免重复解析 docx；支撑"按测试范围分 sheet 生成"

### 4. 环境侦察映射表 `data/kb/selectors/<项目>/<页面>.json`
- **内容**：真实页面上每个可见控件的 role / 可访问名 / placeholder / id / 同名个数
- **来源**：UI 自动化页「0 · 环境侦察」按钮（`core/ui/recon.py`）实测采集，同目录还有
  全页截图 `<页面>.png` 与 DOM 快照 `<页面>.html` 作为证据
- **用途**：翻译器**查表定位**。2026-10-27 实测：侧边栏「车辆查询」真实 DOM 是
  `li[role=menuitem]`，猜成 `get_by_role("button", …)` 就是 count=0 → 每条用例第一步
  白等 30 秒、103 条全 broken。查表后 test_01 第一步直接是
  `_click_named(page, "车辆查询")`，3 条用例 13.8 秒跑完、无一步超时
- **有效期**：7 天（`selectors.TTL_DAYS`），过期只提示不阻断；有效期内的侦察请求直接
  复用缓存、**不再登录**（该站点第 4 次登录起锁 12 分钟）
- **注意**：表是缓存资产，可手工编辑修正；重跑侦察会覆盖同名页面

### 5. 经验库（见下文 Skill）
选型结论、bug 修复记录、覆盖率数据。

---

## 二、Skill 资产（可直接调用）

### Skill 1：`testcase-quality-gate`
- **文件**：`skills/testcase-quality-gate/SKILL.md`
- **解决什么**：AI 生成的测试用例"能不能直接用"
- **核心结论**（实测数据支撑）：
  - 输入增强使主题覆盖率从 **62%(5/8) → 100%(8/8)**，比换模型更重要
  - 单章节输入**结构上不可能**生成登录/导出类用例（它们在其他章节）
  - 多模型交叉评审需**不同代际**，避免同源自我验证

### Skill 2：`playwright-script-from-cases`
- **文件**：`skills/playwright-script-from-cases/SKILL.md`
- **解决什么**：用例 → 可执行 Playwright 脚本
- **核心结论**：
  - 抽取门槛：步骤含 点击/输入/选择/打开/进入/查看/验证/提示/页面 才算可自动化
  - 实测 34/35 条可自动化，纯数据校验类会被标记并说明原因
  - AI 猜定位器会失败，必须保留 `# TODO: refine locator`

### Skill 3：`report-archive-spec`
- **文件**：`skills/report-archive-spec/SKILL.md`
- **解决什么**：报告与产物的目录、命名规范
- **核心结论**：项目-日期目录 + 文件名规范，含序号防覆盖

---

## 三、直接复用的外部 Skill

| Skill | 来源 | 许可 | 状态 |
|---|---|---|---|
| `requirement-test-workbench` | 已安装 | - | 需求→用例，模板表头匹配 |
| `ai-api-test-skill` | [buer2233/ai-api-test-skill](https://github.com/buer2233/ai-api-test-skill) | MIT | **已接入**（适配版在 `skills/api-test-E10/`），接口 pytest 脚本生成 |
| `mattpocock-essentials` | [mattpocock/skills](https://github.com/mattpocock/skills) | MIT | **已摘取**，好脚本判据 + 生成前盘问 + 术语表（未全量装，避免与 ponytail 冲突） |

`ai-api-test-skill` 的亮点（直接服务于降 token）：
- **SQLite 接口资产索引**：首次全量扫描接口 URL+method，AI 毫秒级定位，省大量 grep
- **前置门禁**：强制声明改哪个文件，防止 AI 大范围误改
- **渐进式披露**：按任务类型只读必要规范文档，控制上下文长度
- **pytest 闭环**：写完必须真跑，按真实报错修到通过

---

## 四、降 token 的五条机制（本目录的设计依据）

1. **召回代替重述** — 只传 3~5 条相关历史用例，不传全部 365 条
2. **索引代替 grep** — SQLite 接口资产索引（来自 ai-api-test-skill）
3. **规则前置代替 LLM 判断** — 枚举约束、必填校验用代码做
4. **方案沉淀代替重复推理** — Skill 固化已验证的 prompt 结构
5. **本地校验代替 LLM 自检** — `py_compile` 级别检查在本地跑
