# 给其他 Agent 的提示词 · 第五份：编号分配的"源头通用"修法

> 使用方式：把下面 **「--- 复制开始 ---」到「--- 复制结束 ---」** 之间的内容整段发给另一个 Agent。
> 该 Agent 需要有本仓库读写权限（本份是**要求它改代码**，不是只评审）。
>
> 背景：前四份（结构 / 主链路 / 质量根因 / 编号重号）已由同一个 Agent 执行并提交。
> 最近一轮 `d005f80` 修掉了 `boundary_fill` 的"按本 sheet 最大号续编"，并加了 `scripts/check_case_ids.py` 闸。
> **本份的目标是：把该修复从"修一处"提升为"消灭病根"，并防止同类问题再次出现。**

--- 复制开始 ---

你是资深测试平台工程师。任务：**把"交付稿追加用例编号"这件事收敛成唯一实现，并让"追加后重拍派生表"成为原子动作**。这是对上一轮修复（`d005f80`）的补完——上一轮修对了一处，但同类写法还有遗漏。

## 现状（我已核实，请你先复核再动手）

### 1. 病根：同一个"取最大号续编"逻辑散落多处

上一轮修复确认了根因：`scripts/boundary_fill.py::_append_rows` 修复前按**本 sheet** 最大号续编 → 撞上下一 sheet 已占号段。修复后改为续全表最大号。

但我扫了全仓，**还有同类问题**：

| 位置 | 当前写法 | 判断 |
|---|---|---|
| `scripts/boundary_fill.py:215` | `f"UI-{next_no:03d}"`（已改全表最大） | ✅ 上一轮已修 |
| **`scripts/case_gap_fill.py:198`** | `f"UI-{(max(nums) + 1) if nums else 1:03d}"`，`nums` 来自 **`ws.iter_rows()` 本 sheet** | ❌ **同一个 bug，换了个文件** |
| `core/agents/case_agent/delivery_fixes.py:258` | `_max_platform_no(cases, wb)` | ✅ 语义是全稿 |
| `scripts/repair_delivered.py:89` | `nxt += 1` 续全表 | ✅ 语义对 |
| `web/chain_hook.py:54` | `CH-{seq:03d}` 独立前缀 | ✅ 不冲突（CH 与 UI 分属不同命名空间） |
| `core/agents/case_agent/sheets_v32_delivery.py:156` | `T-{max+1}` 待澄清编号 | 属另一命名空间，但**同一类隐患**，请评估是否一并收敛 |

**`scripts/postprocess.py:156` 调用了 `case_gap_fill.append_xlsx`**——也就是说这个孪生 bug 在 web 主链路的后处理里**是活的**。

### 2. 追加用例后，派生表不重拍

`boundary_fill` / `case_gap_fill` 往交付稿追加用例后，**「结构映射」「需求追溯表」「用例评审表」三张表不会重算**。上一轮 Agent 自己把这条记为"遗留（属另一缺陷，未做）"。
但从源头看这不是"另一个缺陷"——**追加用例改变了用例集合，这三张表的输入就变了**。任何一次追加之后不重拍，表就是过期快照。

已有现成工具 `scripts/refresh_selfcheck.py`（重算「说明与覆盖自检」），但**它只重拍自检页**，结构映射/追溯表/评审表是否在它范围内？请核实。

### 3. 唯一性闸存在但没接进门禁

`scripts/check_case_ids.py` 是最新一轮新增的独立闸（`--fix` 只重编重号行、先自动备份）。**它目前是手动工具，没有接进 `ci_gate.py` 或交付流程**。

## 要你做的事

### A. 收敛编号分配（核心）

在 `core/agents/case_agent/spec_io.py`（编号的唯一真源，`write_workbook` 已在此实现全簿连编）新增一个**公开函数**，例如：

```python
def next_case_ids(wb, prefix: str = "UI", n: int = 1) -> list[str]:
    """扫全簿所有 {prefix}-NNN 单元格，返回从全簿最大值+1 起的 n 个连号。"""
```

