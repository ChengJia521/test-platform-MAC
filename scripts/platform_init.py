#!/usr/bin/env python3
"""项目脚手架（开源通用化 C5，2026-10-30）。

`python scripts/platform_cli.py init <项目名>` 背后的实现：一键建出接入平台
所需的**最小**目录与配置模板——

    data/projects/<项目名>/
      cases/ui/            用例归档（真源，xlsx；10 列规范见平台 README）
      data/                数据文件（上传模板 xlsx）、登录态、产物
      config/              项目配置（plates/skip_rules/precondition/
                           defect_webhook/intent_routes + 词表叠加 vocab_*.json）
      docs/                项目自己的交接文档
    data/kb/selectors/<项目名>/          侦察映射表（首跑 recon 自动生成）
    data/kb/assertions/<项目名>.json     断言缓存（生成期只读，人工/LLM 灌入）

幂等：已存在的文件一律不覆盖（--force 也不覆盖配置，只补缺失项）——脚手架
绝不能碰项目已经调好的配置。纯离线，不访问任何环境。
"""

from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:          # 直接跑 `python scripts/platform_init.py` 也能 import core
    sys.path.insert(0, ROOT)

from core import store  # noqa: E402  项目目录一律走 store，临时作用域才生效

_DIRS = ("cases/ui", "data", "config", "docs")


def _w(path: str, data) -> bool:
    """写 JSON/文本；已存在不覆盖，返回是否新写。"""
    if os.path.isfile(path):
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if isinstance(data, (dict, list)):
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)
    else:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(str(data))
    return True


_TPL_SKIP = {"rules": [], "_meta": {
    "note": "标题含 match 子串的用例，生成期直接 @pytest.mark.skip(reason)。"}}

_TPL_PRECONDITION = {"key_field": "", "key_value": "", "query_button": "",
                     "wait_ms": 8000,
                     "_meta": {"note": "前置导航：用例只写了「在详情页点X」却没写"
                                       "怎么到详情页时，平台用它先查一次。key_field="
                                       "查询键的控件名（本项目事实，如订单号/交易号/"
                                       "手机号），key_value=环境里确有其数据的键值；"
                                       "两者留空则平台只补切页签并留 TODO，绝不猜。"}}

_TPL_WEBHOOK = {"enabled": False, "dry_run": True, "url": "",
                "template": "generic",
                "push_categories": ["产品缺陷"],
                "_meta": {"note": "三红线：默认 dry-run；只推产品缺陷；指纹幂等。"}}

_TPL_INTENT = {"routes": []}

_TPL_ENV_PROFILE = {
    "base_url": "",
    "accounts": [{"role": "角色甲", "note": "可访问全部模块"},
                 {"role": "角色乙", "note": "受限角色，说明差异点"}],
    "data_sets": {"数据集甲": "环境里确有的前置数据（说明每条用例能查到什么）"},
    "deps": [{"name": "外部接口甲", "available": True, "note": "可选说明"}],
    "_meta": {"note": "只填环境里**确实存在**的事实：侦察看不到账号/数据/依赖，"
                      "这三类只能由人提供。留空的项平台不会猜，只会进待澄清。"
                      "示例里的甲/乙请替换为本项目真实角色与数据集名。"}}

_TPL_PLATES = {"pools": {}, "assignments": {},
               "_meta": {"note": "pools=环境里确有数据的主键值池（按领域自定名，如订单号/"
                                 "交易号池）；assignments=用例标题→主键值 的显式替换。"
                                 "键值必须真实可查，平台不会替你想一个。"}}


