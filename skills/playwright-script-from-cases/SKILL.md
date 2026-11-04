---
name: playwright-script-from-cases
description: 把测试用例转换成可执行的 Playwright + pytest 脚本。当需要从 Excel/JSON 用例生成 UI 自动化脚本、或判断哪些用例适合自动化时使用。内含抽取门槛、步骤翻译规则与已知局限。
---

# 用例 → Playwright 脚本

目标：把审核过的测试用例转成能跑的 pytest + Playwright 脚本，并诚实标注做不到的部分。

## 什么时候用

- 从用例文件（xlsx/json）生成 UI 自动化脚本
- 判断哪些用例值得自动化
- 生成的脚本跑不通时排查

## 第一步：抽取（决定哪些用例能自动化）

### 抽取门槛

步骤文本含以下任一 UI 操作词才判为可自动化：

```
点击  输入  选择  打开  进入  查看  验证  提示  页面
```

**判为不可自动化的典型情况**（必须给出原因，不能静默丢弃）：

| 情况 | 原因文案 |
|---|---|
| 无测试步骤 | 无测试步骤，无法生成脚本 |
| 步骤不含 UI 操作词 | 步骤不含 UI 操作关键词，偏后端/数据校验 |

实测：35 条用例中 34 条可自动化，1 条因纯数据校验被跳过。

### 人工确认节点

AI 判断的"可自动化"未必准。**生成脚本前让用户勾选**，不要让 AI 全权决定。
这是"减少人工操作但关键节点要审核"的平衡点。

---

## 第 1.5 步：侦察后再写脚本（引自 anthropics/webapp-testing）

**核心模式：Reconnaissance-Then-Action** —— 不要凭猜测写定位器。

```
① 导航到目标页，等 page.wait_for_load_state('networkidle')   ← 动态应用必须等
② 侦察：screenshot(full_page=True) / page.content() / locator('button').all()
③ 从侦察结果里识别真实 selector
④ 才执行动作
```

**常见陷阱**：动态应用**没等 networkidle 就检查 DOM** → 拿到的是空壳，selector 全错。

对项目的意义：当前 `script_generator.py` 是纯靠猜定位器（`get_by_label("车牌号输入框")`），
失败率高。**有了测试环境后**，正确顺序是：

```
载入页面 → 侦察真实 DOM → 建立 selector 映射表 → 再翻译用例步骤
```

selector 映射表可缓存复用，避免每次生成都重新侦察。

## 黑盒使用工具（引自 anthropics/webapp-testing）

> "To accomplish a task, consider whether one of the scripts can help.
> These scripts handle common, complex workflows reliably **without cluttering
> the context window**. Use `--help` to see usage, then invoke directly."

规则：
- **先跑 `--help`，别读源码**。脚本动辄几千行，读进来会污染上下文、烧 token。
- 只有 `--help` 不够、且确认必须定制时，才读源码。

这对本项目直接适用：`core/` 下的工具脚本（导出、解析、统计）都应支持 `--help`，
调用方（包括 AI）先用 `--help` 了解用法，不读实现。

## 第二步：步骤翻译规则

### 输入框填充

优先匹配带字段名的写法：

```
在'车牌号输入框'输入 陕YH0009  →  page.get_by_label("车牌号输入框").fill("陕YH0009")
```

无字段名时退化到第一个 input 并标 TODO：

```
输入 陕YH0009  →  page.locator('input').first.fill("陕YH0009")  # TODO: refine locator
```

### 下拉选择

```
车牌颜色选择蓝色       →  page.get_by_label('车牌颜色').select_option("蓝色")
选择"蓝色"            →  page.get_by_label('车牌颜色').select_option("蓝色")  # TODO: refine locator
```

### 按钮点击

```
点击【查询】           →  page.get_by_role('button', name="查询").click()
```

### 导航

步骤里的"打开/进入/访问"**不单独生成 goto**——函数模板已在开头放好一次
`page.goto(BASE_URL)`。否则会出现重复导航。

### 无法翻译的步骤

```
# TODO 手工补充: 观察车牌颜色控件的选中状态
```

**不要猜**。观测类步骤（观察/查看/确认展示）翻译成代码很容易错，留 TODO 更诚实。

### 预期结果

作为注释附在函数体末尾：

```python
    # 预期: 查询成功，详情页标题区显示车牌号"陕YH0009"、车牌颜色"蓝色"
```

**不要把预期只写成注释**——纯注释等于「跑绿了但什么都没验证」。现在按三层落断言
（见下方「侦察与断言」）：确定性规则优先，转不出的交 LLM，最后留可见性兜底；
原文注释**始终保留**在断言上方。

---

## 第三步：脚本骨架

骨架见下方「侦察与断言」里的 `_step_01_01 + test_01_…` 示例（每步 = 等待 + 动作 + 断言）。
不要在文档里再维护第二份骨架：旧版那套 `page.get_by_label(...).fill()` /
`page.get_by_role(...).click()` 直落写法已被 `step_guard` 审计判为违规。

---

## 浏览器选择（复用本机已装的）

| 场景 | 配置 |
|---|---|
| 用本机 Chrome | `pytest --browser-channel chrome` |
| 用本机 Edge | `pytest --browser-channel msedge` |
| 用 Playwright 自带 chromium | `pytest`（默认，需先 `playwright install`） |

