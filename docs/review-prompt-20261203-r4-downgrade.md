# 给其他 Agent 的提示词 · 第八份（收尾）：R4 降级为兜底 + 两处修复 + 写入铁律

> 使用方式：把下面 **「--- 复制开始 ---」到「--- 复制结束 ---」** 之间的内容整段发给一个 Agent。
> 要求它**直接改代码并提交**。这是 R4 这条线的收尾。
>
> 背景（必读）：上一轮真实跑批验证（第七份提示词）的结论是 **R4 在正常生成链路上的分数收益为 0**——
> 因为 D/I 缺口早在落盘时就被 `pre_cond.enrich`（`spec_io.write_workbook:240`）填掉了；
> 真实缺口来源（`boundary_fill` 直写）产出的用例又自带四要素。
> 用户决策：**R4 保留，但定位从"提分机制"改为"旁路路径的兜底检测"，并撤掉 `persist`，只留日志。**

--- 复制开始 ---

你是资深测试平台工程师。请**直接实现**下面四件事并提交。这是 R4 线的收尾，不引入新机制。

## 背景：为什么要降级

`core/generator/audit_backfill.py` 是本轮新加的 audit8 D/I 文本回灌层，接在 `web/case_jobs.py::_work()` 第 216 行附近。

真实跑批验证（从 PRD 全新生成）的结论：

1. **正常生成链路上，回灌的提分收益为 0**。原因：`core/agents/case_agent/spec_io.py:240` 落盘时已调 `pre_cond.enrich(cases)`，D 维四要素在回灌之前就已补全。回灌无事可做。
2. **`boundary_fill` 旁路确实不过 `pre_cond`**，但它自己的模板（`core/generator/boundary_spec.py:62` 附近）自带"数据起始状态"等文本，产出条目本身不缺 D/I。
3. **现有回灌的 `persist` 与 `pre_cond` 是"两套逻辑写同一列"**：`case_jobs` 的 `persist` 写前置列时 `pre_cond` 已经写过一次，回灌赢。两者目前输出相近没出事，但这是"两把尺子并行"的隐患——正是项目一直在消灭的问题。

**因此**：回灌不应再"改盘"，只应"报告"。它的价值是：旁路路径（`boundary_fill`、`case_gap_fill`、未来任何直写 xlsx 的脚本）真出 D/I 缺口时，日志里有记录，人可以介入。

## 要做的事

### ① 撤掉 `persist` 的实际调用，回灌改为只诊断

**`web/case_jobs.py`**（约 210-225 行）：
- 删除 `audit_backfill.persist(...)` 调用；
- `backfill()` 的返回值**仍写进 `out["cases"]`** 吗？——**不要**。既然不改盘，也不应改内存：让 `out["cases"]` 保持原样，避免下游（`_maybe_repair_quality` 的 `read_cases`、部分失败统计、条数计算）看到一份与文件不一致的数据。请仔细检查：如果把结果丢弃，`stat` 的统计仍然要能算出来——建议给 `backfill` 增加一个 `apply: bool = True` 参数，`_work` 里传 `apply=False`，只拿 `stat`。
- 日志行保留 `[审计回灌] {summary}`，并把措辞改为体现"只检测不改盘"，例如前面加 `[审计回灌·检测]`。
- **`_resnap_selfcheck` 是否还需要**：如果没有文本改动，自检页不需要重拍。请判断：`_maybe_repair_quality` 仍会改预期列，所以重拍**仍然需要**，但不能因为回灌而重拍。保留 `_resnap_selfcheck`，确认它只服务于返修后的重拍。

**`scripts/boundary_fill.py`**：
- 同样撤掉 `audit_backfill.persist(a.xlsx, fixed)`，改为只打印 `summary`。边界补录条目若缺 D/I，日志里有记录，但不自动改盘（因为它的模板本身已带四要素，缺了说明是真异常，值得人工看）。

### ② 模块定位文档同步

改 `core/generator/audit_backfill.py` 的模块 docstring：
- 开头就写明：**这是旁路兜底检测，不是提分机制**；
- 写明"正常链路已由 `pre_cond.enrich` 覆盖，本模块在正常链路上基本不产出"；
- `backfill()` 的 `apply=False` 语义写清楚；
- 保留 `persist` 函数本身（其他场景可能用），但 docstring 必须标注"**默认不应在生成主链路调用**"，并写明为什么。

