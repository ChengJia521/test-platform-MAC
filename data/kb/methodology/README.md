# L2 方法论层 · 知识资产索引

> 本层定位：**项目无关的测试方法论知识**——不随被测项目变化，换项目直接复用。
> 与 L1（项目事实，`data/kb/states|selectors`）、L3（历史用例，规划中）、L4（行业术语，规划中）分层互斥。
>
> 状态（2026-11-11）：**内容沉淀完成；注入/检索机制后置**（接提示词链路、按命中注入、LightRAG 等全部待后续决策）。

## 资产清单

| 资产 | 位置 | 说明 |
|---|---|---|
| V3.2 专业版技能包 | `data/standards/v32_export/` | **真源引用，不复制**。SKILL.md（生成流程/缺陷回归模式）+ 20 个 reference（test_point_validation / delivery_standard / checkpoint_format / eight_dimension_matrix / universal_coverage_matrix / boundary_value_testing / time_and_state 等） |
| 女娲蒸馏提示词 | `nuwa-hendrickson-distill.md`（本目录） | Hendrickson 测试设计启发式蒸馏主提示词 + **8 维覆盖维度定义**（N 正常/B 边界/T 类型/E 异常/A 权限/D 依赖/I 幂等/S 安全）+ 条目质量规则（排他性/生成力）+ 人工评审三步 |
| 10 列用例标准模板 | `case-template-10col.md`（本目录） | 平台输出对齐的 10 列标准：列序、编号、标题、优先级、步骤↔预期、覆盖要求、样式 |

## 入库铁律

1. 每条知识入库前回答：**它让哪条用例从不可用变成可用？** 答不上来不进。
2. **真源唯一**：已在 `data/standards/` 的内容只引用路径，不复制正文（防双份漂移）。
3. 与平台代码冲突时以项目代码为准（规范真源 `core/agents/case_agent/spec_def.py`）。

## 待办（后置，勿提前实施）

- [ ] L2 → 生成提示词的注入点设计与接入
- [ ] L3 历史用例库（交付稿沉淀 + 同模块 few-shot）
- [ ] L4 行业术语层（首份样例：物流行业常用术语，实测当前项目 PRD 缩写词 0 命中，格式=按命中注入）
