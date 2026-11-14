"""侦察的目标页进不去时，按**需求原文写明的菜单路径**逐级点进去。

为什么需要（2026-11-14 实测）：侦察靠扫当前页的侧边菜单发现入口，可登录落点
页的侧边栏可能根本没有指向目标页的链接——冷链的「社会主体管理」就是这种：
`page_fields({"page":"社会主体"}) → available: ["/resourceVisual/coldStorageResource"],
count: 0`，整条「侦察→实测事实→用例措辞」链路断在这里。而 PRD 4.8.2 明写
「内网"平台运营管理 → 用户与权限管理 → 社会主体管理"菜单」，路径本来就有。

口径：
- 路径只从 `prd_pages.paths`（需求原文）来，不猜、不造名字；
- 只在调用方给了 hints（这次要测哪几页）时才动，hints 空 → 返回空，行为与改造前一致；
- 点击复用生成脚本同一份 `_nav_menu`（`menu_nav.MENU_HELPERS`）：它已经处理了
  折叠态 `display:none`、全屏画布遮罩、三层以上分组展开——这三条都是真机实证过的坑，
  这里重写一遍只会重现它们。
"""

from __future__ import annotations

import re

from core.ui import prd_pages
from core.ui import recon_collect as rc
from core.ui import recon_scan as scan

_SEP = re.compile(r"\s*(?:>|＞|→|›)\s*")
MAX_PATHS = 3          # 一次最多按几条路径点进去；每条都要逐级点，慢且容易撞限流


def targets(project: str, hints, limit: int = MAX_PATHS) -> list[str]:
    """命中的 PRD 菜单路径（按 hints 过滤，返回完整路径串）。

    命中判定与 `_hint_first` 同口径：双向包含（提示含菜单名 / 菜单名含提示）。
    """
    hs = [str(h or "").strip() for h in (hints or []) if str(h or "").strip()]
    if not hs:
        return []
    out: list[str] = []
    for path in prd_pages.paths(project):
        segs = [x for x in _SEP.split(str(path or "")) if x]
        if len(segs) < 2:
            continue
        tail = segs[-1]
        if any(h == tail or h in tail or tail in h for h in hs):
            if path not in out:
                out.append(path)
    return out[:limit]


def walk(page, paths, limit: int = MAX_PATHS, take=None) -> list[str]:
    """逐条路径点进去，返回真正到达的页面路径（去重、保序）。

    单条路径点不动只跳过：目标页采不到是「少一份快照」，把整轮侦察拖垮才是事故。

    `take(path)` 在**每次点进成功后立刻**回调：调用方要当场扫这一页，否则等
    walk 全跑完页面已停在最后一条路径上，前面的页采出来全是最后一页的内容
    （2026-11-15 实测：`/system/dept` 快照存的是社会主体页的 44 个元素——
    名字对、内容错，比采不到更难发现）。
    """
    got: list[str] = []
    ns = None
    for raw in list(paths or [])[:limit]:
        segs = [x for x in _SEP.split(str(raw or "")) if x]
        if len(segs) < 2:
            continue
        if ns is None:
            ns = scan.click_ns()
        try:
            # 只传最后两级：三层以上的中间分组由 _nav_menu 自己逐个展开兜住。
            ns["_nav_menu"](page, segs[-2], segs[-1])
        except Exception:                      # noqa: BLE001  这条点不到，换下一条
            continue
        try:
            path = rc.path_of(page.url)
        except Exception:                      # noqa: BLE001
            continue
        if path and path not in got:
            got.append(path)
            if take is not None:
                take(path)
    return got
