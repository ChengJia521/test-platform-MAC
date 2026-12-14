# -*- coding: utf-8 -*-
"""预期占位的句法判据：占位删掉后这句还说不说得出来（从 expect_clean 拆出）。

两套口径共用同一套词表：
- 老口径（`common=True`，交付前 `expect_clean.strip`）：只认「占位紧跟落点词、前面
  只有界面名」的裸句——「弹出提示」「输入框显示」「页面提示」。
- 收口口径（`common=False`，语义修正 S2 反插之后）：S2 只往「提示/显示/出现」后方
  倒话，槽前有步骤状语／槽后跟断言分句的，都算「已经断言过」，只删槽。

判据只认句法骨架与占位形态，不碰业务词。
"""

from __future__ import annotations

import re

# 去掉这些不变量词之后，剩下的才是这句话「说了什么」。
_NEUTRAL = re.compile(
    r"页面|弹窗|对话框|区域|列表|字段|输入框|下拉框|文本框|按钮|页签|栏|面板|系统|"
    r"显示|展示|出现|弹出|存活|存在|是|为|在|的|了|着|时|后|中|内|下|上|里|已")
_FILLER = re.compile(r"[，,。；;：:了着的]")
_NUM = re.compile(r"^\s*\d+\s*[、.．)）]\s*")
_SEP = re.compile(r"[，,；;。]")
_POS = "显示|展示|出现|提示|弹出|报错|置灰|变红|变灰|高亮|不可点"
_POS_HEAD = re.compile(r"(?:界面名)?")


def _clause(lead: str, pos: int | None = None) -> str:
    """占位所在分句：`lead` 前 `pos` 个字里、最后一个标点之后的一段（默认到末尾）。"""
    cut = max((m.end() for m in _SEP.finditer(lead, 0, len(lead) if pos is None else pos)),
              default=0)
    return _NUM.sub("", lead[cut:])


def _content(text: str) -> str:
    return _FILLER.sub("", _NEUTRAL.sub("", text))


def says_what(lead: str, tail: str, common: bool) -> bool:
    """删掉这个占位后，句子还说不说得出来（非空即可判 PASS/FAIL）。

    老口径：分句去掉不变量词后为空、且槽后没跟着别的分句，才算「什么都没剩」。
    收口口径再宽一档：槽前跟了步骤状语（「点击提交后页面提示」）也算没有落点——
    S2 倒进来的槽后面本来就接不上东西。
    """
    c = _clause(lead)
    said = _content(c)
    tail_txt = re.sub(_NUM, "", tail or "")
    if re.match(r"^[，,]", tail_txt):
        return common                    # 槽后另起断言分句：老口径算，S2 新倒的槽不算
    if not has_pos(c):
        return False                     # 分句里没有落点词：这句话不是在说「出现什么」
    if said and not _only_head_at_pos(c):
        return True                      # 落点词前后还有自己的话（出现失败或降级提示）
    if not common and re.search(r"在「[^」]{1,20}」", c):
        return True                      # 「在「X」下方提示」：位置已点名，判得了在哪
    return False


def landing(lead: str) -> str:
    """只交代「在哪看」的分句，整个换成落点句（分句开头已点界面就沿用）。"""
    c = _clause(lead).strip()
    m = re.match(r"^(?:步骤[，,]\s*)?(页面|弹窗|对话框|区域|列表|字段|输入框|下拉框|文本框|按钮|页签|栏|面板|系统)", c)
    if not m:
        return "页面出现提示类反馈，具体文案以实测为准"
    anchor = "" if m.group(1) == "页面" else f"（{m.group(1)}内）"
    return f"出现提示类反馈{anchor}，具体文案以实测为准"


def has_pos(c: str) -> bool:
    return bool(re.search(_POS, c))


def _ends_at_pos(c: str) -> bool:
    """分句在「界面名 + 落点词」处结束（后面至多一个字的余缀）。"""
    return bool(re.search(r"(?:" + _POS + r")[^，,。；;]{0,1}$", c))


def _only_head_at_pos(c: str) -> bool:
    """落点词前面只有界面名/步骤状语，后面没有自己的修饰。"""
    m = re.search(r"(?:" + _POS + r")([^，,。；;]*)$", c)
    if not m:
        return False
    return len(_content(m.group(1))) == 0


def fragile(lead: str, tail: str = "", common: bool = True) -> bool:
    """降级文案：分句只有「界面名 + 落点词（+ 占位）」，换成落点句。

    把断言从「说什么」降到「在哪、出现没出现」。收口口径（common=False）连
    「点击提交，页面提示（…）」这种带步骤状语的也算——它原本什么都没说。
    """
    c = _clause(lead)
    if re.search(r"^[，,]?\s*(?:且|并|同时|再|然后|不|未)", tail or ""):
        return False                   # 槽后紧跟 AND/否定分句：落点句会插进两个断言中间
    if not common and re.match(r"^[，,]", tail or ""):
        return True                    # S2 倒的槽前面没话说：后面接什么也不可判，补落点
    if not _ends_at_pos(c) or not _only_head_at_pos(c):
        return False
    head = re.sub(r"(?:" + _POS + r")[^，,。；;]{0,1}$", "", c)
    if re.search(r"在「[^」]{1,20}」", head) or not common:
        return False                   # 位置已点名 / 收口：用户点名的降级句照样补落点
    if _content(head):
        return common                  # 前面还有落点词/修饰：老口径不换
    if common:
        return True
    # 收口：落点词前只有步骤状语（「点击提交后页面提示」）也换；前有界面名词时靠
    # says_what 兜住（槽前是动词，前面没有能判的东西）
    return not re.search(r"(?:页面|弹窗|对话框|区域|列表|字段|输入框|下拉框|文本框|按钮|页签|栏|面板|系统)", head)
