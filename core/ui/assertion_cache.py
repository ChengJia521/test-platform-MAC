"""LLM 断言缓存：LLM 只补一次，生成期不再联网。

为什么单独一层：`expected_to_assertion` 是逐条调模型的，98 条用例 300 条预期
不可能每次生成都跑一遍（慢 + 不可复现 + 结果会漂）。所以把「预期原文 → 断言
代码」的映射落成一张表，`data/kb/assertions/<项目>.json`：

    {"rows": {"<预期原文>": {"code": "expect(...)", "kind": "llm",
                            "note": "为什么这么断", "module": "车辆查询"}},
     "skipped": {"<预期原文>": {"reason": "LLM 也转不了的原因"}},
     "_meta": {"updated": "...", "model": "..."}}

生成时 `assertion_map.one()` 在**确定性规则转不出**之后才查这张表（确定性优先，
缓存兜底），所以补断言不影响主路径，也不改变「同一份输入 → 同一份脚本」的可复现性。

红线：缓存命中不校验语义（那是批量补断言脚本 `scripts/fill_assertions.py` 的
责任：它会过 `_validate` + 字面量守卫），这里只负责存取。
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import os
import re
import time

# core/ui/assertion_cache.py → 上三级 = test-platform 根
ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "data", "kb", "assertions")

_CUR: contextvars.ContextVar = contextvars.ContextVar("assertion_cache", default=None)


def key(text) -> str:
    """缓存键：空白归一化后的预期原文（同一句话在不同模块复用同一条断言）。"""
    return re.sub(r"\s+", " ", str(text or "")).strip()


def path_for(project: str) -> str:
    safe = re.sub(r"[\\/:*?\"<>|]", "-", str(project or "").strip()) or "未命名"
    return os.path.join(ROOT, safe + ".json")


_SCHEMA_WARNED: set[str] = set()


def load(project: str) -> dict:
    p = path_for(project)
    if not os.path.isfile(p):
        return {"rows": {}, "skipped": {}, "_meta": {}}
    try:
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:                       # noqa: BLE001  坏文件当空表，别炸生成
        return {"rows": {}, "skipped": {}, "_meta": {}}
    data.setdefault("rows", {})
    data.setdefault("skipped", {})
    data.setdefault("_meta", {})
    try:                                   # schema 校验：只 warn 不阻断（每文件一次）
        from core import registry_schema as _rs
        errs = _rs.validate_assertions(data)
        if errs and p not in _SCHEMA_WARNED:
            _SCHEMA_WARNED.add(p)
            import warnings
            warnings.warn("断言缓存 %s 有 %d 处不合规（首位：%s）"
                          % (p, len(errs), errs[0]))
    except Exception:                      # noqa: BLE001
        pass
    return data


class Cache:
    """一次生成/一次补断言期间的表句柄（save 才落盘，中途失败不留半张表）。"""

    def __init__(self, project: str):
        self.project = str(project or "")
        self.data = load(self.project)

    # ---------------------------------------------------------------- 读
    def lookup(self, text) -> dict | None:
        row = self.data["rows"].get(key(text))
        if isinstance(row, dict) and str(row.get("code") or "").strip():
            if row.get("override"):
                return None        # 覆盖行只走 lookup_override，不当普通兜底
            return row
        return None

    def lookup_override(self, text) -> dict | None:
        """覆盖行：**优先于确定性规则**，用于「规则会把文档措辞断死」的条目。

        `_deterministic` 只按句式猜，猜出来的真值偶尔是需求文档的措辞
        （「结束时间不能早于开始时间」），页面上压根没这句。这类条目只有在
        看过真机证据后才知道该改成什么，所以允许它在规则之前生效
        （2026-10-29 阶段6：18 条断言口径逐条按截图/探针回填）。
        """
        row = self.data["rows"].get(key(text))
        if isinstance(row, dict) and row.get("override") \
                and str(row.get("code") or "").strip():
            return row
        return None

    def skip_reason(self, text) -> str:
        row = self.data["skipped"].get(key(text))
        return str((row or {}).get("reason") or "")

    def stats(self) -> dict:
        return {"cached": len(self.data["rows"]),
                "skipped": len(self.data["skipped"])}

    # ---------------------------------------------------------------- 写
    def put(self, text, code: str, note: str = "", module: str = "",
            kind: str = "llm", weak: bool = False,
            evidence: str = "") -> None:
        """weak=True 表示「结构断言」（非空/可见/URL），没有页面文案可断。

        `evidence` 缺省自动推断（`assertion_evidence_infer`）：断言落库时必须能答出
        「凭什么这么写」。历史条目曾经一条不写，130 条里 75 条无据可查——换项目时
        最致命的不是写错，而是没人知道它当时凭什么算对。
        """
        k = key(text)
        ev = str(evidence or "").strip()
        if not ev:
            try:
                from core.ui import assertion_evidence_infer as _inf
                ev = _inf.infer(code, self.project)
            except Exception:               # noqa: BLE001  推断失败照常落库，别丢断言
                ev = ""
        self.data["rows"][k] = {"code": str(code).strip(), "kind": kind,
                                "evidence": ev,
                                "note": str(note or "")[:200],
                                "weak": bool(weak),
                                "module": str(module or ""),
                                "at": time.strftime("%Y-%m-%d %H:%M")}
        self.data["skipped"].pop(k, None)

    def skip(self, text, reason: str, module: str = "") -> None:
        k = key(text)
        if k in self.data["rows"]:
            return                          # 已有可用断言，不降级成 skip
        self.data["skipped"][k] = {"reason": str(reason)[:200],
                                   "module": str(module or ""),
                                   "at": time.strftime("%Y-%m-%d %H:%M")}

    def save(self, model: str = "") -> str:
        p = path_for(self.project)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        self.data["_meta"] = {"project": self.project, "model": model,
                              "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
                              **self.stats()}
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, ensure_ascii=False, indent=1, sort_keys=True)
        return p


@contextlib.contextmanager
def use(project: str):
    """挂一张表到当前上下文（生成期用）。不传项目 = 空表，行为与改造前一致。"""
    cache = Cache(project) if str(project or "").strip() else None
    token = _CUR.set(cache)
    try:
        yield cache
    finally:
        _CUR.reset(token)


def current() -> Cache | None:
    return _CUR.get()


def lookup_as_assertion(text) -> dict | None:
    """给 `assertion_map.one()` 用：当前上下文有表就查，没有就 None。"""
    cache = _CUR.get()
    return cache.lookup(text) if cache is not None else None


def lookup_override(text) -> dict | None:
    """覆盖行（优先于确定性规则），给 `assertion_map.one()` 入口用。"""
    cache = _CUR.get()
    return cache.lookup_override(text) if cache is not None else None