**优先复用本机浏览器**，省一次 ~300MB 下载。

---

## 已知局限（必须告知用户）

1. **定位器靠 AI 猜，会失败**。`get_by_label` 猜的字段名未必与页面 `label` 文本一致。
   保留 `# TODO: refine locator` 让人工补，或跑失败后按报错修。
2. **"一次生成即可用"预期 60~70%**，接口类才能到 85%+。
3. **观测类步骤无法自动化**，只能 TODO。
4. **预期结果未转断言**，脚本能跑但不校验结果——需人工补 `expect()`。
5. **未做数据准备与清理**，跑完可能留脏数据。

---

## 修复过的坑（避免重犯）

| 现象 | 原因 | 修法 |
|---|---|---|
| `KeyError: 'base_url'` | 模板 `.format()` 与字面量 `{...}` 冲突 | 改用 `.replace()` |
| 每个函数两次 `page.goto` | 函数模板 + 步骤翻译各生成一次 | 步骤翻译不再产生 goto |
| docstring 残留 `{name}` | 只替换了 `{base_url}` 和 `{functions}` | 三个占位符一起替换 |
| 选择颜色变成 TODO | 正则未覆盖"选择X颜色" | 补专门的下拉选择规则 |

参考实现：`test-platform/core/ui/script_generator.py`

---

## 好脚本的判据（引自 mattpocock-essentials）

生成后自检这三条，不满足就改：

1. **断言落在可观测结果**：页面文本 / 接口返回 / 落库数据。
   不要生成"验证函数是否被调用"这类断言（实现耦合，重构就崩）。
2. **期望值来自独立真值源**：规格、已知字面量。
   禁止 `assert x == 用代码同样逻辑重算的值`（同义反复，永不失败）。
3. **一个逻辑断言**：一条用例只验证一个测试点。
   测试名描述 **WHAT**（用户关心的能力），不是 HOW。

反例（不要生成）：
```python
def test_查询被调用():            # ❌ 测 HOW，且实现耦合
    assert mock_api.query.called
```
正例：
```python
def test_车辆实时位置查询成功():   # ✅ 测 WHAT
    ...
    assert "陕YH0009" in page.locator(".title").inner_text()
```

---

## 侦察与断言（2026-10-27 已落地，不再是「待实现」）

### 侦察建映射表
`scan_page_for_selectors`（web_agent 工具）＝ goto → `wait_for_load_state('networkidle')`
→ `screenshot(full_page=True)` + `page.content()` 落盘（`data/kb/selectors/<项目>/<页面>.png/.html`）
→ 提取 role/label/text 候选 → 写 `data/kb/selectors/<项目>/<页面>.json`。
表按「项目+页面」缓存、TTL 7 天，**生成器直接复用，不重复登录**；未侦察的页面保持
旧行为（语义链兜底 + `# low-conf`），不报错。

### 预期转断言（三层）
1. **确定性规则**（`core/ui/assertion_map.py`）：按「1、2、3」切预期条目，第 i 条挂第 i 步；
   「不出现 X」→ `not_to_contain_text`、「跳转登录页」→ `to_have_url(re.compile("login"))`、
   「显示/为 X」→ `to_contain_text`。抽到的真值必须**不是**界面构件名（查映射表校验），
   否则断言恒为真（等于没断言）。
2. **LLM 补**（`expected_to_assertion`）：确定性规则转不出的（选中态、请求次数、时间差值）
   才交模型转 `expect(...)`，带 `step_no` 直接回填到对应 step 函数末尾，产出必须过
   白名单校验 + `ast.parse`。
3. **兜底**：一条都转不出时，至少一条 `expect(page.locator("body")).to_be_visible()`，
   **不允许整条用例零断言**，同时保留 `# 预期: …` 原文注释。

---

## 第三步：脚本骨架（每步 = 等待 + 动作 + 断言）

```python
def _step_01_01(page: Page):
    """步骤 01：点击菜单「车辆查询」"""
    _click_named(page, "车辆查询")          # 内部：语义定位 → _ready 等待 → 点击 → _settle
    _dismiss_overlays(page)
    # 预期: 页面默认选中「实时位置」table
    expect(page.locator("body")).to_contain_text("陕YH0009")

def test_01_输入5位车牌号并选择蓝色查询车辆实时位置(page: Page):
    """【正向】…"""
    _goto(page)                              # 打开 + 必登录（SSO 只登一次）
    _dismiss_overlays(page)
    _run_step("01", "点击菜单「车辆查询」", _step_01_01, page)
```

要点：
- 函数名 `test_{序号}_{标题去符号}`，中文可用（Python 3 支持）；step 函数是模块级
  `_step_<用例>_<序号>`，测试函数只做「goto + 逐步调用」，天然 ≤30 行
- **不写裸动作**：`page.get_by_role(...).click()` 这类直接动作会被
  `core/ui/step_guard.py` 审计拦下；一律 `_ready(<locator>).click()` 或 helper
- 定位顺序固定：role → label → text → title/aria → CSS 兜底（CSS 命中会在失败时
  打印 `[fallback-css]`）
- 每个函数只 `goto` 一次；`page: Page` fixture 由 pytest-playwright 提供
- 失败自动截图到 `screenshots/<用例>__<时分秒>.png`，并打印浏览器 console 报错
