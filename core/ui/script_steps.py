"""步骤模块化：把一条用例翻译成 step_01/step_02… 子步骤（每步=等待+动作+断言）。

改造前：整条用例平铺成一坨语句，预期结果只是一段 `# 预期: …` 注释——
脚本能跑绿，但「跑绿」不代表「跑对」，失败也看不出断在第几步。

改造后（2026-10-27）：
    def test_03_xxx(page):
        _goto(page)
        _dismiss_overlays(page)
        def step_01():
            _click_named(page, "菜单甲")
            _dismiss_overlays(page)
            # 预期: 进入「菜单甲」页面且默认选中「页签乙」
            expect(page.locator("body")).to_contain_text("页签乙")
        _run_step("01", "点击菜单「菜单甲」", step_01)

- 每步一个函数 → 失败信息由 `_run_step` 补上步骤号与原步骤文案；
- 单函数平铺 ≤30 行（`step_guard.audit` 会拦超限）；
- 断言来自 `assertion_map`（确定性）+ 无法转的留 `# TODO: 需人工补断言`，
  再由 web_agent 的 `expected_to_assertion` 补。
"""

from __future__ import annotations

import re

from core.ui import assertion_map as _am
from core.ui import assertion_types as _at
from core.ui import canvas_guard as _canvas
from core.ui import nav_steps as _nav
from core.ui import selectors as _sel
from core.ui.automatable import split_steps as _split_steps
from core.ui import step_ctx as _ctx
from core.ui import step_targets as _tg
from core.ui.step_clauses import split as _split_clauses
from core.ui.step_patterns import _translate_single
from core.ui.syntax_guard import one_line

_QUOTE_SAFE = str.maketrans({"\\": "／", '"': "'", "\n": " "})


def _safe(text, limit: int = 60) -> str:
    """步骤文案进 Python 字符串/注释前净化：去换行、转义双引号与反斜杠。"""
    return one_line(str(text or ""))[:limit].translate(_QUOTE_SAFE)


def translate_units(steps: list, module: str = "") -> list[dict]:
    """逐步骤翻译 → [{no:'01', text:原步骤, lines:[语句]}]。

    每条用例从默认上下文开始翻（上一条切到页签甲不代表这条也在里面）。
    """
    units: list[dict] = []
    _sel.reset_context()
    for step_no, raw in enumerate(_split_steps(steps), 1):
        # 序号必须剥掉：「4、点击【上传模板】」带序号时，上传分支的「动词是不是
        # 点击」判断会失配（re.match("点击") 匹配不到「4、点击」），于是把
        # 「点击【上传模板】」当成上传动作，按钮根本没被点（2026-10-27 实测）。
        s = re.sub(r"^\s*\d+\s*[.、．)）]\s*", "", one_line(str(raw)).strip()).strip()
        s = s.rstrip("；;,，")          # 尾部分隔符不参与动作识别
        if not s:
            continue
        out: list[str] = []
        # 「已点过的导航目标」按步重置：同句重复只点一次，跨步的两次切换都要点。
        _nav.begin_step()
        _sel.begin_step(step_no, s)
        # 一步里并写两个动作（「点击菜单A，点击B」「输入X后点击🔍」）→ 按子句顺序逐段
        # 翻译：切页签/填充先落地，后面的点击才发得出去（2026-10-29：合并句只译出后半）。
        for clause in _split_clauses(s):
            _translate_single(clause, out, allow_bare_input=not units, module=module)
        # 有的分支（下载）产出的是一条含内嵌换行的语句：这里一律展开成物理行，
        # 否则 step 函数整体右移缩进时内层不会跟着移 → `with` 语句当场语法错误。
        lines = [ln for stmt in out for ln in str(stmt).splitlines()]
        units.append({"no": "%02d" % (len(units) + 1),
                      "text": s, "raw": s, "lines": lines, "step_no": step_no})
    return units


