"""web_agent 的两个「语义补缺」工具：页面侦察、预期转断言。

为什么单独一个文件：tools.py 已 300 行（单文件 ≤300 行约定），而这两个工具
是**确定性翻译器覆盖不了**的部分——LLM 只补这两类语义缺，不碰主路径：
- `scan_page_for_selectors`：新页面没有映射表时，先侦察一次建表，生成器复用；
- `expected_to_assertion`：预期结果的写法确定性规则转不出断言时，用 LLM 转
  `expect(...)`，并**回填到脚本对应 step 函数末尾**（只补断言，不改动作）。

红线：
- 侦察失败/页面打不开只返回 ok=False（旧行为不受影响，生成照常）；
- LLM 产出的断言必须过 `_validate`：只允许 expect(...)/assert 语句、
  不许 import/eval/exec/系统调用、必须 ast.parse 通过；
- 回填只追加到指定 step 函数末尾，改前留 .bak，改后 ast.parse。
"""

from __future__ import annotations

import ast
import json
import os
import re
import time

from langchain_core.tools import tool

from core.agents.web_agent import spec

_PENDING_ASSERTS: dict = {}   # 本轮 LLM 生成的断言：{step_fn: code}
_BAD_WORDS = ("import ", "eval(", "exec(", "subprocess", "os.system", "__import__",
              "open(", "socket", "request", "evaluate(", "inner_text", "text_content")


def generated() -> dict:
    """给 graph.py 的 snapshot 用：本轮 LLM 补过哪些断言。"""
    return dict(_PENDING_ASSERTS)


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _script_path(script: str = "") -> str:
    from core.agents.web_agent import tools as _tools
    return script or str(_tools._PENDING.get("script") or "")


# ------------------------------------------------------------------ 工具 7
@tool
def scan_page_for_selectors(base_url: str, project: str = "", force: bool = False,
                            user: str = "", password: str = "") -> str:
    """对新页面做一次环境侦察：goto → 等 networkidle → 整页截图 + page.content()
    → 提取 role/label/text 候选 → 写映射表 data/kb/selectors/<项目>/，供生成器复用。

    什么时候用：用例指向的页面还没有映射表（列表里没有该项目的 __meta），或者
    页面改版后定位大面积失效。**已经有有效映射表时不要调**（force=False 会直接复用，
    不重复登录）。返回 {ok, project, pages:[{page,count,contexts,snapshot}], elapsed}。
    """
    try:
        from core.ui import recon as _recon
        from core.ui import selectors as _selmap
        proj = str(project or "").strip() or "未命名项目"
        res = _recon.recon(proj, base_url, user=user, pwd=password, force=force)
        if not res.get("ok"):
            return _dump({"ok": False, "project": proj,
                          "error": res.get("error") or "侦察失败（原因未知）",
                          "next": "确认地址可访问后重试；也可以跳过侦察直接生成（旧行为不报错）"})
        pages = []
        for pg in (res.get("pages") or []):
            table = pg.get("table") or {}
            ctxs: dict = {}
            for _key, ent in table.items():
                if isinstance(ent, dict):
                    ctx = str(ent.get("context") or "默认")
                    ctxs[ctx] = ctxs.get(ctx, 0) + 1
            pages.append({"page": pg.get("page") or pg.get("url") or "",
                          "count": len(table),
                          "contexts": ctxs,
                          "snapshot": {"png": pg.get("shot") or "", "html": pg.get("html") or ""},
                          "map_file": pg.get("file") or ""})
        state = _selmap.summary(proj)
        return _dump({"ok": True, "project": proj, "pages": pages,
                      "map_ready": bool(state.get("ready")),
                      "elapsed": res.get("elapsed"),
                      "next": "映射表已就绪：再调用 gen_ui_script 重新生成，"
                              "字段/按钮会自动走真实 role，无需人工补定位器"})
    except Exception as e:  # noqa: BLE001
        return _dump({"ok": False, "error": f"{type(e).__name__}: {e}"})


# ------------------------------------------------------------------ 工具 8
_ASSERT_PROMPT = """你是 Playwright 断言助手。把下面这条「预期结果」改写成 1 条 Python 断言。

硬约束：
1. 必须用 `expect(...)` 形式（Playwright 自动等待），只能引用 page、re；
   禁止 evaluate/evaluate_all/inner_text/text_content 这类取值链，禁止 assert 语句；
2. 断言必须可观测（页面文本 / URL / 元素可见性 / 元素 value），真值取自预期原文，
   不许自己编造数值或文案；
3. 一条断言只判一个逻辑；能用 to_contain_text / to_have_value / to_have_url /
   to_be_visible / to_have_attribute 表达就不要绕；
4. 如果这条预期确实无法用 expect 表达（比如「只发起 1 次请求」需要监听网络），
   只输出一行：`# TODO: 需人工补断言（原因）`；
5. 只输出代码，不要解释、不要 markdown 代码块。

页面提示：{hint}
预期结果原文：{expected}
"""


def _validate(code: str) -> tuple[str, str]:
    """LLM 产出校验：返回 (可用代码, 错误说明)。不安全/不可编译一律拒。"""
    text = str(code or "").strip()
    text = re.sub(r"^```[a-zA-Z]*\n?|```$", "", text).strip()
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return "", "LLM 没有返回断言代码"
    low = text.lower()
    for bad in _BAD_WORDS:
        if bad in low:
            return "", f"断言里出现禁止内容：{bad}"
    if low.startswith("# todo"):
        return "", "模型认为这条预期无法用 expect 表达，需人工补断言"
    if not all(ln.strip().startswith("expect(") for ln in lines):
        return "", "不是 expect(...) 形式的断言"
    if len(lines) > 3:
        return "", "断言超过 3 行（应为一逻辑一条）"
    try:
        ast.parse("\n".join(ln.strip() for ln in lines))
    except SyntaxError as e:
        return "", f"断言语法错误：{e.msg}"
    return "\n".join(ln.strip() for ln in lines), ""


