"""项目配置统一加载器（开源通用化的地基，2026-10-30）。

为什么要有这个模块：此前 6 类项目配置（plates / defect_webhook / ci_gate /
intent_routes / skip_rules / precondition / data_factory）散在
`data/projects/<项目>/data/` 与仓库根目录，读取点各自拼路径——换一个项目要改
七八处代码。现在统一为：

    查找顺序（`path()`）：
      1. data/projects/<项目>/config/<name>     ← 唯一真源（新）
      2. data/projects/<项目>/data/<name>       ← 遗留位置（兼容旧项目）
      3. config/<name>                          ← 平台级（如 ci_gate.json）
      4. <仓库根>/<name>                        ← 遗留位置（如根目录 ci_gate.json）
    都不存在 → 返回 None，调用方用**内置默认值**兜底，绝不阻断生成。

- `load()` 带进程内缓存 + `clear_cache()` 测试钩子（动态建删项目目录的用例必须清）；
- `migrate()` 把遗留位置的配置**复制**到 config/（幂等，不删旧文件——旧路径
  留着当 fallback，历史脚本/文档里的路径不失效）；
- `init_config()` 给脚手架用：落一套带注释字段的空模板（见 scripts/platform_cli.py）。

所有 JSON 的结构校验在 `core/registry_schema.py`；这里只管「找到文件、安全读出」。
"""

from __future__ import annotations

import json
import os
import re
import shutil

__all__ = ["project_dir", "config_dir", "path", "load", "migrate",
           "clear_cache", "read_json"]

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CACHE: dict[str, object] = {}


def safe_name(project: str) -> str:
    """项目名清洗：文件系统禁用字符换成 -（与 skip_rules 同口径）。"""
    return re.sub(r"[\\/:*?\"<>|]", "-", str(project or "").strip()) or "未命名"


def project_dir(project: str) -> str:
    """项目根目录。统一走这里：`TEST_PLATFORM_PROJECTS_DIR` 可整体换区。

    评估/演练要把项目放到持久评估区（`data/eval/gen_upgrade/projects/`），
    以前各处硬拼 `data/projects` 导致环境档案、选择器、跳过规则读不到，
    前置条件全部退化成通用兜底（2026-12-14 评审定位）。
    """
    base = os.environ.get("TEST_PLATFORM_PROJECTS_DIR") or os.path.join(
        _ROOT, "data", "projects")
    return os.path.join(base, safe_name(project))


def config_dir(project: str) -> str:
    return os.path.join(project_dir(project), "config")


def platform_config_dir() -> str:
    """平台级 config/（仓库根下），放 ci_gate.json 这类跨项目配置。"""
    return os.path.join(_ROOT, "config")


def path(project: str, name: str, scope: str = "all") -> str | None:
    """按查找顺序返回第一个存在的配置文件路径；都没有 → None。

    scope="project"：只搜项目自己的 config/ 与 data/（项目级配置专用——
    全局回退会和调用方自己的「全局→项目」分层重复，intent_routes 就吃过亏）。
    scope="all"（默认）：项目 → 平台 config/ → 仓库根 → 全局 data/。
    """
    name = str(name or "").strip()
    if not name:
        return None
    cands = [os.path.join(config_dir(project), name)]
    if project:
        cands.append(os.path.join(project_dir(project), "data", name))
    if scope != "project":
        cands.append(os.path.join(platform_config_dir(), name))
        cands.append(os.path.join(_ROOT, name))
        cands.append(os.path.join(_ROOT, "data", name))
    for p in cands:
        if os.path.isfile(p):
            return p
    return None


def clear_cache() -> None:
    """测试钩子：项目目录可能被用例动态创建/删除，缓存必须能清。"""
    _CACHE.clear()


def read_json(p: str, default=None):
    """安全读 JSON：坏文件/编码错 → default（配置坏不当阻断）。"""
    try:
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:                          # noqa: BLE001
        return default


def load(project: str, name: str, default=None, cache: bool = True):
    """读配置 JSON：path() 找不到 → default；带缓存。"""
    p = path(project, name)
    if p is None:
        return default
    key = os.path.abspath(p)
    if cache and key in _CACHE:
        return _CACHE[key]
    got = read_json(p, default)
    if cache:
        _CACHE[key] = got
    return got


def migrate(project: str, names: list[str]) -> list[str]:
    """把遗留位置的配置复制到 config/（幂等）；返回本次实际迁移的文件名。

    只复制不删除：旧路径继续作为 fallback 存在，历史脚本不失效。
    """
    moved: list[str] = []
    for name in names:
        src = path(project, name)
        dst = os.path.join(config_dir(project), name)
        if src is None or os.path.abspath(src) == os.path.abspath(dst):
            continue
        os.makedirs(config_dir(project), exist_ok=True)
        if not os.path.isfile(dst):
            shutil.copy2(src, dst)
            moved.append(name)
    return moved
