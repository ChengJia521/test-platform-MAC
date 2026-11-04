---
name: report-archive-spec
description: 测试产物（用例文件、Allure 报告、脚本）的目录结构与命名规范。当需要保存测试产物、生成报告目录或按模板导出用例文件时使用。
---

# 测试产物归档规范

目标：产物命名统一、可追溯、按项目-日期聚合，首页统计和报告生成都依赖它。

## 目录结构

```
data/
├── projects/<项目名>/
│   ├── cases/                        # 用例文件（最终交付物）
│   │   └── 【项目名】-测试用例-20261025.xlsx
│   ├── ui/<run_id>.json              # UI 执行记录
│   └── api/<run_id>.json             # 接口执行记录
└── reports/<项目名>-<日期>/
    ├── allure-results/               # allure-pytest 标准输出
    ├── report.html                   # 渲染后的报告
    ├── meta.json                     # 项目/时间/用例数/摘要
    └── test_ui_generated.py          # 生成的脚本（留档）
```

## 命名规则

### 用例文件

```
【项目名】-测试用例-<YYYYMMDD>[-n].xlsx
```

- 项目名用 `【】` 包裹，便于按项目筛选
- 同日再次生成时加 `-2`、`-3`，**不要覆盖**
- 实现见 `core/store.py` 的 `save_case_file()`，自动处理序号

### 报告目录

```
<项目名>-<YYYYMMDD>/
```

不用 `【】`（目录名避免特殊字符），项目名中的 `/ \ : * ? " < > |` 和空格
统一替换为 `-`。

### 项目名净化

```python
re.sub(r'[\\/:*?"<>|\s]+', "-", name).strip("-. ")[:60] or "未命名项目"
```

---

## Excel 导出：保留原模板格式

**不要用代码重建工作簿**（会丢列宽、表头颜色、冻结窗格）。

正确做法：

1. 打开用户上传的**原始模板文件**
2. 只写数据行，样式全部继承
3. 目标 sheet 不存在时才创建，并从第一个 sheet 复制表头样式

导出前必须清空旧数据行，否则重复导出会叠加。
**注意合并单元格只读**，清空前先 `unmerge_cells`（否则 `AttributeError: 'MergedCell' object attribute 'value' is read-only`）。

实测保留项：表头底色 `FF4472C4`、加粗、冻结窗格 `B2`、7 列列宽、其他 12 个 sheet。

---

## Allure 报告（无 Java 方案）

本机可能没有 allure CLI 和 Java。替代方案：

- `allure-pytest` 生成标准 `allure-results/*-result.json`
- 用纯 Python 渲染单文件 HTML（`core/reporter/allure_lite.py`）

统计口径：

| 状态 | 中文 | 颜色 |
|---|---|---|
| passed | 通过 | 绿 #2da44e |
| failed | 失败 | 红 #cf222e |
| broken | 错误 | 黄 #bf8700 |
| skipped | 跳过 | 灰 #57606a |

---

## 首页统计依赖

首页的项目卡片与日期分组完全依赖上述结构：

- 项目 = `data/projects/` 下的目录名
- 用例总数 = 遍历各 xlsx 首个含「用例标题」的 sheet，数非空行
- 日期分组 = 从文件名正则提取 `-(\d{8})(?:-\d+)?\.xlsx$`
- UI / 接口执行 = 分别读 `ui/` 与 `api/` 目录，**分开统计不合并**

> 找用例 sheet 时要跳过「需求背景」等封面 sheet，
> 判据是该 sheet 第一行含「用例标题」。

---

## 参考实现

- `test-platform/core/store.py` — 目录、命名、序号、run 记录
- `test-platform/core/exporter/excel_exporter.py` — 保留格式导出
- `test-platform/core/reporter/allure_lite.py` — 无 Java 报告渲染
