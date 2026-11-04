"""按项目分文件的知识库存取层——6 类「学习线」资产的唯一入口。

改造背景：这 6 个文件原先都是 `data/kb/<文件>.json` 的全局单文件，换项目时
A 项目的金样例 / 评审反馈 / 规则会串进 B 项目（生成出来的用例带着上一个项目的
页面词）。RAG 索引、断言缓存、selector 映射表早已按项目分文件，这里照同一套模式：

    data/kb/<kind>/<项目名>.json    项目专属
    data/kb/<kind>/_shared.json     项目无关的通用内容（通用评审维度、格式规范…）

两种读法，别混用：

- `load_kb(kind, project)`    **兜底语义**：先读 `<项目>.json`，没有才读
  `_shared.json`，都没有返回空结构。适用于「整体替换」的资产——
  金样例、PRD 章节、文档索引：B 项目的章节绝不能混进 A 项目的需求里。
- `load_merged(kind, project)` **叠加语义**：`_shared` 打底 + `<项目>` 覆盖/追加。
  适用于「约束越攒越多」的资产——评审规则、打回反馈、用户修正样例：
  通用规则对每个项目都成立，项目自己的规则在其上追加，两者都要注入。

写入一律 `save_kb(kind, project, data)`：
- 给了项目名 → `<项目>.json`；
- 项目名为空 → `_shared.json`（纯通用内容，或调用方本来就没有项目上下文）。

项目名走 `store.safe_name`（与 `data/projects/` 同一套转义），所以项目目录名和
知识库文件名永远对得上。
"""

from __future__ import annotations

import json
import os

from core import store

# 6 类资产。新增一类只改这里 + 调用方，路径规则不用再写一遍。
KINDS = ("golden_cases", "review_feedback", "review_rules",
         "review_edits", "prd_baseline_chapters", "prd_docs")

# 列表型（可叠加）；其余按 dict 处理（整体替换）。
LIST_KINDS = ("review_feedback", "review_rules", "review_edits")

# 通用内容的固定文件名；项目名为空时也落这里。
SHARED = "_shared"

# 空=跟随 store.ROOT（单测把 ROOT 指到 tmp，知识库跟着走）；单测也可以把它
# 直接设成另一个目录来隔离。刻意不在 import 时算死路径。
KB_DIR = ""


def root() -> str:
    """知识库根目录（`data/kb`）。"""
    return KB_DIR or os.path.join(store.ROOT, "data", "kb")


def _base(root_dir=None) -> str:
    """取实际使用的根：调用方显式给的（测试/脚本指定）> 模块级 KB_DIR > store.ROOT。"""
    return root_dir or root()


def safe(project: str) -> str:
    """项目名 → 文件名，与 `data/projects/` 同一套转义；空名归 `_shared`。"""
    name = str(project or "").strip()
    return store.safe_name(name) if name else SHARED


def kind_of(name: str) -> str:
    """容忍 `xxx.json` 写法（老代码到处传文件名），统一成 kind。"""
    k = str(name or "").strip()
    if k.endswith(".json"):
        k = k[:-5]
    if k not in KINDS:
        raise ValueError("未知知识库类型 %r，只支持 %s" % (name, list(KINDS)))
    return k


def path_for(kind: str, project: str = "", root_dir=None) -> str:
    return os.path.join(_base(root_dir), kind_of(kind), safe(project) + ".json")


def _empty(kind: str):
    return [] if kind in LIST_KINDS else {}


def _read(path: str):
    """坏文件/缺文件一律当空：知识库读失败不许炸生成链路。"""
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:                            # noqa: BLE001
        return None


def _clean(kind: str, data):
    """类型兜底：列表型拿到 dict（或反之）当空，避免下游 .get/.append 崩。"""
    if data is None:
        return None
    if kind in LIST_KINDS:
        return data if isinstance(data, list) else None
    return data if isinstance(data, dict) else None


def load_kb(kind: str, project: str = "", default=None, root_dir=None):
    """兜底语义：`<项目>.json` → `_shared.json` → 空结构。

    `default` 给调用方指定「都读不到」时的返回值（默认按类型给 [] 或 {}）。
    """
    kind = kind_of(kind)
    data = _clean(kind, _read(path_for(kind, project, root_dir)))
    if data is None:
        data = _clean(kind, _read(path_for(kind, "", root_dir)))   # → _shared.json
    if data is None:
        return _empty(kind) if default is None else default
    return data


def load_merged(kind: str, project: str = "", root_dir=None):
    """叠加语义：`_shared` 打底，项目自己的内容覆盖（dict）或追加（list）。

    项目名为空时就是读 `_shared`，不会重复读同一份。
    """
    kind = kind_of(kind)
    shared = _clean(kind, _read(path_for(kind, "", root_dir))) or _empty(kind)
    if not str(project or "").strip():
        return shared
    own = _clean(kind, _read(path_for(kind, project, root_dir)))
    if own is None:
        return shared
    if kind in LIST_KINDS:
        out = list(own)                       # 项目专属排在前面（更贴近本项目）
        seen = {json.dumps(x, ensure_ascii=False, sort_keys=True) for x in out}
        for item in shared:
            sig = json.dumps(item, ensure_ascii=False, sort_keys=True)
            if sig not in seen:
                seen.add(sig)
                out.append(item)
        return out
    out = dict(shared)
    out.update(own)
    return out


def load_own(kind: str, project: str = "", root_dir=None):
    """只读本项目自己那一份（**不兜底** `_shared`）。写之前必须用它。

    写回如果基于 `load_merged`，通用条目会被整份抄进项目文件，越用越胖；
    所以「读来做注入」用 merged，「读来改」用 own。
    """
    kind = kind_of(kind)
    return _clean(kind, _read(path_for(kind, project, root_dir))) or _empty(kind)


def save_kb(kind: str, project: str, data, root_dir=None) -> str:
    """写 `<项目>.json`；项目名为空写 `_shared.json`。返回落盘路径。"""
    kind = kind_of(kind)
    path = path_for(kind, project, root_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, path)            # 原子替换：写到一半断电不会留半截 JSON
    return path


def has_kb(kind: str, project: str = "", root_dir=None) -> bool:
    return os.path.isfile(path_for(kind, project, root_dir))


def projects(kind: str, root_dir=None) -> list[str]:
    """某类资产下已有专属文件的项目名（不含 `_shared`）。"""
    d = os.path.join(_base(root_dir), kind_of(kind))
    if not os.path.isdir(d):
        return []
    out = [f[:-5] for f in os.listdir(d)
           if f.endswith(".json") and f[:-5] != SHARED]
    return sorted(out)


def items_of(kind: str, data) -> int:
    """条数：列表=元素个数，dict=顶层键数（迁移报告与单测共用一套口径）。"""
    kind = kind_of(kind)
    if kind in LIST_KINDS:
        return len(data) if isinstance(data, list) else 0
    if not isinstance(data, dict):
        return 0
    # 金样例：{sheet: {cases: [...]}} → 按用例条数统计，比顶层 sheet 数有意义
    if kind == "golden_cases":
        return sum(len((b or {}).get("cases") or [])
                   for b in data.values() if isinstance(b, dict))
    return len(data)