### ③ 修 `_account` 的 `user` 回退（真 bug）

`core/generator/pre_cond.py::_account()` 第 73 行只读 `a.get("role")`。冷链项目的 `config/env_profile.json` 里 `accounts` 用的是 `user` 字段、没有 `role`，导致账号读取为空 → D 维账号项缺失 → 回灌全部 skip。

**改法**：
```python
role = str(a.get("role") or a.get("user") or "").strip()
```
- 评估：`user` 与 `role` 语义不同（一个是登录名，一个是角色）。直接回退会不会把登录名当角色写进"账号与角色："？请判断并给出理由；如果认为需要区分，改成 `f"{user}（{role}）"` 或类似格式，并说明格式选择依据。
- 冷链的 `note` 字段写着"实测可见全部 6 个顶部菜单（非受限角色）"——请确认 `note` 是否能提供角色信息；如果能，优先用 `note`，`user` 只作账号名。
- **必须配单测**：覆盖 ① 只有 `role` ② 只有 `user` ③ 两者都有 ④ 都没有（返回空串，不编造）。

### ④ 把"模糊前缀操作交付区"写成 `AGENTS.md` 铁律

上一轮发生过一起事故：Agent 清理自己的产物时用前缀 glob，误把 7 个**既有文件**（`【商用大数据】-UI测试用例-20261203-3.1.1.1、3.1.1.2等10章.xlsx` 等）移进了 `data/eval/verify_r4/`。虽然已立即移回、复核无损伤，但这是**第二次同类事故**——此前已有 `gen_cases.py --units` 覆盖当天交付文件两次。

这属于"会再犯"的约束，应写进 `AGENTS.md`，而非只记在 `SESSION_STATE.md`。

- **位置**：`AGENTS.md` §0.2「提交闸门」或 §0.3「提交纪律」附近，新增一条编号项（保持现有编号风格）。
- **内容要求**：
  - 一句话说清禁令：**清理/移动/删除 `data/projects/` 下的文件时，不得使用前缀/通配匹配**，必须用精确文件名或精确路径列表；
  - 说明为什么：交付文件命名有公共前缀（`【项目】-UI测试用例-…`），前缀 glob 会误伤；
  - 给正确做法：先 `ls` 打印清单并人工确认，或把清理范围限定在**自己刚创建的新目录**内（如 `data/eval/verify_r4/<时间戳>/`），绝不向外扩；
  - 引用两次事故作为出处（不需要详细，一句"已两次事故"即可）。
- **不要**把具体事故的完整复盘写进 `AGENTS.md`——那里只放规则，复盘留在 `SESSION_STATE.md`。

## 必须遵守

- `core/generator/audit8*.py` 的判据**一行不改**。
- 不新增业务词；不改 `web/quality_repair_hook.py` 的 V3/V9 逻辑。
- 单文件 ≤400 行。
- 全量 `pytest`，报告通过/失败数；存量红灯标注"HEAD 既有"。
- 改到了"怎么用/路径/口径" → 同轮更新 `README.md` 与 `docs/PROJECT_PROMPT.md`。
- `SESSION_STATE.md` 新增一段：本轮的结论（R4 降级为检测、理由、实测数字）与遗留。

## 验收（逐条给证据）

1. `grep -rn "audit_backfill.persist" web/ scripts/` → 主链路与 `boundary_fill` 均**不再调用**（函数仍在定义处）。
2. `case_jobs._work` 里 `out["cases"]` 在回灌前后**逐条相等**（写一条单测断言）。
3. `[审计回灌·检测]` 日志行格式正确，且有数（无论填或 skip）。
4. `_account` 四个单测通过；用冷链的 `env_profile.json` 实测 `_account` 返回非空。
5. `AGENTS.md` 新增条目的位置、编号、内容符合上面的要求（贴出 diff）。
6. 全量 `pytest` 结果。
7. 两份现成交付稿跑 `scripts/check_case_ids.py` 仍 0 重号（确认本轮未波及编号）。

## 输出格式

1. 改动概览（每文件一行）
2. 验收 1–7 逐条结果与证据
3. `_account` 的格式决策及理由
4. `AGENTS.md` diff
5. 遗留

--- 复制结束 ---
