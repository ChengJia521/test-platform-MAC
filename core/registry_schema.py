"""注册表/配置 JSON 的 schema 校验器（开源通用化 C2，2026-10-30）。

设计原则（与平台「配置坏不当阻断」一脉相承）：
- 校验器是**纯函数**：`validate_xxx(data) -> list[str]`，空列表 = 合法；
- 只报错不修复；调用方（加载器）拿到非空列表时 `warnings.warn` 后照旧降级，
  绝不因为一条坏条目把整条生成链路打断；
- 这里也是**文档**：每个 validate_ 前的注释就是该 JSON 的 schema 定义，
  规范全文见 `docs/schemas/registry_schema.md`。

覆盖的 JSON：
- 选择器侦察表  data/kb/selectors/<项目>/<页面>.json
- 选择器注册表  data/kb/selectors/<项目>/selector_registry.json
- 断言缓存      data/kb/assertions/<项目>.json
- 项目配置      config/{skip_rules,precondition,ci_gate,env_profile,vocab_*}.json
"""

from __future__ import annotations

import os
import re

# 选择器两表的校验已拆到独立模块（单文件 300 行上限），这里只做门面导出。
from core.registry_schema_selectors import (  # noqa: F401
    validate_selector_entry, validate_selector_page, validate_selector_registry,
)
from core.registry_schema_generic import (  # noqa: F401
    validate_business_words, validate_recon_keywords, validate_trace_boundary,
)

__all__ = ["validate_selector_entry", "validate_selector_page",
           "validate_selector_registry", "validate_assertions",
           "validate_skip_rules", "validate_precondition",
           "validate_ci_gate", "validate_vocab", "validate_env_profile",
           "validate_business_words", "validate_trace_boundary",
           "validate_recon_keywords", "validate_file"]

_KINDS = ("det", "llm", "weak", "todo")
# 断言代码的合法开头：原生 expect，或平台自有断言 helper（`_expect_value` /
# `_expect_not_empty` / `_expect_any_text` 这些，内部本来就包着 expect，
# 而且 `assertion_map._sanitize` 会把 `to_have_value` 主动改写成它们）。
# 只认 expect( 会把平台自己产的断言判成不合规——校验规则必须跟着实现走。
_OK_CALL = ("expect(", "await expect(", "_expect_")
_VOCAB_KINDS = ("steps", "scenario", "names", "alias", "failure")


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def validate_assertions(data) -> list[str]:
    """断言缓存：{"rows": {预期文本: {code, kind, evidence?, at?}}}。

    平台红线「断言必须有页面证据」在这里落成机械校验：det/llm 级必须带
    evidence（weak/todo 是给人工的，允许空）。
    """
    if not isinstance(data, dict) or not isinstance(data.get("rows"), dict):
        return ["断言缓存必须是含 rows 对象的结构"]
    errs: list[str] = []
    for k, v in data["rows"].items():
        where = "断言「%s…」" % str(k)[:24]
        if not isinstance(v, dict):
            errs.append("%s必须是对象" % where)
            continue
        code = str(v.get("code") or "")
        if not code.strip():
            errs.append("%s code 为空" % where)
        elif not code.lstrip().startswith(_OK_CALL):
            errs.append("%s code 必须是 expect(...) 或平台断言 helper（_expect_*）语句"
                        % where)
        kind = str(v.get("kind") or "llm")
        if kind == "override":
            errs.append("%s 覆盖标记要写在 override 布尔字段，kind 只能是 %s"
                        % (where, "/".join(_KINDS)))
        elif kind not in _KINDS:
            errs.append("%s kind=%s 不在 %s" % (where, kind, "/".join(_KINDS)))
        if kind in ("det", "llm") and not str(v.get("evidence") or "").strip():
            errs.append("%s（%s）缺 evidence——断言必须有页面证据" % (where, kind))
    return errs


def validate_skip_rules(data) -> list[str]:
    """跳过规则：{"rules": [{"match": 标题子串, "reason": 文案}]}。"""
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        return ["skip_rules 必须是含 rules 数组的结构"]
    errs: list[str] = []
    for i, r in enumerate(data["rules"]):
        if not isinstance(r, dict) or not str(r.get("match") or "").strip():
            errs.append("rules[%d] 缺 match（标题子串）" % i)
    return errs


