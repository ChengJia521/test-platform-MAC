# -*- coding: utf-8 -*-
"""可判定句里残留的「以实测为准」：换成「执行时补记实际文字」（从 expect_clean 拆出）。

「页面显示「以实测为准」的提示（需按要求上传行驶证主页）」——需求已写明要看到什么，
只是不保证逐字；留着原文让执行人对着判，交付稿里不再出现「以实测为准」这种字眼：

    →「出现提示类反馈（需按要求上传行驶证主页）；实际提示文字执行时补记」

需求写在正文里（「提示需向车主发起授权申请」，不以括号收尾）时只删占位，不补落点句
——补了会插进两个断言中间。
"""

from __future__ import annotations

import re

# 可判定说法里的「以实测为准」：「页面显示「以实测为准」的提示（需按要求…）」。
# 落在「，」或句尾截止：正文写的需求（「提示需向车主发起授权申请，列表…」）另行处理。
_SOFT = re.compile(
    r"(?:页面|弹窗|对话框|区域|列表|字段|输入框|下拉框|文本框|按钮|页签|栏|面板|系统)?"
    r"(?:显示|展示|出现|提示|弹出|报错)?\s*「以实测为准」的?(?:提示|反馈|文案|报错|文字|弹窗)?"
    r"(?:(?P<b>[（(])(?P<req1>[^（）()，,。；;]*)[）)])?"
    r"(?P<req2>[^，,。；;）)（(]*)?"
    r"|提示(?P<req3>[^，,。；;「」]*)(?P<t>[，,。；;]|$)")
# 去掉「以实测为准」后还剩什么可以判（提示了哪类事、页面给没给反馈）。
_SAYS = re.compile(r"成功|失败|拦截|拒绝|报错|异常|错误|已存在|已绑定|已解绑|不可|无法|不能|"
                   r"需|要|请|上传|选择|填写|至少|不能为空|提示")


def soften(lines: list[str]) -> tuple[list[str], int]:
    """把可判定句里残留的「以实测为准」换成「执行时补记实际文字」；返回 (行, 改了几处)。"""
    out, n = [], 0
    for ln in lines:
        if "以实测为准" not in ln:
            out.append(ln)
            continue

        def _sub(mm: re.Match) -> str:
            nonlocal n
            lead = str(mm.group("req3") or "").strip()
            if "req3" in mm.groupdict() and mm.group("req3") is not None:
                if lead:                     # 「提示需向车主发起授权申请」：需求写在正文里
                    return f"提示类反馈（{lead}）" if _SAYS.search(lead) else mm.group(0)
                tail = str(mm.group("t") or "")  # 「提示，列表不新增…」：读后半句
                return "" if _SAYS.search(tail) else mm.group(0)
            req = str(mm.group("req1") if mm.group("b") else mm.group("req2") or "")
            req = req.strip(" ，,。；;：:")
            if not (req and _SAYS.search(req)):
                return mm.group(0)
            n += 1
            if not mm.group("b"):        # 需求写在正文里：补落点会插进断言中间
                return f"提示类反馈（{req}）"
            return f"出现提示类反馈（{req}）；实际提示文字执行时补记"
        out.append(_SOFT.sub(_sub, ln))
    return out, n
