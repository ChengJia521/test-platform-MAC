"""侦察的对话框字段捕获（从 recon.py 拆出，控体量）。

解决哪一类问题：弹窗字段标签（菜单图标/路由名称/是否外链…）是断言目标，但整页
快照采不到（对话框默认关闭）。把它们存成 <route>.dialog.N.html，page_evidence 用
`glob("*.html")` 读证据 → 自动认得，证据闸据此把「页面查无此词」翻成命中。

通用性：只认「点击 新增/新建/添加/编辑/修改 类按钮 → 出现 role=dialog 或常见弹窗
容器」这个跨框架形态，不认任何业务按钮文案；每页最多探 6 个、任一环节失败即跳过，
用完必关弹窗恢复页面，绝不拖垮主扫描或污染后续菜单发现。
"""
from __future__ import annotations

import os
import re

# 弹窗容器的跨框架候选（Element / Ant / u-ui / 原生 aria 都能命中）。
_DLG_SEL = ('[role="dialog"], .el-dialog, .ant-modal, '
            '[class*="modal"], [class*="dialog"]')


def _pick_dialog(page):
    """取当前**可见**的弹窗。

    必须带 `:visible`：同一页常驻多个 display:none 的弹窗空壳（真机实测 10 个
    role=dialog），取 DOM 第一个永远命中隐藏壳 → wait_for 必超时 → 一份都采不到。
    取 `.last` 而非 `.first`：弹窗挂载在末尾，越晚出现的越是刚点开的那个。
    """
    return page.locator(_DLG_SEL + ":visible").last


def _safe_count(locator) -> int:
    try:
        return max(0, min(locator.count(), 6))
    except Exception:                            # noqa: BLE001
        return 0


def _capture_dialogs(page, project: str, path: str) -> int:
    """打开页内可开对话框，把字段标签 HTML 采进证据库；返回采到的份数。"""
    try:
        from core.ui import page_evidence as _ev, selector_map
    except Exception:                            # noqa: BLE001
        return 0
    try:
        kb_dir = os.path.join(_ev.ROOT, selector_map.safe_project(project))
        os.makedirs(kb_dir, exist_ok=True)
    except OSError:
        return 0
    fname = (path.strip("/") or "index").replace("/", "-")
    try:
        triggers = page.locator("button, a, [role=button]").filter(
            has_text=re.compile(r"新增|新建|添加|编辑|修改"))
    except Exception:                            # noqa: BLE001
        return 0
    n = min(_safe_count(triggers), 6)
    captured = 0
    for i in range(n):
        try:
            triggers.nth(i).click(timeout=2000)
        except Exception:                        # noqa: BLE001
            # 真实点击被全屏遮罩/装饰画布挡住（真机 2026-11-15 冷链：弹窗字段
            # 一条没采到，执行期 20+ 条卡在「找不到弹窗字段」）→ 事件派发兜底，
            # 与 menu_nav._nav_menu 同一实证、同一手法。
            try:
                h = triggers.nth(i).element_handle(timeout=1500)
                if h is None:
                    continue
                h.dispatch_event("click")
            except Exception:                    # noqa: BLE001
                continue
        dlg = _pick_dialog(page)
        try:
            dlg.wait_for(state="visible", timeout=2500)
        except Exception:                        # noqa: BLE001  没弹窗（跳转/抽屉/提示）→ 忽略
            try:
                triggers.nth(i).press("Escape")
            except Exception:                    # noqa: BLE001
                pass
            continue
        try:
            html = dlg.inner_html()
            if html and len(html) > 30:
                out = os.path.join(kb_dir, f"{fname}.dialog.{captured + 1}.html")
                with open(out, "w", encoding="utf-8") as fh:
                    fh.write(html)
                captured += 1
        except Exception:                        # noqa: BLE001
            pass
        # 关弹窗恢复页面，避免影响后续菜单发现
        try:
            dlg.locator("button").filter(
                has_text=re.compile(r"取消|关闭|×|X")).first.click(timeout=1500)
        except Exception:                        # noqa: BLE001
            try:
                page.keyboard.press("Escape")
            except Exception:                    # noqa: BLE001
                pass
    return captured