def validate_env_profile(data) -> list[str]:
    """环境档案：{base_url, accounts:[{role,note}], data_sets:{名:说明}, deps:[{name,available}]}。

    只校验**结构**，不校验内容：角色名/数据集名/依赖名都是环境事实，
    平台没有资格判断对错，只负责「读不出来时别崩」。
    """
    if not isinstance(data, dict):
        return ["env_profile 必须是对象"]
    errs: list[str] = []
    if "base_url" in data and not isinstance(data["base_url"], str):
        errs.append("base_url 必须是字符串")
    acc = data.get("accounts")
    if acc is not None:
        if not isinstance(acc, list):
            errs.append("accounts 必须是数组")
        else:
            for i, a in enumerate(acc):
                if not isinstance(a, dict):
                    errs.append("accounts[%d] 必须是对象" % i)
                elif not str(a.get("role") or "").strip():
                    errs.append("accounts[%d] 缺 role" % i)
                elif not isinstance(a.get("note", ""), str):
                    errs.append("accounts[%d].note 必须是字符串" % i)
    sets = data.get("data_sets")
    if sets is not None:
        if not isinstance(sets, dict):
            errs.append("data_sets 必须是「名称→说明」的对象")
        else:
            for k, v in sets.items():
                if not isinstance(v, str):
                    errs.append("data_sets.%s 的说明必须是字符串" % k)
    deps = data.get("deps")
    if deps is not None:
        if not isinstance(deps, list):
            errs.append("deps 必须是数组")
        else:
            for i, d in enumerate(deps):
                if not isinstance(d, dict):
                    errs.append("deps[%d] 必须是对象" % i)
                elif not str(d.get("name") or "").strip():
                    errs.append("deps[%d] 缺 name" % i)
                elif "available" in d and not isinstance(d["available"], bool):
                    errs.append("deps[%d].available 必须是 true/false" % i)
    return errs


def validate_precondition(data) -> list[str]:
    """前置导航：{"key_field": 控件名, "key_value": 键值, "query_button": 按钮,
    "wait_ms": 正整数}。`plate` 是 key_value 的历史别名，只为存量项目保留。
    `key_applies`（2026-12-02）：键值适用的模块关键词，不命中的模块不写这行
    前置（避免"另一类对象的页面标着本类对象键值"这类错配）。
    `data_pool`（2026-11-06）：数据池来源描述符，供 `pre_data` 做「前置数据与
    正文同源」核对；file/list_key/field 必填且为字符串，status 可选。"""
    if not isinstance(data, dict):
        return ["precondition 必须是对象"]
    _ok_keys = ("key_field", "key_value", "plate", "query_button", "wait_ms",
                "data_pool", "key_applies")
    errs = ["%s 必须是字符串" % k for k in ("key_field", "key_value", "plate",
            "query_button") if k in data and not isinstance(data[k], str)]
    if "wait_ms" in data and not (_is_int(data["wait_ms"]) and data["wait_ms"] > 0):
        errs.append("wait_ms 必须是正整数")
    ka = data.get("key_applies")
    if isinstance(ka, list):
        errs += ["key_applies[%d] 必须是非空字符串" % i for i, t in enumerate(ka)
                 if not isinstance(t, str) or not t.strip()]
    elif "key_applies" in data:
        errs.append("key_applies 必须是字符串数组（导航键适用的模块关键词）")
    if "plate" in data and "key_value" not in data:
        errs.append("plate 是历史别名，请改用 key_value（同一个值，语义与领域无关）")
    dp = data.get("data_pool")
    if isinstance(dp, dict):
        errs += ["data_pool.%s 必须是非空字符串" % k for k in ("file", "list_key",
                 "field") if not isinstance(dp.get(k), str) or not dp.get(k, "").strip()]
        if "status" in dp and not isinstance(dp["status"], str):
            errs.append("data_pool.status 必须是字符串")
    elif "data_pool" in data:
        errs.append("data_pool 必须是对象（file/list_key/field[/status]）")
    unknown = [k for k in data
               if k not in _ok_keys and not k.startswith("_")]
    if unknown:
        errs.append("未知字段：%s（合法字段 %s）" % (
            "、".join(sorted(unknown)), "/".join(_ok_keys)))
    return errs


def validate_ci_gate(data) -> list[str]:
    """CI 门禁：数值阈值键类型校验（未知键交给加载器忽略，这里只查类型）。"""
    if not isinstance(data, dict):
        return ["ci_gate 必须是对象"]
    errs: list[str] = []
    for k in ("min_passed", "max_violations", "unit_timeout"):
        if k in data and not _is_int(data[k]):
            errs.append("%s 必须是整数" % k)
    for k in ("min_judgeable", "min_pass_rate", "min_run_cover"):
        if k in data and not isinstance(data[k], (int, float)):
            errs.append("%s 必须是数值" % k)
    for k in ("base_url", "case_xlsx"):
        if k in data and not isinstance(data[k], str):
            errs.append("%s 必须是字符串" % k)
    if isinstance(data.get("min_run_cover"), (int, float)) \
            and not 0 < float(data["min_run_cover"]) <= 1:
        errs.append("min_run_cover 必须落在 (0, 1] 之间（它是覆盖率，不是百分比）")
    return errs


