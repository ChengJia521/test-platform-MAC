"""回归：预期里含 ASCII 双引号时，断言代码不能被截断成非法 Python。

2026-11-17 冷链真机前生成 449 条脚本，4 条用例整批炸掉：
`to_contain_text(""（根部门名）"下已存在…")` → `ast.parse` 报
`invalid character '（' (U+FF08)`。根因是文案整句裸插进双引号字面量。
"""
import ast

from core.ui import assertion_map


def _parse_ok(code: str) -> bool:
    try:
        ast.parse("def _t(page):\n" + "\n".join("    " + ln for ln in code.splitlines()) + "\n")
        return True
    except SyntaxError:
        return False


CASES = [
    # 提示 + 否定尾（assertion_rules._PROMPT_THEN_NEG 分支）
    ("页面提示「\"（根部门名）\"下已存在同名部门\"测试社会主体A改\"，请修改社会主体名称」，"
     "列表不新增该主体", "社会主体管理"),
    # 状态文案分支（assertion_rules._STATUS_RE 分支）
    ("弹出二次确认框，文案为「确认删除规则\"UI自动化分级规则A\"吗？」", "规则管理-装卸频次分级规则"),
    ("弹出二次确认框，文案为「确认删除规则\"UI自动化追踪规则002\"吗？」", "规则管理-车辆追踪查询控制"),
]


def test_quote_in_expected_generates_legal_code():
    for exp, module in CASES:
        code, kind, note = assertion_map.one(exp, module=module)
        assert kind != "todo" or "TODO" in code, (exp, kind, note)
        assert _parse_ok(code), f"{exp} → {code}"
        assert '"（根部门名）"' not in code, code
