---
name: api-test-E10
description: 接口自动化脚本编写规范与接口资产索引。当需要生成 pytest + requests 接口自动化脚本、维护已有接口脚本、按 URL 查重避免重复实现、或执行 pytest 并按真实报错循环修复时使用。核心价值：SQLite 接口索引大幅减少 grep 与 token 消耗。
argument-hint: "[new|maintain]"
license: MIT
---

# api-test-E10（test-platform 适配版）

上游来源：[buer2233/ai-api-test-skill](https://github.com/buer2233/ai-api-test-skill)（MIT）。
已去除对其私有目录结构（`test-automation/E10自动化/...`）的硬绑定，
保留被验证有效的部分：**接口资产 SQLite 索引**、**编码规范**、**核心原则**。

未迁移（本项目用不到）：mitmproxy 抓包服务、Java Controller 分析、
ProcessOn 脑图、hooks 与 evals。

## 适用范围

- 生成 `pytest + requests` 接口自动化脚本
- 维护/修复已有接口脚本、更新断言与参数
- 按 URL + method 查重，避免重复实现
- 执行 pytest 并根据真实报错循环修复直到通过

**平台里的位置**：【接口测试】栏目。脚本输出到
`data/projects/<项目>/scripts/api/`，用例文件到 `data/projects/<项目>/cases/api/`。

## 核心价值：接口资产索引（省 token 的关键）

`tools/page_api_index.sqlite3` 记录所有已实现的接口方法：

| 字段 | 用途 |
|---|---|
| `api_url` + `method` | 查重主键 |
| `api_name` / `api_desc` | 语义检索 |
| `file` / `class_name` / `line` | 定位实现位置 |

**写脚本前必须先查索引**，命中则复用，未命中才新增。
这替代了全仓库 grep——grep 一次可能烧掉上万 token，索引查询只需几十个。

```python
from skill_utils.api_index_db import load_methods, existing_url_method_pairs
from skill_utils.api_path_match import api_path_matches

rows = load_methods(DB_PATH)                       # 全部已实现接口
pairs = existing_url_method_pairs(DB_PATH)         # (url, method) 集合
# 路径含 {1} 等变量时用 api_path_matches 判定是否已覆盖
```

索引不可用时才回退 grep。

## 前置门禁：先确认任务类型

| 类型 | 信号 | 读取 |
|---|---|---|
| **新增** | 新接口、新用例、补齐链路 | `doc/preflight_gates_new.md`（按需自建） |
| **维护** | 修复、同步链路、回归更新 | `doc/preflight_gates_maintenance.md`（按需自建） |

类型不明确时**先问用户**，不要猜。

## 必须遵守的核心原则

详见 `doc/core_principles.md`。四条最重要的：

1. **最小必要改动** —— 只在指定位置插入，不大面积覆盖，不重构无关代码
2. **UTF-8 与中文安全** —— 写入后必须重新读取校验，`py_compile` 通过
3. **先复用，后新增** —— 查索引命中就复用；新增后必须刷新索引
4. **测试必须闭环** —— 写完必须真跑 pytest，按真实报错修到通过；
   环境问题要区分"代码问题"与"环境问题"并明确上报

## 编码规范

编写任何接口方法或用例前，**必须先 Read `doc/coding_style_guide.md`**。

核心要点：
- 接口方法结构固定（url / payload / headers / assert 状态码 / return json）
- 断言必须基于**真实接口返回**，没有真实返回不凭空补断言
- 警惕"返回完整 response"与"返回 response['data']"两种风格的差异

## 失败排查优先级

按此顺序，不要乱试：

1. 导入路径 `ModuleNotFoundError`
2. 编码问题（成片问号乱码）
3. 装饰器误挂 / 插入位置错误
4. fixture / 前置依赖
5. 登录态 / token / 会话
6. 真实返回与断言不匹配
7. payload 结构不匹配
8. 方法返回层级误判

确认是环境/网络/登录问题（非代码）时，上报用户并说明。

## 输出要求

完成后返回：

```
【接口用例】(N个)
  用例函数名：完整标题

【接口方法】(N个)
  方法名：中文说明

pytest 执行命令 + 通过/失败统计
关键报错与修复过程
最终结果
```

---

## 与平台其他 skill 的分工

| 环节 | 用哪个 |
|---|---|
| 从 PRD / 接口文档生成**测试用例** | `testcase-quality-gate` |
| 把审核后的用例转成 **pytest 脚本** | **本 skill** |
| UI 自动化脚本 | `playwright-script-from-cases` |
| 产物目录与命名 | `report-archive-spec` |
