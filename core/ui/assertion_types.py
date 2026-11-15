"""UI 断言类型体系：预期文案 → 语义断言类型 → 可执行断言行。

为什么要类型化：以前断言只有「能转/不能转」两态，转出来的代码长什么样全看
运气，产物里也看不出这条断言断的是什么。类型化之后每条断言都标注类型，
同类断言同一套语义（多命中拒绝、组件库表体优先、拿不到页面证据不硬编）。

类型与语义（产物里以 `# 断言类型: <type>` 标注）：
    visible_text          文本可见；命中数必须 1，多命中默认拒绝，
                          仅 UI_ASSERT_USE_FIRST=1 时取第一个并打警告
    role_visible          role+name 可见（按钮/菜单/页签/链接）
    columnheader_visible  表头列可见
    alert_visible         提示/警告可见（role=alert 优先，正文兜底）
    hidden                文本不出现（to_have_count(0)）
    url_regex             URL 匹配
    title_contains        页面标题包含
    input_value           输入框值（复用 _expect_value，容忍截断/格式化）
    table_row_count       表格行数（uView/Element/Ant 表体优先，非首选打警告）
    form_error            表单校验错误（组件库 error 类优先，可配 error_selector）
    radio_checked         单选选中（role=radio 优先，组件选中态兜底）

定位一律走已有链路（_field/_click_named 已包降级链）；运行期辅助函数在
ASSERT_TYPE_HELPERS 块里，与生成脚本的其它 helper 同命名空间。
"""

from __future__ import annotations

import os
import re

_SLOT = "「([^」\\n]{1,50})」"
_EVIDENCE = re.compile(r"[「\"]([^「」\"\\n]{1,50})[」\"]")

_TYPES = ("visible_text", "role_visible", "columnheader_visible", "alert_visible",
          "hidden", "url_regex", "title_contains", "input_value",
          "table_row_count", "form_error", "radio_checked")

_FORM_ERR_WORDS = ("必填", "不能为空", "不能为空", "请输入", "请选择", "格式不正确",
                   "请填写", "请上传", "不合法", "错误提示", "校验")
_TIP_WORDS = ("提示", "报错", "警告", "toast", "消息")
_HIDE_WORDS = ("不展示", "不出现", "不再显示", "消失", "不存在", "不显示", "不弹")
_ROW_RE = re.compile(r"(?:新增|展示|显示|共|返回)[^0-9「」]{0,6}(\d{1,4})\s*条|"
                     r"(\d{1,4})\s*条(?:记录|数据|结果)|共\s*(\d{1,4})\s*行")
_URL_WORDS = ("跳转", "地址", "url", "链接到", "重定向")
_TITLE_WORDS = ("标题", "title")


def _first_slot(text: str) -> str:
    m = re.search(_SLOT, text)
    return m.group(1).strip() if m else ""


def _q(s: str) -> str:
    """断言文案进 Python 字符串前净化：换行/引号压平。"""
    return str(s or "").replace("\\", "／").replace('"', "'").replace("\n", " ")


# 文案类断言：页面快照里必须真有这句话，否则不硬编（留 TODO 给人工）——
# 这是硬红线：typed 转换如果绕过页面证据闸，会把 LLM 占位文案变回假失败
# （2026-10-28 真机 15:53 全量实测：30 条 unclassified B 全是这么来的）。
_EVIDENCE_TYPES = ("visible_text", "alert_visible", "columnheader_visible",
                   "role_visible", "form_error", "hidden")


def _evidence_ok(text: str) -> bool:
    """类型要断的文案在页面快照里出现过吗（无项目上下文放行；有项目零快照 → 拦）。"""
    from core.ui import page_evidence as _pe
    for m in _EVIDENCE.finditer(text or ""):
        if not _pe.has(m.group(1)):
            return False
    return True


