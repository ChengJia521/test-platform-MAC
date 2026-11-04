"""映射表匹配：给候选条目打分，按动作类型与上下文挑出最像的一条。

从 `selectors` 拆出来（那个文件已经顶破 300 行上限）。这里只有纯函数：给一张表
和一个名字，回答「最像的是哪一条」「这个名字在别的上下文里有没有」。不碰
contextvar、不记账——会话状态在 `selectors`，账本在 `selector_tracker`。
"""

from __future__ import annotations

import re

from core.ui.selector_map import base_key, entries_of

# 点得动的角色（_click_named 也按这个顺序兜底）与填得进的角色（_field 用）。
CLICK_ROLES = ("button", "menuitem", "link", "tab", "option", "checkbox",
               "radio", "switch")
FIELD_ROLES = ("textbox", "searchbox", "combobox", "spinbutton",
               # uView/element 的自定义下拉容器：可点的是 div，内层 input 藏着。
               "select-container")
# 触发式采集给弹层记的 context 后缀（如「某某面板」）：字段匹配不因它受限。
PANEL_SUFFIX = "面板"

# 全角 → 半角：用例写「字段名（必填）」，页面 label 是「字段名(必填)」，不统一就
# 永远对不上（2026-10-27 实测，这是那批用例最后一个未命中项）。
_FW = str.maketrans("（）［］｛｝　", "()[]{} ")


def _norm(text) -> str:
    """比对用归一化：去空白、引号类装饰，全角括号统一成半角。"""
    s = str(text or "").translate(_FW)
    return re.sub(r"[「」『』【】\[\]'\"“”‘’\s]", "", s).strip()


def _ctx_of(entry: dict) -> str:
    return _norm((entry or {}).get("context"))


def _kind_bonus(entry: dict, kind: str) -> int:
    """动作类型与元素角色不匹配要压分：点按钮不该命中输入框。

    压到 -80 是为了让「键完全一致」也落到阈值（40）以下：宁可判未命中、
    退回旧逻辑，也不要让「点击【提交】」拿着 textbox 的 role 去点一个输入框。
    """
    role = str(entry.get("role") or "")
    if kind == "click":
        return 8 if role in CLICK_ROLES else (-80 if role else 0)
    if kind == "field":
        if role in FIELD_ROLES or entry.get("placeholder") or entry.get("id"):
            return 8 if role in FIELD_ROLES else 0
        return -80 if role else 0
    return 0


def _ctx_bonus(entry: dict, context: str | None) -> int:
    """当前上下文完全一致的条目排在前面：两个页签都有同一个字段时别抢错。"""
    ctx = _ctx_of(entry)
    if not ctx or not context:
        return 0
    return 60 if ctx == _norm(context) else -5


def _ctx_ok(entry: dict, context: str | None, kind: str) -> bool:
    """字段动作只认「当前上下文」或「默认上下文（无 context）」的条目。

    点击不设限：页签/菜单自身记的 context 是**父容器**（页签那条记的是页面名），
    限制住就永远点不到它，反而卡死切换。

    弹层上下文（「某某面板」）也不设限：面板里的控件主页面看不到，步骤写
    「上传模板」时当前 context 还是某个页签，限制住就永远未命中。同名冲突时
    靠 _ctx_bonus 让主页面/匹配上下文的条目胜出。
    """
    if kind != "field":
        return True
    ctx = _ctx_of(entry)
    if not ctx or ctx.endswith(PANEL_SUFFIX):
        return True
    return bool(context) and ctx == _norm(context)


def score(entry: dict, key: str, name: str, kind: str = "any",
          context: str | None = None) -> int:
    """候选打分：键完全一致最高，其次 label/placeholder，最后按包含关系。

    手工条目（manual=true）额外加一大截：人已经核对过真实 role，哪怕动作类型
    与 role 看着不搭，也以手工为准（生成时「优先读手工条目」）。
    """
    key_n, name_n = _norm(base_key(key)), _norm(name)
    if not name_n:
        return 0
    base = 0
    if key_n == name_n:
        base = 100
    elif _norm(entry.get("label")) == name_n:
        base = 80
    elif _norm(entry.get("placeholder")) == name_n:
        base = 70
    elif name_n in key_n or key_n in name_n:
        base = 50 - min(20, abs(len(name_n) - len(key_n)))
    elif name_n in _norm(entry.get("name")):
        base = 40
    if not base:
        return 0
    bonus = 120 if entry.get("manual") else 0
    return base + bonus + _kind_bonus(entry, kind) + _ctx_bonus(entry, context)


def lookup(table: dict, name: str, kind: str = "any",
           context: str | None = None) -> tuple[str, dict] | None:
    """在条目表里找最匹配的一条，返回 (命中的键, 条目)；分数太低算没命中。"""
    if not table or not str(name or "").strip():
        return None
    best = None
    for key, entry in entries_of(table).items():
        if not _ctx_ok(entry, context, kind):
            continue
        s = score(entry, key, name, kind, context)
        if s > 0 and (best is None or s > best[0]):
            best = (s, key, entry)
    if best is None or best[0] < 40:      # 40 = 只有「name 包含」才算数
        return None
    return best[1], best[2]


def other_contexts(table: dict, name: str, kind: str = "field") -> dict:
    """这个动作在**别的上下文**里有没有条目 → {上下文: 条目}。

    用来把「生成层的导航缺陷」直接说出来：字段查不到不是因为页面没有，
    而是因为步骤少了一句「切换到那个页签」。
    """
    out: dict[str, dict] = {}
    for key, entry in entries_of(table or {}).items():
        ctx = _ctx_of(entry)
        if not ctx or ctx in out:
            continue
        if lookup({key: entry}, name, kind, ctx) is not None:
            out[ctx] = entry
    return out