def with_scenario_block(body: str, asserts: list[str]) -> str:
    """把 parametrize 的场景断言插到【开始校验】步骤之后（真值现场那一屏）。

    「模板上传数据超 100 条…」「未通过 N 条」只在「数据校验」弹窗里出现，弹窗在
    【开始查询】之后关闭——整块挂在用例末尾时弹窗早关了，overflow 参数必假失败
    （2026-10-29 真机 run 125351：页面上只剩查询条件表单）。
    用例没有校验步骤（不落该弹窗）→ 退回末尾，保持旧行为。
    """
    block = "\n".join(asserts)
    lines = body.splitlines()
    for i, ln in enumerate(lines):
        if ln.strip().startswith("_run_step(") and "开始校验" in ln:
            return "\n".join(lines[:i + 1] + block.splitlines() + lines[i + 1:])
    return body + "\n" + block


def attach_asserts(units: list[dict], expected, module: str = "",
                   remark: str = "") -> dict:
    """把预期条目挂到步骤上：返回统计 {assert_total/ok/todo/llm/det}。

    - 条数与步数一致 → 第 i 条预期挂第 i 步（用例模板的硬约定）；
    - 不一致 → 全部挂到最后一步，并注明「未按序号对应」，不硬凑。
    module 传给 `assertion_map`：LLM 断言缓存按模块记录来源，便于按页排查。
    remark 是用例备注列：里面记着「预期第N句待产品确认」，透传给 `per_step`
    做**句级**判死（以前标记在正文里，一句未定就连带整条）。

    对齐的「步数」必须按**用例原文的步骤条数**算，不能按子句拆分后的条数：
    「输入X后点击🔍」会被拆成 2 个执行单元，4 步用例于是变成 5 个单元，
    `per_step` 判成「条数不一致」→ 4 条预期全挂到最后一步，前 3 步一条断言都没有，
    最后一步却断着第 1 步的文案（2026-10-29 真机 test_81：4 个方向值全断「正北」）。
    """
    raw_texts, seen = [], set()
    for u in units:
        no = u.get("step_no")
        if no in seen:
            continue
        seen.add(no)
        raw_texts.append(u.get("raw") or u.get("text") or "")
    rows = _am.per_step(raw_texts, expected, module=module, remark=remark)
    if not units:
        return _am.summary(rows)
    by_no = {u["step_no"]: u for u in units}
    last = units[-1]
    seen_canvas = False
    for row in rows:
        target = by_no.get(row["step_no"], last) if row["step_no"] else last
        # 呈现层预期（名词在画布/自定义控件内、快照查无）：DOM 文本断言必然落空
        # （2026-11-01 全量 4 条同源失败）。改成结构断言：容器确实渲染出来了，
        # 语义真值人工比对截图。同一用例多句只断一次（重复断同一容器无增量）。
        cwhy = _canvas.expect_reason(row.get("exp") or "")
        if cwhy:
            if seen_canvas:
                row.update(kind="todo", note=cwhy,
                           code="pass  # 同上：呈现层容器已断渲染（%s）" % cwhy)
            else:
                seen_canvas = True
                row.update(kind="canvas", code="_expect_visual_rendered(page)",
                           note=cwhy)
            target.setdefault("asserts", []).append(row)
            continue
        # 断言不能挂在「没有页面动作」的步骤上：数据准备类步骤（「在模板中填写10行…」）
        # 只产出注释，把「共10行数据」断在这里等于还没上传就断言，必假失败
        # （2026-10-28 真机 test_15 实测）。顺延到后面第一个有动作的步骤。
        if not _tg.has_action(target):
            target = _tg.next_action_unit(units, target) or last
        # 「字段默认为空」不能挂在「给同一字段赋值」的步骤上：执行完它必然有值，
        # 断言 100% 失败（2026-10-28 真机 test_04：选完蓝色才断「默认为空」）。
        m = re.search(r'_expect_value\(page, "([^"]+)", ""\)', str(row.get("code")))
        if m and _tg.assigns_field(target, m.group(1)):
            prev = _tg.prev_action_unit(units, target, m.group(1))
            if prev is not None:
                target = prev
            else:
                row.update(code=('# TODO: 需人工补断言（「%s」默认为空，但本步已赋值）'
                                 % m.group(1)), kind="todo",
                           note="空值断言与赋值步骤冲突")
        # 上游「构造状态」的步骤没实现（等待会话过期等）→ 状态类断言无法判定，直接降级
        # TODO；不再走弱断言改写（那会把跳转断言改成「字段非空」蒙混）。
        if not _blocked_by_dead_setup(units, target, row):
            _tg.weak_from_action(target, row)
        # 装配后处理（对确定性/缓存/LLM 回填一视同仁）：异步动作后的断言放宽等待；
        # 文档措辞命中项目字段别名表的，改断「任一页面叫法可见」。见 step_targets。
        _tg.post_process(units, target, row)
        # 仍待人工的预期，再过一遍断言类型体系（assertion_types）：能映射成语义
        # 类型（visible_text/table_row_count/form_error…）就转成对应断言，
        # 产物里标注类型；仍转不出才留 TODO。
        if row.get("kind") == "todo":
            alt = _at.convert(row.get("exp") or "")
            if alt:
                row.update(code=alt["code"], kind="typed",
                           note="断言类型=%s%s"
                                % (alt["type"],
                                   ("；" + alt["note"]) if alt.get("note") else ""))
        target.setdefault("asserts", []).append(row)
        if not row["step_no"]:
            target["asserts"][-1]["unaligned"] = True
    # 统计放在「弱断言改写」之后：否则 kind 已变成 weak 的条目仍被算进 todo。
    return _am.summary(rows)


