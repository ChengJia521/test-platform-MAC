# 注册表 / 配置 JSON Schema 规范

> 机械校验的真源是 `core/registry_schema.py`（纯函数，`validate_xxx(data) -> list[str]`，
> 空列表 = 合法）。本文是人读版；两边不一致时**以代码为准并提 issue**。
> 校验原则：**只报错不修复、非致命**——加载器对不合规数据 `warnings.warn` 后照旧降级，
> 绝不让一条坏条目打断整条生成链路。

## 1. 选择器侦察表（一页一文件）

路径：`data/kb/selectors/<项目>/<页面>.json`（侦察产物，TTL 见 `_meta.ttl_days`）

```json
{
  "_meta": {"project": "…", "page": "/vehicle-query", "url": "…",
             "recon_at": "…", "ttl_days": 7, "count": 64, "groups": []},
  "<元素名>": {"role": "tab", "name": "历史轨迹", "id": "tab-track",
                "count": 1, "tag": "div", "cls": "…", "kind": "icon-btn",
                "context": "历史轨迹", "manual": true},
  "<元素名>@<上下文>": {…}
}
```

约束：
- 顶层是 `{元素名: 条目}` 对象；`_` 前缀键（`_meta`）豁免；
- 条目**必须有至少一个定位锚点**：`css / role / id / placeholder / cls / text` 之一非空；
- `count`（若有）必须是非负整数；`role`（若有）必须是字符串；
- 同名不同 tab 的条目用 `名字@上下文` 作键（`@` 后是 tab 名）。

## 2. 选择器注册表

路径：`data/kb/selectors/<项目>/selector_registry.json`

```json
{"/vehicle-query::click:导出数据": {"target": "导出数据", "role": "button",
                                     "name": "导出数据", "cls": "…"}}
```

约束：
- 键格式 `路径::动作:目标`（正则 `^.+::.+:.+$`）；
- 条目同侦察表（必须有定位锚点）；`target` 决定合并进侦察表时挂哪个名字。

## 3. 断言缓存

路径：`data/kb/assertions/<项目>.json`

```json
{"_meta": {}, "skipped": {},
 "rows": {"<预期结果片段>": {"code": "expect(page.locator(\"body\")).to_contain_text(\"未通过\")",
          "kind": "det|llm|weak|todo", "evidence": "probe_stage7.json#…",
          "at": "2026-10-29 16:48"}}}
```

约束：
- `rows` 必须是对象；每条 `code` 必须是 `expect(...)` 语句；
- `kind ∈ {det, llm, weak, todo}`；
- **平台红线**：`kind ∈ {det, llm}` 时 `evidence` 必须非空（断言必须有页面证据）。

## 4. 项目配置（`data/projects/<项目>/config/`）

| 文件 | schema | 校验器 |
|---|---|---|
| `skip_rules.json` | `{"rules": [{"match": 标题子串, "reason": 文案}]}` | `validate_skip_rules` |
| `precondition.json` | `{"plate": "云F03786D", "query_button": "查询", "wait_ms": 8000}`（未知字段报错） | `validate_precondition` |
| `ci_gate.json`（也可放仓库根 `config/`） | `{"min_passed": int, "max_violations": int, "unit_timeout": int, "min_judgeable": number, "min_pass_rate": number, …}` | `validate_ci_gate` |
| `plates.json` | `{"pools": {…}, "assignments": {用例标题: 车牌}}`（脚本侧消费，暂不做强校验） | — |
| `defect_webhook.json` | `{"enabled": bool, "dry_run": bool, "url": "…", "template": "zentao|yunxiao|generic", "push_categories": [...]}`（core/defect_push 内校验） | — |
| `intent_routes.json` | `{"routes": [{"intent": …, "keywords": [...], "priority": int}]}`（core/intent_router 内校验） | — |

## 5. 词表叠加文件（`config/vocab_<kind>.json`）

见 §C3（core/ui/vocab.py）。四类：

```json
// vocab_steps.json
{"verbs": ["长按"], "vocab": [{"code": "LONGPRESS", "action": "click", "re": "^长按\\s*(?P<obj>.+)$"}],
 "vague": ["秒开"],
 "examples": [{"family": "点击", "pattern": "点击 + 【按钮】", "example": "点击【开始巡检】"}]}

// vocab_scenario.json
{"words": {"overflow": ["超上限"]}, "patterns": {"overflow": "超上限"},
 "labels": {"overflow": "超限：提示超过上限"}}

// vocab_names.json
{"aliases": {"查询": ["检索"]}, "gates": {"开始查询": ["开始校验"]},
 "icon_hints": {"返回": ["button.query-panel-header__back"]}}

// vocab_alias.json
{"row_alias": {"开始时间在6个月之前": "查询时段回溯超180天"}}
```

校验器：`validate_vocab(kind, data)`，kind ∈ `steps / scenario / names / alias`。

## 6. 快速校验一个文件

```bash
PYTHONPATH= python -c "from core.registry_schema import validate_file; \
print(validate_file('data/projects/商用大数据/config/precondition.json'))"
```