def _readme(name: str) -> str:
    return f"""# {name} —— 平台接入项目

由 `python scripts/platform_cli.py init {name}` 生成。

## 目录

- `cases/ui/`：用例归档（真源）。xlsx 固定 10 列：编号/用例标题/前置条件/测试步骤/
  预期结果/优先级/备注/页面菜单/测试结果/截图；一模块一 sheet。
- `data/`：上传数据模板（xlsx）、`ui_storage_state.json` 登录态、run 产物。
- `config/`：项目配置。`path()` 查找顺序 config/ → data/（遗留）→ 内置默认。
  - `precondition.json`：前置导航（key_field 查询键控件名 / key_value 键值 /
    query_button / wait_ms）
  - `skip_rules.json`：声明式跳过
  - `defect_webhook.json`：缺陷推送（默认 dry-run）
  - `intent_routes.json`：意图路由项目词
  - `plates.json`：主键值池与用例替换（文件名沿用历史，内容与领域无关）
  - `vocab_steps.json` / `vocab_scenario.json` / `vocab_names.json` /
    `vocab_alias.json`：词表叠加（可选；不建文件 = 平台内置默认）
- `docs/`：项目交接文档。

## 快速开始

```bash
# 1. 放入用例：cases/ui/<项目名>-UI测试用例.xlsx
# 2. 侦察（登录一次，产出选择器映射表）
python scripts/platform_cli.py recon --project {name}
# 3. 生成脚本（离线）
python scripts/platform_cli.py generate --project {name}
# 4. 子集 → 全量
python scripts/platform_cli.py full --project {name}
```

schema 与校验：`docs/schemas/registry_schema.md`；离线校验任意配置：
`python scripts/platform_cli.py validate <json路径>`。
"""


def init_project(name: str, force: bool = False, base_dir: str = "",
                 kb_dir: str = "") -> int:
    """建项目骨架；返回 0/1。幂等：已有文件不覆盖。

    base_dir / kb_dir 留空 = 平台真实项目区（store.project_dir）与 data/kb。
    演示/评估类用途由调用方传评估区路径，或用 eval_area.temp_projects() 包住，
    这样 `data/projects/` 永远只留用户自己的项目。
    """
    name = str(name or "").strip()
    if not name:
        print("[init] 项目名不能为空")
        return 2
    base = base_dir or store.project_dir(name)
    kb_root = kb_dir or os.path.join(ROOT, "data", "kb")
    created: list[str] = []
    for d in _DIRS:
        p = os.path.join(base, d)
        if not os.path.isdir(p):
            os.makedirs(p, exist_ok=True)
            created.append(d + "/")
    cfg = os.path.join(base, "config")
    for fname, tpl in (("skip_rules.json", _TPL_SKIP),
                       ("precondition.json", _TPL_PRECONDITION),
                       ("defect_webhook.json", _TPL_WEBHOOK),
                       ("intent_routes.json", _TPL_INTENT),
                       ("env_profile.json", _TPL_ENV_PROFILE),
                       ("plates.json", _TPL_PLATES)):
        if _w(os.path.join(cfg, fname), tpl):
            created.append("config/" + fname)
    kb_sel = os.path.join(kb_root, "selectors", store.safe_name(name))
    if not os.path.isdir(kb_sel):
        os.makedirs(kb_sel, exist_ok=True)
        created.append("data/kb/selectors/%s/" % store.safe_name(name))
    kb_assert = os.path.join(kb_root, "assertions", "%s.json" % store.safe_name(name))
    if _w(kb_assert, {"rows": {}, "skipped": {}, "_meta": {}}):
        created.append("data/kb/assertions/%s.json" % store.safe_name(name))
    if _w(os.path.join(base, "README.md"), _readme(name)):
        created.append("README.md")
    print("[init] 项目「%s」骨架就绪：%s" % (name, base))
    print("[init] 本次新建 %d 项：%s" % (len(created), "、".join(created)
                                        if created else "（全部已存在，未覆盖）"))
    print("[init] 下一步：把用例 xlsx 放进 cases/ui/，然后"
          " `python scripts/platform_cli.py recon --project %s`" % name)
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(init_project(sys.argv[1] if len(sys.argv) > 1 else ""))
