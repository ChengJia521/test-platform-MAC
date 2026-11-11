"""ego-browser 侦察适配层命令行入口。

把 ego-browser 产出的 artifact JSON（见 core/ui/ego_bridge.py 的 schema 说明）
摄入平台既有侦察产物（selector_registry + 每页 selector_map + 菜单树），
供生成器 / 翻译器 / env_audit / page_texts 零改动消费。

用法：
    python scripts/recon_ego.py --project <项目> --artifact <路径.json> [--root <仓库根>]

这是 recon.py(Playwright) 的**可选**第二来源，不替换既有侦察。
"""
from __future__ import annotations

import argparse
import os
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)


def main() -> int:
    ap = argparse.ArgumentParser(description="ingest ego-browser recon artifact")
    ap.add_argument("--project", required=True)
    ap.add_argument("--artifact", required=True)
    ap.add_argument("--root", default="", help="仓库根（默认当前目录）")
    a = ap.parse_args()

    if not os.path.isfile(a.artifact):
        print("artifact 不存在: %s" % a.artifact)
        return 2
    from core.ui import ego_bridge
    res = ego_bridge.ingest_artifact(a.artifact, a.project, root=a.root)
    print("摄入完成：")
    print("  pages      =", res["pages"])
    print("  entries    =", res["entries"])
    print("  by_page    =", res["by_page"])
    print("  registry   =", res["registry"])
    if res["errors"]:
        print("  errors(%d) = %s" % (len(res["errors"]), res["errors"][:5]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
