"""按「当前生成单元」给出这一单元相关页面的实测证据（字段规格 + 该页文案）。

为什么按单元而不是全项目：原来提示词里只有一段 520 字符的全局文案摘要，
模型写具体功能时手里没有该页的字段清单，只能从需求推断——于是把「异常-1」
「测试菜单C」这类造出来的测试数据当成查询字段（2026-11-16 实测 29 条）。
证据库里其实有该页的字段、必填、占位符规格和提示语原文，只是没按单元取。

口径：
- 只按「正文里出现了哪些已侦察页面的名字」来选页，不认业务词，换项目不用改；
- 一个单元最多 3 页、整段不超过 `budget` 字符，超了先砍页再砍字段；
- 取不到（没侦察过这个项目/页面没被点开过）就返回空串，一个字不加。
"""

from __future__ import annotations

import re

# 单段证据的字符预算：足够放两页表单字段，又不至于挤掉规则本身的注意力。
BUDGET = 1600

# 探针把分页控件也当字段采了（`20条/页`、`页`），这类名字对写用例没用。
_NOISE = re.compile(r"^(?:\d+\s*条/页|页|上一页|下一页)$")

_MAX_PAGES = 3


def pages_for(project: str, text: str, limit: int = _MAX_PAGES) -> list[str]:
    """正文里点名过的已侦察页面，按页名长度从长到短（长名更具体，优先）。"""
    body = str(text or "")
    if not body:
        return []
    try:
        from core.generator import page_fields as _pf
        rows = _pf._page_rows(project)
    except Exception:                          # noqa: BLE001  侦察坏了不挡生成
        return []
    hits: list[tuple[int, str]] = []
    for row in rows:
        names = [row.get("page") or ""] + list(row.get("names") or [])
        score = max((len(str(n)) for n in names
                     if len(str(n)) >= 3 and str(n) in body), default=0)
        if score:
            hits.append((score, str(row["page"])))
    hits.sort(reverse=True)
    return [p for _, p in hits[:limit]]


def _fields_text(project: str, page: str) -> str:
    from core.generator import page_fields as _pf
    out = _pf.summary(project, page)
    if not out.get("ok"):
        return ""
    keep: list[str] = []
    for line in str(out.get("text") or "").splitlines():
        name = line.split("|")[0].strip()
        if _NOISE.match(name):
            continue
        keep.append(line)
    return "\n".join(keep)


def block(project: str, text: str, budget: int = BUDGET) -> str:
    """按单元正文取证据；没命中返回空串（调用方拼接即可，无需判断）。"""
    proj = str(project or "").strip()
    pages = pages_for(proj, text) if proj else []
    if not pages:
        return ""
    used: list[str] = []
    for page in pages:
        body = _fields_text(proj, page)
        if not body:
            continue
        if used and sum(len(u) for u in used) + len(body) > budget:
            break
        used.append(f"【{page}】\n{body}")
    if not used:
        return ""
    return ("\n\n## 本单元页面实测证据（探针在真机上采到的字段与控件类型）\n"
            + "\n".join(used)
            + "\n本单元的查询条件、表单字段名与必填/长度规格**照上面写**；"
            "上面没有的字段按需求原文写，需求也没写才标【待确认】。")


def demo() -> None:                            # 自检：无项目名不炸、没数据返回空串
    assert block("", "任意正文") == ""
    assert block("__不存在的项目__", "任意正文") == ""
    assert pages_for("__不存在的项目__", "任意正文") == []
    print("unit_evidence ok")


if __name__ == "__main__":
    demo()