def validate_vocab(kind: str, data) -> list[str]:
    """词表叠加文件（config/vocab_<kind>.json）的形状校验。

    steps: {verbs:[str], vocab:[{code,action,re}], vague:[str],
            examples:[{family,pattern,example}]}
    scenario: {words:{场景:[词]}, patterns:{场景:正则}, labels:{场景:文案}}
    names: {aliases:{名:[别名]}, gates:{名:[前置]}, icon_hints:{名:[css]}}
    alias: {row_alias:{文档措辞:产品文案}}
    """
    errs: list[str] = []
    if kind not in _VOCAB_KINDS:
        return ["未知词表类别：%s（合法：%s）" % (kind, "/".join(_VOCAB_KINDS))]
    if not isinstance(data, dict):
        return ["vocab_%s 必须是对象" % kind]
    if kind == "steps":
        for k in ("verbs", "vague"):
            if k in data and not (isinstance(data[k], list)
                                  and all(isinstance(x, str) for x in data[k])):
                errs.append("steps.%s 必须是字符串数组" % k)
        for i, e in enumerate(data.get("vocab") or []):
            if not isinstance(e, dict) or not e.get("code") \
                    or not e.get("re") or not e.get("action"):
                errs.append("steps.vocab[%d] 缺 code/action/re" % i)
        for i, e in enumerate(data.get("examples") or []):
            if not isinstance(e, dict) or not all(
                    isinstance(e.get(k), str) and e.get(k).strip()
                    for k in ("family", "pattern", "example")):
                errs.append("steps.examples[%d] 缺 family/pattern/example" % i)
    elif kind == "scenario":
        for k in ("words", "patterns", "labels"):
            if k in data and not (isinstance(data[k], dict)
                                  and all(isinstance(x, str) for x in data[k])):
                errs.append("scenario.%s 必须是 字符串→字符串 的对象" % k)
    elif kind == "names":
        for k in ("aliases", "gates", "icon_hints"):
            if k in data and not isinstance(data[k], dict):
                errs.append("names.%s 必须是对象" % k)
    elif kind == "failure":
        for k in ("select_fields", "panel_words"):
            if k in data and not (isinstance(data[k], list)
                                  and all(isinstance(x, str) for x in data[k])):
                errs.append("failure.%s 必须是字符串数组" % k)
    else:                                      # alias
        if "row_alias" in data and not (
                isinstance(data["row_alias"], dict)
                and all(isinstance(x, str) for x in data["row_alias"])):
            errs.append("alias.row_alias 必须是 字符串→字符串 的对象")
        fa = data.get("field_alias")
        if fa is not None and not (
                isinstance(fa, dict) and all(
                    isinstance(v, list) and all(isinstance(x, str) for x in v)
                    for v in fa.values())):
            errs.append("alias.field_alias 必须是 字符串→字符串数组 的对象")
    return errs



def validate_file(p: str, kind: str = "") -> tuple[str, list[str]]:
    """按文件名自动识别类别并校验；返回 (kind, errors)。"""
    base = os.path.basename(str(p))
    if kind:
        pass
    elif base.endswith("selector_registry.json"):
        kind = "selector_registry"
    elif "selectors" in p.replace("\\", "/") and base.endswith(".json") \
            and "registry" not in base:
        kind = "selector_page"
    elif base.startswith("vocab_"):
        kind = "vocab:" + base[len("vocab_"):-len(".json")]
    elif base == "skip_rules.json":
        kind = "skip_rules"
    elif base == "precondition.json":
        kind = "precondition"
    elif base == "ci_gate.json":
        kind = "ci_gate"
    elif base == "env_profile.json":
        kind = "env_profile"
    elif base == "business_words.json":
        kind = "business_words"
    elif base == "trace_boundary.json":
        kind = "trace_boundary"
    elif base == "recon_keywords.json":
        kind = "recon_keywords"
    elif "assertions" in p.replace("\\", "/"):
        kind = "assertions"
    else:
        return "", ["无法识别的配置文件：%s" % base]
    from core.project_config import read_json
    data = read_json(p, None)
    if data is None:
        return kind, ["文件不存在或不是合法 JSON"]
    if kind == "selector_registry":
        return kind, validate_selector_registry(data)
    if kind == "selector_page":
        return kind, validate_selector_page(data)
    if kind == "assertions":
        return kind, validate_assertions(data)
    if kind == "skip_rules":
        return kind, validate_skip_rules(data)
    if kind == "precondition":
        return kind, validate_precondition(data)
    if kind == "ci_gate":
        return kind, validate_ci_gate(data)
    if kind == "env_profile":
        return kind, validate_env_profile(data)
    if kind == "business_words":
        return kind, validate_business_words(data)
    if kind == "trace_boundary":
        return kind, validate_trace_boundary(data)
    if kind == "recon_keywords":
        return kind, validate_recon_keywords(data)
    vk = kind.split(":", 1)[1] if ":" in kind else ""
    return kind, validate_vocab(vk, data)