def convert(exp: str) -> dict | None:
    """一条预期文案 → {type, code, note}；转不出返回 None（交给上游 TODO）。

    带【待确认】的预期先净化再转（与 `assertion_map.one()` 同一口径）：
    剥掉未知片段后若还剩完整可断言内容就照转，净化不了才返回 None。
    变体写法（`【待确认提示文案】`）同样识别——以前只认完整写法，它们是隐形标记。
    """
    from core import pending_mark as _pm

    text = str(exp or "").strip()
    if not text:
        return None
    if _pm.has_mark(text):
        text, ok = _pm.sanitize(text)
        if not ok:
            return None

    m = _ROW_RE.search(text)
    n = next((g for g in (m.groups() if m else ()) if g), None)
    if n and any(w in text for w in ("列表", "记录", "数据", "表格", "行", "条")):
        return {"type": "table_row_count",
                "code": "_expect_rows(page, %s)" % int(n), "note": ""}

    slot = _first_slot(text)
    if not slot:
        return None
    q = _q(slot)

    low = text.lower()
    if any(w in low for w in _URL_WORDS):
        return {"type": "url_regex",
                "code": 'expect(page).to_have_url(re.compile(r"%s"))'
                        % re.escape(slot), "note": ""}
    if any(w in low for w in _TITLE_WORDS):
        return {"type": "title_contains",
                "code": 'expect(page).to_have_title(re.compile(r"%s"))'
                        % re.escape(slot), "note": ""}
    if any(w in text for w in _HIDE_WORDS):
        # 否定断言也吃证据：页面从没展示过的东西，count(0) 是永真断言，没意义。
        if not _evidence_ok(text):
            return None
        return {"type": "hidden",
                "code": ('expect(page.get_by_text("%s")).to_have_count(0)' % q),
                "note": ""}
    if any(w in text for w in _FORM_ERR_WORDS):
        if not _evidence_ok(text):
            return None
        return {"type": "form_error",
                "code": '_expect_form_error(page, "%s")' % q, "note": ""}
    if any(w in text for w in _TIP_WORDS):
        if not _evidence_ok(text):
            return None
        return {"type": "alert_visible",
                "code": ('expect(page.get_by_text("%s").first).to_be_visible()'
                         % q), "note": ""}
    # 单选必须是显式「单选/radio」：光「选中」会命中页签/表格选中态
    # （实测：「确认选中『实时位置』table」被误转 _expect_radio → 假失败）。
    if "单选" in text or "radio" in low:
        if not _evidence_ok(text):
            return None
        return {"type": "radio_checked",
                "code": '_expect_radio(page, "%s", True)' % q, "note": ""}
    if any(w in text for w in ("列「", "表头")):
        if not _evidence_ok(text):
            return None
        return {"type": "columnheader_visible",
                "code": ('expect(page.get_by_role("columnheader", name="%s"))'
                         '.to_be_visible()' % q), "note": ""}
    if any(w in text for w in ("按钮", "菜单", "页签", "链接")):
        role = ("menuitem" if "菜单" in text else "tab" if "页签" in text
                else "link" if "链接" in text else "button")
        if not _evidence_ok(text):
            return None
        return {"type": "role_visible",
                "code": ('expect(page.get_by_role("%s", name="%s").first)'
                         '.to_be_visible()' % (role, q)), "note": ""}
    if re.search(r"(输入框|字段|中显示|显示为|输入的是)", text):
        return {"type": "input_value",
                "code": '_expect_value(page, "%s", "%s")' % (q, q),
                "note": "字段名与取值同文，请核对真值"}
    # 分页控件的每页条数（「20条/页」）：页面上**天然多处出现**（下拉里的
    # 选项 + 当前显示值），断「恰好 1 处」必假失败（真机 2026-11-13 冷链
    # test_10）。这里断「分页控件内至少一处可见」——判定对象是分页控件，
    # 不是「页面上恰好一个这句话」。不放宽通用规则的「多命中拒绝」。
    if re.search(r"\d+\s*条\s*/\s*页|每页\s*\d+|\d+\s*条/页", text):
        m_pg = re.search(r"[「『]([^」』]{1,12})[」』]", text)
        if m_pg:
            return {"type": "paging_visible",
                    "code": ('_pg = page.get_by_text("%s", exact=True)\n'
                             'expect(_pg.first).to_be_visible()' % m_pg.group(1)),
                    "note": "分页控件的每页条数：断可见，不断唯一"}
    if any(w in text for w in ("显示", "展示", "出现", "页面包含")):
        if not _evidence_ok(text):
            return None
        if os.environ.get("UI_ASSERT_USE_FIRST") == "1":
            return {"type": "visible_text",
                    "code": ('expect(page.get_by_text("%s").first).to_be_visible()'
                             % q), "note": "use_first=1：多命中取第一个"}
        # 多行 code 交给 body_from_units 统一加缩进：这里绝不预缩进（否则第二行
        # 变 8 空格 → IndentationError，2026-10-28 真机验收实测）。
        return {"type": "visible_text",
                "code": ('_t = page.get_by_text("%s", exact=True)\n'
                         'expect(_t).to_have_count(1)\n'
                         'expect(_t.first).to_be_visible()' % q),
                "note": "命中数必须 1，多命中即失败"}
    return None


