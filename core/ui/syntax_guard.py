"""生成脚本的语法护栏：多行文本 → 注释块、函数体自愈、整脚本 ast 校验。

2026-10-26 修：用例的「测试步骤/预期结果」是多行文本（"1、…\\n2、…"），
拼进函数体时只有第一行带 `#`，第二行起裸写 → `SyntaxError: invalid
character '、'`，pytest collected 0 items，一条都跑不起来。这里给三件东西：

1. `cmt(text)`：多行文本**逐行**加 `# ` 前缀，绝不产生裸文本行；
   `one_line(text)`：压成一行，用于 docstring / 行尾注释 / 字符串字面量；
2. `enforce_body(body)`：拿函数体单独编译，把编译不过的行就地注释掉再编，
   直到通过——兜底用，正常路径（都走 cmt）不会触发；
3. `validate_script(source)`：整脚本 `ast.parse`，失败抛
   `ScriptSyntaxError`（带行号 + 该行原文），坏脚本不许进 pytest。
"""

from __future__ import annotations

import ast
import re

# 换行全集：Excel 单元格除了 \n，还可能带 \r\n / \r / U+2028 / U+2029，
# 任何一个漏掉都会留下「半行」，所以统一用这一条正则切。
LINE_BREAK_RE = re.compile(r"\r\n|\r|\n|\u2028|\u2029")
_INDENT_RE = re.compile(r"^[ \t]*")

COMMENT_INDENT = "    "


class ScriptSyntaxError(ValueError):
    """生成的脚本解析失败：带行号、行内容与排查提示，可直接展示给人。"""

    def __init__(self, lineno: int, msg: str, line: str = "",
                 name: str = "script.py"):
        self.lineno, self.msg, self.line, self.name = lineno, msg, line, name
        detail = f"{name} 第 {lineno} 行语法错误：{msg}"
        if line.strip():
            detail += f"\n    该行内容：{line.strip()[:160]}"
        detail += ("\n    常见原因：用例「测试步骤/预期结果」是多行文本，"
                   "拼进函数体时没逐行加 # 注释。")
        super().__init__(detail)


def one_line(text) -> str:
    """压成一行：换行压空格、连续空格合并。用于 docstring、行尾注释、字面量。"""
    s = LINE_BREAK_RE.sub(" ", str(text or ""))
    return re.sub(r"[ \t]{2,}", " ", s).strip()


def cmt(text, indent: str = COMMENT_INDENT, prefix: str = "# ") -> str:
    """多行文本 → 逐行注释块（每行都带 #）；空文本返回 ""。"""
    parts = (one_line(x) for x in LINE_BREAK_RE.split(str(text or "")))
    lines = [p for p in parts if p]
    return "\n".join(f"{indent}{prefix}{p}" for p in lines)


# 包裹前缀必须和 FUNC 模板一致：真实函数体前面还有一行 _goto(page)。
# 少了它，「步骤全翻成注释」的用例会被误判成「函数没有语句块」，行号也跟着偏。
_WRAP = "def _generated_body(page):\n    _goto(page)\n"
_WRAP_LINES = 2


def _compiles(body: str) -> SyntaxError | None:
    """把函数体套进一个假函数单独编译，返回语法错误（没有则 None）。"""
    try:
        compile(_WRAP + (body or "    pass"), "<generated>", "exec")
    except SyntaxError as e:  # noqa: PERF203 - 逐行试错，异常即结果
        return e
    return None


def enforce_body(body: str) -> str:
    """兜底：把让函数体编译不过的行就地注释掉，直到能编译。

    正常路径用不到（所有文本都走 cmt/one_line）；留着是为了「宁可注释一行，
    也不产出 collected 0 items 的坏脚本」。注释不会引发语法错误，所以报错行
    本身是注释时，问题在上一行（如 `if` 少了缩进块），退回上一行处理。
    """
    lines = (body or "").splitlines() or ["    pass"]
    for _ in range(len(lines)):
        err = _compiles("\n".join(lines))
        if err is None:
            break
        idx = (err.lineno or 1) - 1 - _WRAP_LINES   # 去掉 def + goto 两行
        if not 0 <= idx < len(lines):
            idx = 0
        if idx and lines[idx].strip().startswith("#"):
            idx -= 1        # 注释不会引发语法错误 → 问题在上一行（如 if 缺缩进块）
        if lines[idx].startswith("# [已注释"):
            break           # 已经在同一行打过标记还不过：不是本行的问题，交给外层报错
        indent = _INDENT_RE.match(lines[idx]).group(0)
        text = lines[idx].strip().lstrip("#").strip()
        lines[idx] = f"{indent}# [已注释·非合法语句] {text}"
    return "\n".join(lines)


def validate_script(source: str, name: str = "script.py") -> str:
    """整脚本 ast 校验；失败抛 ScriptSyntaxError（带行号）。返回原串便于链式调用。"""
    try:
        ast.parse(source, filename=name)
    except SyntaxError as e:
        lines = source.splitlines()
        ln = e.lineno or 0
        raise ScriptSyntaxError(
            ln, e.msg or "语法错误",
            lines[ln - 1] if 0 < ln <= len(lines) else "", name) from e
    return source
