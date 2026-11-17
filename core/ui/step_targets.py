"""断言挂载点：这一步有没有页面动作、这条预期该挂到哪一步、能不能降级成弱断言。

从 `script_steps` 拆出来（该文件行数已经顶到上限）。这里只做纯文本判断，
输入是「翻译后的步骤单元」，不依赖生成流程之外的任何状态。
"""

from __future__ import annotations

from core.ui.assertion_tokens import _lit

import re

from core.ui import assertion_map as _am


def has_action(unit: dict) -> bool:
    """这一步有没有真正的页面动作（注释/空行不算）。"""
    for ln in unit.get("lines") or []:
        s = str(ln).strip()
        if s and not s.startswith("#"):
            return True
    return False


def next_action_unit(units: list[dict], cur: dict) -> dict | None:
    """从当前步往后找第一个有动作的步骤（找不到返回 None）。"""
    seen = False
    for u in units:
        if u is cur:
            seen = True
            continue
        if seen and has_action(u):
            return u
    return None


def assigns_field(unit: dict, field: str) -> bool:
    """这一步有没有给该字段赋值（填值/选下拉）。"""
    key = str(field or "")
    for ln in unit.get("lines") or []:
        s = str(ln)
        if f'_select_value(page, "{key}"' in s:
            return True
        if re.search(r'_fill\(page, "%s", "[^"]+"' % re.escape(key), s):
            return True
    return False


def prev_action_unit(units: list[dict], cur: dict, field: str) -> dict | None:
    """往前找第一个「有动作且没给该字段赋值」的步骤。"""
    found = None
    for u in units:
        if u is cur:
            return found
        if has_action(u) and not assigns_field(u, field):
            found = u
    return None


def weak_from_action(unit: dict, row: dict) -> None:
    """状态类预期（「条件录入成功」）落到填过字段的步骤上 → 弱断言：该字段非空。

    为什么这样断：页面**没有**这个文案（真机实测一片假失败，见 page_evidence），
    但「条件已录入」这件事本身可观测——刚填过的输入框值不为空。这类断言不断文案，
    只断结构，所以标成 weak，报告里单列，不冒充强断言。
    """
    if row.get("kind") != "todo" or not _am.is_status_phrase(row.get("exp")):
        return
    m = re.search(r'_fill\(page, "([^"]+)"', "\n".join(unit.get("lines") or []))
    if not m:
        return
    row.update(code=f'_expect_not_empty(page, "{m.group(1)}")',
               kind="weak",
               note=f"弱断言（结构）：「{m.group(1)}」已填入，非空即条件录入成功")


# ---------------------------------------------------------------- 装配后处理

# 异步动作：点击后结果区要等接口返回才渲染（真机实测串行查询 >30s）。断言默认
# 5s 在这里是「假失败发生器」——断言本身是对的，只是等得不够久。
_ASYNC_TRIGGER_RE = re.compile(
    r"点击\【?[^】，。；]{0,14}?(?:查询|校验|上传|导出|搜索|解析)】?|点击🔍"
    r"|开始查询|开始校验|_click_named\(page, \"(?:查询|开始校验|开始查询|上传"
    r"|导出[^\"]*|解析[^\"]*)\"|_upload\(|expect_download")
_ASYNC_WAIT_MS = 60000


def _unit_blob(unit: dict) -> str:
    return " ".join([str(unit.get("raw") or ""), str(unit.get("text") or "")]
                    + [str(ln) for ln in (unit.get("lines") or [])])


def has_async_trigger(units: list[dict], upto: dict) -> bool:
    """当前步（含）之前有没有异步动作——有则后续断言必须放宽等待。"""
    for u in units:
        if _ASYNC_TRIGGER_RE.search(_unit_blob(u)):
            return True
        if u is upto:
            break
    return False


def _bump_timeout(code: str) -> str:
    """给没写 timeout 的 expect 追加 60s；已带 timeout 的不动（规则层的口径优先）。"""
    if "timeout=" in code:
        return code
    return (code.replace(".to_be_visible()", f".to_be_visible(timeout={_ASYNC_WAIT_MS})")
                .replace(".to_be_visible(\n", f".to_be_visible(timeout={_ASYNC_WAIT_MS},\n"))


def post_process(units: list[dict], target: dict, row: dict) -> None:
    """装配期对**最终断言代码**（含确定性/缓存/LLM 回填）做两件通用收口：

    ① 异步等待：当前步之前有「查询/校验/上传/导出」类动作，而断言没写 timeout
       → 追加 60s（2026-11-02 真机 test_35：断言真值正确，5s 等不到异步结果）。
       `_expect_any_text(...)` 的内部轮询秒数同理放宽（真机 test_82）。
    ② 字段别名改写：`get_by_text("X")` 的 X 在页面查无此词、但项目字段别名表里有
       → 改成 `_expect_any_text(page, X, *别名)`（真机判例：文档叫法与页面真值
       不同；别名表在项目配置里，不是代码词表）。
    """
    code = str(row.get("code") or "")
    if not code.startswith(("expect", "_expect")):
        return
    # ② 别名改写（先改写，① 的超时追加才有完整的最终代码）
    m = re.search(r'get_by_text\("([^"]{2,20})"\)\)+\.to_be_visible\(\)', code)
    if m:
        from core.ui import field_alias as _fa
        from core.ui import page_evidence as _ev
        al = _fa.aliases(m.group(1))
        if al and _ev.check(m.group(1)) == "miss":
            extra = "".join(', "%s"' % a for a in al)
            code = (f'_expect_any_text(page, "{_lit(m.group(1))}"{extra})'
                    f'  # 字段别名改写：页面真值见任一叫法')
            row.update(code=code, kind="weak",
                       note=str(row.get("note") or "")
                       + f"；字段别名改写（{' / '.join([m.group(1)] + al)}）")
    # ① 异步等待放宽
    if has_async_trigger(units, target):
        new = _bump_timeout(code)
        if "_expect_any_text(page" in code and "wait=" not in code:
            # _expect_any_text 的等待在 helper 内部，用 wait 参数放宽；
            # 尾部可能带 # 注释（别名改写留的），先摘下改完再接回去。
            main, sep, comment = code.partition("  # ")
            body = main.rstrip()
            if body.endswith(")"):
                new = body[:-1] + f", wait={_ASYNC_WAIT_MS // 1000})" \
                    + (sep + comment if sep else "")
        if new != code:
            row.update(code=new,
                       note=str(row.get("note") or "")
                       + f"；异步动作后等待放宽至{_ASYNC_WAIT_MS // 1000}s")