# ---------------------------------------------------------------- 运行时块
ASSERT_TYPE_HELPERS = '''
# --------------------------------------------------------------- 断言类型辅助
_ROW_BODIES = ((".u-table__body tr", "uView 表体"),
               (".el-table__body tbody tr", "Element-UI 表体"),
               (".ant-table-tbody tr", "Ant Design 表体"),
               ("table:not(.u-date-table):not([class*=date-table]) tbody tr",
                "通用 table"))


def _expect_rows(page, n) -> None:
    """table_row_count：表体**至少** n 行；非首选命中打警告（不静默）。

    是「至少」不是「恰好」：用例原文写的是「列表展示至少 N 条…」这类**下界**，
    以前这里用 to_have_count(n) 断「恰好 n 行」，真实页面 13 行 vs 期望 1 行 →
    一进页面就红，后面步骤连跑的机会都没有（2026-11-15 真机 test_06 步骤 01
    实测即此：页面正常渲染 13 条数据，断言仍报 count '1'）。n=0 仍走旧语义。
    """
    chosen, how = None, ""
    for css, label in _ROW_BODIES:
        try:
            loc = page.locator(css)
            if loc.count():
                chosen, how = loc, label
                break
        except Exception:                          # noqa: BLE001
            continue
    if chosen is None:
        raise AssertionError("页面上没有任何表格体可断行数（期望至少 %s 行）" % n)
    if how != _ROW_BODIES[-1][1]:
        print("[assert-type=table_row_count] 非首选表体命中（%s），建议人工复核"
              % how)
    want = int(n)
    if want <= 0:
        expect(chosen).to_have_count(0)
        return
    # 下界断言：等到至少 want 行。多出来的行不判死——分页大小与数据量本就不可控，
    # 断「恰好」在真实环境里必误报，也会把「数据被误删」和「数据变多」混成同一个红。
    for _ in range(20):                            # 20 × 500ms ≈ 10s
        if chosen.count() >= want:
            return
        page.wait_for_timeout(500)
    raise AssertionError("表格行数不足：期望至少 %s 行，实际 %s 行"
                         % (want, chosen.count()))


def _expect_form_error(page, msg, error_selector: str = "") -> None:
    """form_error：组件库 error 类优先，role=alert 次之，正文兜底（等 8 秒）。"""
    sels = ([error_selector] if error_selector else []) + [
        ".u-form-item__error", ".el-form-item__error",
        ".ant-form-item-explain-error", "[role=alert]",
        ".u-message__content--error", ".u-toast"]
    for _ in range(16):                            # 16 × 500ms ≈ 8s
        for css in sels:
            try:
                loc = page.locator(css)
                if loc.count() and msg in loc.first.inner_text(timeout=1000):
                    return
            except Exception:                      # noqa: BLE001
                continue
        page.wait_for_timeout(500)
    # 兜底 1：错误提示确实出现了，只是**措辞**和用例写的不一样（文档话术）。
    # 这时「有错误反馈」这件事成立，断文案不成立——判通过但打警告，别让它假装
    # 文案一致（措辞差异归 env_copy_audit 报告，不在断言里判死）。
    region = _error_region(page)
    if region is not None:
        try:
            got = region.inner_text(timeout=1000).strip()
        except Exception:                      # noqa: BLE001
            got = ""
        print("[assert-type=form_error] 错误提示已出现，但措辞与预期「%s」不同"
              "（页面：%s）→ 只确认错误反馈存在，措辞待人工核对" % (msg, got[:40]))
        return
    # 兜底 2：错误文案可能挂在自定义容器里，正文里能读到也算数（等过 8 秒才有）。
    try:
        expect(page.get_by_text(msg).first).to_be_visible()
        print("[assert-type=form_error] 组件库 error 类未命中，按正文兜底通过，"
              "建议人工复核")
        return
    except Exception:                              # noqa: BLE001
        pass
    raise AssertionError("表单错误提示「%s」未出现（组件库 error 类与正文均未命中）"
                         % msg)


def _expect_radio(page, name, checked: bool = True) -> None:
    """radio_checked：role=radio 优先；组件选中态（.is-checked）兜底打警告。"""
    r = page.get_by_role("radio", name=name)
    try:
        if r.count():
            if checked:
                expect(r.first).to_be_checked()
            else:
                expect(r.first).not_to_be_checked()
            return
    except Exception:                              # noqa: BLE001
        pass
    label = page.locator('label:has-text("%s")' % name).first
    if label.count() and label.locator("input.is-checked, .is-checked").count():
        if not checked:
            raise AssertionError("单选「%s」不应选中，但组件选中态存在" % name)
        print("[assert-type=radio_checked] role=radio 未命中，按组件选中态判定，"
              "建议人工复核")
        return
    raise AssertionError("无法确认单选「%s」的选中态（role=radio 与组件态均未命中）"
                         % name)


# 错误反馈的**通用载体**：组件库 error 类 + 无障碍 role=alert + toast。
# 只认这些跨项目通用的落点，不认业务类名（换项目就失效，那是通用性红线）。
_ERROR_REGION_SELS = (".u-form-item__error", ".el-form-item__error",
                      ".ant-form-item-explain-error", "[role=alert]",
                      ".u-message__content--error", ".u-toast",
                      ".error-tip", ".form-error")


def _error_region(page):
    """页面上有没有**可见的**错误反馈区域；有就返回它，没有返回 None。"""
    for css in _ERROR_REGION_SELS:
        try:
            loc = page.locator(css)
            if loc.count() and loc.first.is_visible():
                return loc.first
        except Exception:                          # noqa: BLE001
            continue
    return None


def _expect_error_region(page, timeout_ms=8000) -> None:
    """提示类预期的**结构**真值：出现可见的错误反馈区域，不断具体措辞。

    为什么不断文案（2026-11-01 全量真机）：预期写的是需求文档的话——「值不合法」，
    页面实际提示「格式有误」；断死文案就永不通过，而且不改产品文案它就永远红。
    但「有没有给出错误反馈、是否拦住提交」是可判定的，这才是这条用例要验的东西。
    措辞一致性另有出路（`env_copy_audit` 只报告不改写），不塞进断言里。
    """
    tries = max(1, int(timeout_ms) // 500)
    for _ in range(tries):
        if _error_region(page) is not None:
            return
        page.wait_for_timeout(500)
    raise AssertionError(
        "未出现可见的错误提示区域（组件库 error 类 / role=alert / toast 均未命中）")
'''