def _has_action(unit: dict) -> bool:
    """这一步有没有真正的页面动作（注释/空行不算）。"""
    return _tg.has_action(unit)


# 「构造/等待某个状态」类步骤：翻译不出来时（只剩 pass），后续状态断言没有依据。
_SETUP_RE = re.compile(
    r"等待|等[^，。；]{0,10}(?:后|再)|模拟|构造|伪造"
    r"|使[^，。；]{0,8}(?:过期|失效|超时|断开|锁定)")
# 状态类断言：URL 跳转 / 元素消失 / 计数归零 —— 都依赖前一步真的改变了状态。
_STATE_ASSERT_RE = re.compile(r"to_have_url|not_to_contain_text|to_have_count\(0")


def _blocked_by_dead_setup(units: list[dict], target: dict, row: dict) -> bool:
    """上游存在「没实现的状态构造步骤」时，状态类断言降级 TODO（返回 True）。

    为什么必须降级：这类断言的真值来自「状态确实变了」，而改变状态那一步没被
    翻译出来（只剩 `pass`），断言照跑就是 100% 假失败——真机上「等待会话过期」
    是空步，下一步却断 URL 跳登录页，永远不可能通过。
    只在**三个条件同时满足**时动手，避免大面积误降（98 条里有 37 条含空步，
    一刀切跳过会把通过率砍半）：① 目标步之前有空步；② 空步是等待/模拟/构造类
    （普通漏翻的点击不算）；③ 断言本身是状态类。
    """
    if row.get("kind") == "todo":
        return False
    if not _STATE_ASSERT_RE.search(str(row.get("code") or "")):
        return False
    for u in units:
        if u is target:
            break
        if not _has_action(u) and _SETUP_RE.search(str(u.get("text") or "")):
            row.update(code='# TODO: 上游步骤「%s」无可执行语句，本断言不可判定'
                            % _safe(u.get("text"), 30),
                       kind="todo", note="依赖未实现的状态构造步骤")
            return True
    return False



