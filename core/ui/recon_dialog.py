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
_DLG_PARTS = ('[role="dialog"]', '.el-dialog', '.ant-modal',
              '[class*="modal"]', '[class*="dialog"]')
# `:visible` **必须逐个分支加**：拼在整个逗号串末尾只修饰最后一段，前面几段不受
# 约束（2026-11-15 真机实测：写成 `_DLG_SEL + ":visible"` 时仍匹配到隐藏空壳，
# 点击后拿到 inner_html 长度 0，弹窗字段一份没采到）。
_DLG_SEL = ",".join(s + ":visible" for s in _DLG_PARTS)


def _pick_dialog(page):
    """取当前可见且**真带内容**的那个弹窗。

    真机实测（2026-11-15，社会主体管理·新增主体）：点开弹窗后可见候选有 10 个，
    其中只有一部分含表单——空壳 `role=dialog` 的 innerHTML 长度是 0 或几字节，
    真正承载表单的是 `.u-overlay-dialog`（9700+ 字节）。所以按 innerHTML 长度挑
    最大的，而不是按 DOM 顺序挑 first/last（两者都会随机命中空壳）。
    """
    loc = page.locator(_DLG_SEL)
    try:
        n = loc.count()
    except Exception:                            # noqa: BLE001
        return loc.last
    best, best_len = None, -1
    for i in range(min(n, 12)):                  # 封顶，防异常页面拖慢
        el = loc.nth(i)
        try:
            length = len(el.inner_html(timeout=1500))
        except Exception:                        # noqa: BLE001  取不到就跳过
            continue
        if length > best_len:
            best, best_len = el, length
    return best if best is not None else loc.last


def _safe_count(locator) -> int:
    try:
        return max(0, min(locator.count(), 6))
    except Exception:                            # noqa: BLE001
        return 0


def _trigger_text(locator, i: int) -> str:
    try:
        return str(locator.nth(i).text_content(timeout=1000) or "").strip()
    except Exception:                            # noqa: BLE001
        return ""


# 必填标记：表单库都在必填字段上打星号类 class 或 aria-required，跨框架通用。
_REQUIRED_SEL = '[class*="required"], [aria-required="true"], [required]'
# 弹窗里的提交按钮词（与 `_FORBIDDEN` 无关：这里不点页面按钮，只点弹窗内确认）。
_DLG_OK = re.compile(r"确\s*定|保\s*存|提\s*交|确\s*认")
# 只探「新增/新建/添加」类触发词：**编辑弹窗带着已有数据，点确认可能真的改库**。
_DLG_CREATE = re.compile(r"新增|新建|添加")


def _dialog_required_probe(page, dlg, trigger: str, project: str, path: str,
                          tag: str = "") -> bool:
    """在**新增类**弹窗里不填任何东西直接点确认，采必填校验文案。

    为什么单开：69 条待确认的大头是「弹窗表单的必填/格式提示」，而页面探针
    （`state_probe.probe_page`）被只读纪律拦着——它 `page.reload` 取干净起点、
    只点白名单查询按钮，弹窗里的表单它根本看不见。这里补的正是那一块。

    三道安全闸（缺一不点，**绝不在环境里留下数据**）：
    1. 触发词是 新增/新建/添加（编辑弹窗带默认值，提交=改真数据）；
    2. 弹窗内存在必填标记 —— 有标记才有前端拦截，空提交必被拒；没有标记的
       弹窗可能真的创建一条记录，不碰；
    3. 提交按钮文案是 确定/保存/提交/确认 之一（点了它才可能弹校验）。
    万一还是提交成功（弹窗关闭）→ 如实记 error 让人工核查，不假装什么都没发生。
    """
    if not _DLG_CREATE.search(str(trigger or "")):
        return False
    try:
        if _safe_count(dlg.locator(_REQUIRED_SEL)) == 0:
            return False
        ok_btn = dlg.locator("button").filter(has_text=_DLG_OK).first
        btn_name = re.sub(r"\s+", "", str(ok_btn.text_content(timeout=1500) or ""))
    except Exception:                            # noqa: BLE001
        return False
    from core.ui import state_facts, state_probe
    try:
        before = set(str(dlg.inner_text(timeout=2000) or "").splitlines())
    except Exception:                            # noqa: BLE001
        return False
    error = ""
    try:
        ok_btn.click(timeout=4000)
    except Exception:                            # noqa: BLE001
        return False
    try:
        page.wait_for_timeout(1200)              # 校验是同步渲染，1.2s 够
        after = set(str(dlg.inner_text(timeout=2000) or "").splitlines())
        still_open = True
    except Exception:                            # noqa: BLE001  取不到文本=弹窗已关
        after, still_open = set(), False
    added = [t.strip() for t in (after - before) if state_facts.keep(t.strip())]
    msgs = state_probe._error_msgs(page, root=dlg) if still_open else []
    if not still_open:
        error = "弹窗提交后关闭（可能创建了数据，请人工检查）"
    if not added and not msgs and not error:
        return False
    try:
        state_facts.save(project, path, [{
            "name": "dialog_required_%s" % tag,
            "action": "在「%s」弹窗里不填写直接点【%s】（必填校验探针）" % (trigger, btn_name),
            "added": added, "msgs": msgs, "shot": "", "error": error}])
    except Exception:                            # noqa: BLE001  落盘失败不拦侦察
        return False
    return True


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
        # 弹窗是异步渲染的：点完立刻取，候选还没挂出来。轮询到「可见且带内容」为止。
        dlg, html = None, ""
        for _ in range(6):                       # ≈3s，够 SPA 渲染一个表单
            page.wait_for_timeout(500)
            cand = _pick_dialog(page)
            try:
                html = cand.inner_html(timeout=1500)
            except Exception:                    # noqa: BLE001
                continue
            if html and len(html) > 30:
                dlg = cand
                break
        if dlg is None:                          # 没弹窗（跳转/抽屉/提示）→ 忽略
            try:
                triggers.nth(i).press("Escape")
            except Exception:                    # noqa: BLE001
                pass
            continue
        try:
            out = os.path.join(kb_dir, f"{fname}.dialog.{captured + 1}.html")
            with open(out, "w", encoding="utf-8") as fh:
                fh.write(html)
            captured += 1
        except OSError:                          # noqa: BLE001
            pass
        # 顺手采一次「空表单直接确认」的必填校验文案（三道安全闸见函数注释）。
        try:
            _dialog_required_probe(page, dlg, _trigger_text(triggers, i),
                                   project, path, fname)
        except Exception:                        # noqa: BLE001  探针失败不影响字段捕获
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
