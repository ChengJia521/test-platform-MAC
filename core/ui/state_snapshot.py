"""动作后 DOM 快照：把「点完查询之后」的页面也留在证据库里。

为什么需要（2026-11-03 断言证据复盘）：130 条断言缓存里 28 条证据只到
`text_unverified#`——断言要的那句话，静态快照里没有、探针也没采到。而这一批
里过半是**结果区**的东西（列名「定位时间」「经纬度」、统计「查询成功0条」、
明细里的具体值）：它们只有查询结果渲染出来之后才存在于 DOM，侦察时页面一片
空白，自然抓不到。

探针本就已经把「有效查询」跑成固定最后一轮（结果区就靠它），缺的只是**那一
刻的 DOM 没有被保存**——探针只把 diff 出来的几行文本写进 `state_facts`。
所以这里补一刀：有效查询成功后就地存一份整页 HTML。

命名与 `selector_map.artifacts` 一致，只在扩展名前插 `.probe`：
`vehicle-query.html`（静态）→ `vehicle-query.probe.html`（查询后），
页签/面板同样带后缀，互不覆盖。同目录、同 glob 规则，`page_evidence` 与
`assertion_evidence_infer` 不用改一行就能读到——这是选这个位置的原因。

只存 HTML 不存截图：截图探针每轮都在存（`state_facts.shot_of`），而断言取证
要的是文本，PNG 帮不上，多存一份只是占磁盘。
"""

from __future__ import annotations

import glob
import os
import re

from core.ui import selector_map

SUFFIX = ".probe.html"
MAX_BYTES = 4 * 1024 * 1024     # 单页 HTML 上限，超了不存（防异常页面把目录撑爆）


def path_of(project: str, path: str, context: str = "") -> str:
    """动作后快照的落盘路径（与静态快照同目录、同上下文后缀规则）。"""
    _png, html = selector_map.artifacts(project, path, context)
    base = html[:-5] if html.endswith(".html") else html
    return base + SUFFIX


def is_after(name: str) -> bool:
    """这个文件名是不是「动作后」快照（证据串据此标注来源，别与静态快照混谈）。"""
    return str(name or "").endswith(SUFFIX)


def save(page, project: str, path: str, context: str = "") -> str:
    """存一份当前 DOM，返回文件名；任何失败都返回空串，绝不抛。

    探针是「生成前的可选增强」，存快照失败不该让整轮侦察红掉——这句约束
    和 `state_probe` 其余部分一致，不能因为多存一个文件就把这层破掉。
    """
    target = path_of(project, path, context)
    if not str(project or "").strip() or not str(path or "").strip():
        return ""
    try:
        html = page.content()
    except Exception:                            # noqa: BLE001  页面正跳转/浏览器已断
        return ""
    html = str(html or "")
    if not html.strip() or len(html.encode("utf-8", "ignore")) > MAX_BYTES:
        return ""
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(html)
        return os.path.basename(target)
    except OSError:
        return ""


def files(project: str) -> list[str]:
    """本项目已存的全部动作后快照（审计/报告统计用）。"""
    proj = re.sub(r"[\\/:*?\"<>|]", "-", str(project or "").strip()) or "未命名"
    return sorted(glob.glob(os.path.join(selector_map.MAP_ROOT, proj, "*" + SUFFIX)))