def body_from_units(units: list[dict], fname: str = "", project: str = "",
                    module: str = "") -> tuple[list[str], list[str]]:
    """拼成 (模块级 step 函数定义列表, 测试函数体内的调用行)。

    step 函数放**模块级**而不是嵌套在测试函数里：单条用例动辄 8-10 步，嵌套写法
    会让测试函数本身就有几十行（`step_guard.audit` 的 ≤30 行规则量的是这个）。
    提到模块级后，测试函数只剩「goto + 逐步调用」，每步自己的语句也很短。
    """
    if not units:
        return [], ["    pass  # TODO: 无可用步骤，请人工补充"]
    stem = re.sub(r"[^0-9A-Za-z_]|^test_?", "", str(fname or "")).strip("_")[:16]
    stem = stem or "c"          # 标题全中文时只剩序号（test_04_… → 04）
    table: dict = {}
    try:
        from core.ui import selector_map as _sm
        table = _sm.load_page(project, module) if project else {}
    except Exception:                      # noqa: BLE001  没有映射表就是空表
        table = {}
    defs: list[str] = []
    calls: list[str] = []
    clicked: set[str] = set()          # 本用例已点过的页签（跨步骤累计）
    for u in units:
        no = u["no"]
        fn = "_step_%s_%s" % (stem, no)
        inner = list(u.get("lines") or [])
        # 刷新/重进会把页签打回默认：此前的点击记录当场失效。不重置的话，
        # 「先切页签甲 → 刷新 → 断页签甲里的控件可见」会认为已经切过而不补切，
        # 实测就是真机某条用例（断的是隐藏面板里的控件，报不可见）。
        if _ctx.is_reload(u.get("text"), inner):
            clicked.clear()
        for ln in inner:
            _m = re.search(r'_click_named\(page, "([^"]+)"', ln)
            if _m:
                clicked.add(_m.group(1))
        rows = u.get("asserts") or []
        if rows:
            if any(r.get("unaligned") for r in rows):
                inner.append("    # 以下断言按预期条目统一校验（步数与预期条数不一致，未按序号对应）")
            for r in rows:
                inner.append("    # 预期: %s" % _safe(r["exp"], 80))
                if r.get("kind") == "llm":
                    inner.append("    # llm回填: %s" % _safe(r.get("note") or "", 60))
                elif r.get("kind") == "typed":
                    inner.append("    # 断言类型: %s" % _safe(r.get("note") or "", 70))
                # 一条预期可能转出多行断言（LLM 回填偶尔给 2 行）：必须逐行加缩进，
                # 否则第二行从行首裸写 → IndentationError（与下载分支同款坑）。
                for ln in str(r["code"]).splitlines():
                    _tab = _ctx.tab_for_line(ln, r, table)
                    if _tab and _tab not in clicked:
                        inner.append('    _click_named(page, "%s")' % _tab)
                        inner.append("    page.wait_for_timeout(800)"
                                     "  # 等该页签条件区渲染")
                        clicked.add(_tab)
                    inner.append("    " + ln)
        if not [ln for ln in inner if ln.strip() and not ln.strip().startswith("#")]:
            inner.append("    pass  # 本步无可执行语句（见上方 TODO）")
        defs.append('def %s(page: Page):\n    """步骤 %s：%s"""\n%s\n'
                    % (fn, no, _safe(u["text"], 40), "\n".join(inner)))
        calls.append('    _run_step("%s", "%s", %s, page)' % (no, _safe(u["text"], 40), fn))
    return defs, calls


def has_real_assert(units: list[dict]) -> bool:
    """该用例是否已经有「可判定断言」（不是 TODO 注释）。"""
    for u in units:
        for r in u.get("asserts") or []:
            if r["kind"] != "todo":
                return True
    return False


def canvas_only_reason(units: list[dict], records: list[dict]) -> str:
    """纯呈现层用例（除容器渲染外没有一条 DOM 断言）→ 未实现理由，否则空串。

    容器断言只证明「渲染出来了」，不证明用例要验的交互（真机 180102：动作全落
    TODO 时它照样绿）；有 DOM 断言的混血用例照常执行。
    """
    kinds = {r["kind"] for u in units for r in (u.get("asserts") or [])}
    if kinds - {"todo", "canvas"}:
        return ""
    if "canvas" not in kinds and not any(
            r.get("handling") == "canvas" for r in (records or [])):
        return ""
    return "呈现层（canvas）：除容器渲染外无 DOM 可用断言，需人工比对截图证据后再补"