要求：
- **纯函数**（输入 wb、输出列表，不改 wb）；
- 能处理"表头不在第 1 行"（`check_case_ids.py` 已有 `HEAD_SCAN = 8` 的做法，参考它）；
- 能处理"编号列不存在 / sheet 为空"；
- **按前缀隔离**（UI 和 CH、T 互不影响）；
- 有单测：至少覆盖 ①多 sheet 重号时取对最大值 ②表头不在首行 ③空簿 ④不同前缀互不干扰。

然后把 `boundary_fill.py`、`case_gap_fill.py`、`repair_delivered.py`、`delivery_fixes.py` 四处**改为调用它**（`repair_delivered`/`delivery_fixes` 若本就语义正确，至少统一到同一实现，避免下次有人改错一边）。

**注意**：在 `core` 里实现、在 `scripts` 里调用是允许的（已有先例）；**反过来不允许**（我核实过 `core` 目前不 import `scripts`，要保持）。

### B. 把"追加用例 + 重拍派生表"做成原子动作

1. 先核实 `refresh_selfcheck.py` 的重算范围：它**是否**覆盖「结构映射」「需求追溯表」「用例评审表」？如果不覆盖，需要把重算逻辑补齐或新增一个函数。
2. 在 `boundary_fill` / `case_gap_fill` 的追加流程末尾**自动**触发重算（而不是让用户记得单独跑）。
3. 注意幂等：重算必须可重复执行、结果稳定；如果某张表依赖"需求原文"，拿不到时应**跳过并记日志**，不要静默写空表。

### C. 唯一性闸接进防回归

- `check_case_ids.py` 的核心扫描逻辑（`scan()`）抽成可 import 的函数，测试直接调它，不必走 CLI。
- 若 `ci_gate.py` 有可扩展的维度（我看到 `collect_unit` / `collect_generate` / `collect_pass_rate` / `collect_drift` 四个 `collect_*`，以及 `dims.append({...})`），**评估**要不要加一维"交付稿编号唯一性"。如果 CI 环境里没有交付稿，就不要硬接——改为在 `tests/` 里加一条**对 `data/projects/` 下现存交付稿的只读校验**，有交付稿就必须 0 重号，没交付稿就 skip。请二选一并说明理由。

## 必须遵守的项目铁律（请读 `AGENTS.md` 确认）

- 单文件 ≤400 行（`tests/test_file_size_budget.py` 有闸，scripts 也在扫描根内，排除 `archive/`）。
- 判据红线不改；**不为凑分改逻辑**（`SESSION_STATE.md` 2026-11-22 "绝不刷分"）。
- 业务词不进通用层：新增函数里不许出现"车牌号""订单"等业务词，只认 `prefix` 参数。
- 改动影响"怎么用/怎么配/路径/数字口径"时，**同一轮**更新 `README.md` 与 `docs/PROJECT_PROMPT.md`。
- 提交前跑全量 `pytest`，并报告通过数 / 失败数；**存量红灯要明确标出是"HEAD 既有"还是本轮引入**。

## 验收标准（请逐条给出证据）

1. `case_gap_fill.append_xlsx` 在一个"前一个 sheet 尾部与后一个 sheet 头部号段相邻"的构造场景下，追加用例**不产生重号**——请写一条最小复现测试（不依赖真实交付稿）。
2. `next_case_ids` 被四处调用点使用，`grep` 全仓不再出现"按本 sheet `ws.iter_rows` 取 max 再 +1 生成 UI 编号"的写法（`sheets_v32_delivery` 的 T- 请单独说明是否收敛及理由）。
3. 追加用例后，结构映射/追溯表/评审表的条数与实际一致（给一条断言或脚本输出）。
4. `pytest` 全绿（存量红灯除外，需列出）。
5. 现有两份交付稿（商数 336 条、冷链 1219 条）**`check_case_ids` 仍报 0 重号**（不能因本次改动引入回归）。

## 输出格式

1. **复核结论**：我列的表格哪些属实、哪些不成立（附行号）
2. **改点清单**：文件 → 函数 → 改什么，一行一条
3. **新函数设计**：签名、边界条件处理、单测清单
4. **C 的取舍**：为什么选 CI 维度 / 报告测试 / 两者都做
5. **验收证据**：逐条对应上面的 5 条标准
6. **遗留**：明确写出本轮**不修**的、以及理由

--- 复制结束 ---
