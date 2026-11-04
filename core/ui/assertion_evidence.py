"""断言「证据门」：缓存/覆盖行里的断言，到底有没有页面证据（从 assertion_map 拆出）。

为什么单独一层：这条判定被三处复用（普通缓存行、阶段6 的覆盖行、批量灌断言的
脚本），而且它的口径踩过两次坑，集中一处才不会各改各的。

判据（2026-10-29 定稿）：

1. 正则**单双引号都认**——LLM 产出的断言两种引号都用，只匹配双引号会让一半行
   绕过闸门（2026-10-27 真机：`to_contain_text('查询成功')` 就是这么漏过去的，
   直接造成 30+ 假失败）；
2. `suspicious` 命中就下架（状态话术 / 页面构件名 / 模块名）；
3. **动态计数文案**（N 条/辆/次、「条数为N」）必须能在页面快照里命中，否则下架
   ——数字随数据变，静态快照更不可能有，断死必假失败（2026-10-28 真机：正向模板
   8 行、用例写 10 行）；
4. 其余字面量**不强求快照命中**：快照只覆盖约 1/3，硬卡会一次性误下架 57/72 行
   已定稿断言（列头/结果页文案等真机验证过的）。
"""

from __future__ import annotations

import re

# 动态计数文案：「已勾选5辆」「通过2条」「未通过条数为1」……
COUNT_LIT_RE = re.compile(r"\d+\s*(?:条|辆|次)|(?:条数\s*为?\s*\d)")

# to_contain_text / get_by_text 里的文案（单双引号都认）
TEXT_LIT_RE = re.compile(r"(?:to_contain_text|get_by_text)\(\s*['\"]([^'\"]+)['\"]")


def cache_evidence(text: str, code: str, module: str = "") -> str:
    """这条断言是否有页面证据：有证据返回空串，无证据返回原因（用于下架/留 TODO）。"""
    from core.ui import page_evidence as _ev

    for lit in TEXT_LIT_RE.findall(str(code or "")):
        why = _ev.suspicious(lit, module)
        if why:
            return why
        if COUNT_LIT_RE.search(lit) and not _ev.has(lit):
            return f"RAG: 无命中（「{lit}」是动态计数文案，页面快照未见，不可断死）"
    return ""