def _truth_gate(code: str, project: str, rag_text: str = "") -> str:
    """文案断言真值门：to_contain_text/get_by_text 的字面量必须有证据，否则拒绝。

    证据两个来源：页面快照（page_evidence.has）+ RAG 检索（只认快照/golden，
    不认用例原文——预期原文可以是文档话术，不构成页面证据）。
    结构断言（可见/value/URL）不在此门管辖：页面快照天然查不到输入值与 URL 规则。
    """
    from core.ui import page_evidence as _ev
    from core.ui.assertion_map import _TEXT_LIT_RE

    for lit in _TEXT_LIT_RE.findall(str(code or "")):
        if _ev.has(lit, project) or lit in rag_text:
            continue
        return ("RAG: 无命中——「%s」既不在页面快照也不在知识检索命中里，"
                "禁止凭空断言页面文案" % lit)
    return ""


@tool
def expected_to_assertion(expected: str, step_no: str = "", hint: str = "",
                          script: str = "") -> str:
    """把「预期结果」自然语言转成 expect(...) 断言；给了 step_no 就回填进脚本对应步骤。

    什么时候用：生成脚本里出现 `# TODO: 需人工补断言` 时。转换遵守三判据
    （可观测结果 / 独立真值源 / 一逻辑一断言），只补断言不改动作。
    提示词会先注入 RAG 检索（data/kb 选择器快照/历史断言）上下文；无命中显式
    标注「RAG: 无命中」——此时禁止编造页面文案，只能给结构断言或下架为待确认。
    返回 {ok, code, backfilled, file, error, rag, weak}。
    """
    try:
        from core import rag
        from core.agents.web_agent.llm import get_llm
        from core.agents.web_agent.spec import script_project
        from core.ui.assertion_map import _TEXT_LIT_RE

        path = _script_path(script)
        proj = script_project(path)
        proj = "" if proj == "未命名项目" else proj
        rag_lines = rag.context(proj, expected)
        rag_evidence = "\n".join(
            d["text"] for d in rag.search(proj, expected, kinds=("snapshot", "golden")))
        hint_full = (hint or "（无）").replace("{", "（").replace("}", "）")
        hint_full += "\n" + "\n".join(rag_lines)
        llm = get_llm()
        msg = llm.invoke(_ASSERT_PROMPT.format(expected=expected, hint=hint_full))
        code, err = _validate(str(getattr(msg, "content", msg)))
        if err:
            return _dump({"ok": False, "error": err,
                          "next": "换个说法再调一次，或人工补断言"})
        # 真值门（阶段2）：文案断言的字面量必须有页面快照/RAG 证据，否则拒绝。
        err = _truth_gate(code, proj, rag_evidence)
        if err:
            return _dump({"ok": False, "error": err, "rag": rag_lines,
                          "next": "改给结构断言（可见/URL/value），或确认页面文案后重试"})
        out = {"ok": True, "code": code, "expected": expected[:120],
               "rag": rag_lines, "weak": not _TEXT_LIT_RE.findall(code)}
        step = str(step_no or "").strip()
        if step and path:
            out.update(_backfill(path, step, code))
        elif step:
            out["backfilled"] = False
            out["note"] = "本次会话没有脚本（先调 gen_ui_script）"
        _PENDING_ASSERTS[step or "case"] = code
        return _dump(out)
    except Exception as e:  # noqa: BLE001
        return _dump({"ok": False, "error": f"{type(e).__name__}: {e}"})


def _backfill(path: str, step_no: str, code: str) -> dict:
    """把断言追加到 `def _step_*_<no>(page: Page):` 函数体末尾。"""
    try:
        text = open(path, encoding="utf-8").read()
    except Exception as e:  # noqa: BLE001
        return {"backfilled": False, "error": f"读脚本失败：{e}"}
    pat = re.compile(r"^def (_step_[0-9A-Za-z_]*_%s)\(page: Page\):\n((?:    .*\n|\n)*)"
                     % re.escape(step_no), re.M)
    m = pat.search(text)
    if not m:
        return {"backfilled": False,
                "error": f"脚本里没有步骤 {step_no} 的函数（先让它生成 step_{step_no}）"}
    fn, body = m.group(1), m.group(2)
    # 已有真断言就别重复补（同一处最多补一次）
    if "expect(" in body and "TODO: 需人工补断言" not in body:
        return {"backfilled": False, "note": f"{fn} 已有断言，未覆盖"}
    new_body = body
    if not new_body.strip():
        new_body = "    pass\n"
    new_body += "    # llm-assert: 由 expected_to_assertion 按预期原文生成\n"
    new_body += "".join("    " + ln + "\n" for ln in code.splitlines())
    updated = text[:m.start(2)] + new_body + text[m.end(2):]
    try:
        ast.parse(updated)
    except SyntaxError as e:
        return {"backfilled": False, "error": f"回填后语法错误（第 {e.lineno} 行）：{e.msg}"}
    bak = f"{path}.bak-{time.strftime('%Y%m%d%H%M%S')}"
    try:
        open(bak, "w", encoding="utf-8").write(text)
        open(path, "w", encoding="utf-8").write(updated)
    except Exception as e:  # noqa: BLE001
        return {"backfilled": False, "error": f"写脚本失败：{e}"}
    return {"backfilled": True, "file": path, "backup": os.path.basename(bak),
            "step_fn": fn, "line": text[:m.start(2)].count("\n") + 1}


__all__ = ["scan_page_for_selectors", "expected_to_assertion", "generated",
           "spec"]
