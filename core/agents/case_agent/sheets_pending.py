# -*- coding: utf-8 -*-
"""待澄清清单的「问题」抽取：从用例里问出一句**产品能直接回答**的话。

为什么单独成文件（2026-11-03）：
`sheets.py` 顶到 300 行约定线，而「怎么把用例变成一句可答的提问」是
独立职责——它有自己的形态判定规则，与写盘完全无关。

口径（**形态过滤**是这里的核心）：
模型自标的待确认有两种写法——
  ① 备注「T-01 缺：某字段上限，需产品确认」→ 直接可用；
  ② 备注「T-01：<整段预期结果原文>」→ **不可用**：那是把用例正文抄进
     提问栏，产品根本没法回答（实测 T-01/T-02 两条）。
所以取出来的文字要先过形态闸：带步骤编号（1、2、3、）或超过 40 字的
一律判为「整段正文」，改问真正缺的那句文案（引号片段），再不行就给
一句按类型生成的、能直接问产品的话。
"""

from __future__ import annotations

import re

_Q_MARKERS = ("待澄清：", "待产品确认：", "待产品确认（",
              "需产品确认：", "需产品确认（", "缺：")
_Q_TAIL = re.compile(r"[。；;]")

# 整段正文型「问题」的识别：带**步骤编号**（1、2、3、）或过长 → 不是问题。
_STEP_NUM = re.compile(r"(?m)(?:^|\s)\d+[、.]")
_QUESTION_MAX = 40

# 引号里的原文片段——那才是真正缺的一句文案。
_FRAG = re.compile(r"[「\"“]([^」\"”]{2,30})[」\"”]")

# **用户可见提示文案**的特征（与 pending_confirm._COPY_HINT 同口径）。
# 引号里也可能是**页面名/页签名**（某查询页、某结果table），
# 那些不是缺失的文案，把它们当问题问出去等于问了个寂寞。
_COPY_HINT = ("暂无", "不能", "无法", "异常", "失败", "错误", "提示", "最多",
              "至少", "请", "禁止", "未", "超出", "不支持", "超过", "上限",
              "锁定", "重试", "校验", "格式", "不足", "不可", "已", "为空",
              "重复", "必填", "正整数", "位数", "非法")

# 模型自标的补充解释行里，这些词出现说明它仍在复述正文，不算一句提问。
_ECHO = ("待确认", "待澄清", "待产品确认", "需产品确认")

# 提问意图的特征：句子里有这些，说明它确实在问一件事，可以直接进清单。
# 三类词都要收——只看疑问词会误伤两种常见写法：
#   ① 缺口说明「导出文件命名规则**需求未写**」：没有疑问词，但在指缺口；
#   ② 提问名词「名称为空时的提示**文案**」：问的是"要写什么文案"。
_ASK_HINT = ("是否", "还是", "哪些", "哪个", "多少", "能否", "可否", "何时",
             "请确认", "请给", "请明确", "需产品", "口径", "未定义", "未写明",
             "未说明", "未描述", "未覆盖", "未写", "未定", "未约定", "未涉及",
             "文案", "规则", "机制", "上限", "下限", "取值", "边界", "名称",
             "方式", "策略", "范围", "频次", "？", "?")

# 预期断言的典型措辞：出现它们说明这句话在**陈述预期会怎样**，不是提问。
# 实测（2026-11-03）清单里混进 4 条这种：「仍只有 1 条记录，未产生重复数据」
# 「条数与刷新前一致，未因刷新再次触发提交」「跳转登录页…」「该入口不可见或置灰」
# ——产品看到不知道要答什么。
_ASSERT_HINT = ("未", "不", "均", "仍", "一致", "置灰", "隐藏", "跳转", "回到",
                "展示", "显示", "提示", "进入", "返回", "选中")


# V3.2 checkpoint_format 红线：待澄清条目是**一句能问产品的话**，不许用
# 「预期：」「前置条件：」「操作：」这类标签开头（mac 侧 2026-11-06 交接自曝
# 18 条 T-xx 中招）。标签是「整段正文被抄进提问栏」的残留，摘掉才是提问。
_LABEL_HEAD = re.compile(
    r"^(?:-\s*)?(?:前置条件|操作(?:步骤)?|测试步骤|步骤|预期结果|预期)\s*[：:]\s*")


def _unlabel(q: str) -> str:
    """摘掉问题开头的正文标签（可连续多个：「预期：步骤：…」）。"""
    s = str(q or "")
    while True:
        s2 = _LABEL_HEAD.sub("", s)
        if s2 == s:
            return s.strip()
        s = s2


def as_question(text: str) -> str:
    """把「预期复述句」补成一句能问产品的话（形态对，信息不丢）。

    只在**确定它不是提问**时动手：命中断言措辞、且一个提问特征都没有。
    不改写原句——改写会把真正要问的口径弄丢（「第三方回调丢失的补偿机制」
    这类没有疑问词但是在问的，必须原样放行）。
    """
    s = str(text or "").strip()
    if not s or any(k in s for k in _ASK_HINT):
        return s
    if not any(k in s for k in _ASSERT_HINT):
        return s
    return f"该预期是否成立需产品确认：{s}"


def is_whole_expectation(text: str) -> bool:
    """这段文字是不是「整段预期结果」而不是一句可答的问题。

    超长**不再直接判死**（2026-11-15）：平台自己产的合法提问本来就长——
    「「法人身份证号」PRD 提到需要校验但未写明口径（允许的取值、边界、提示文案），
    请补充。」44 字，被 40 字线判死后 question() 回退到标题残片
    「法人身份证号校验口径未定义」，产品看到这句不知道要答什么（实测 5 条）。
    改成：超长**且没有任何提问特征**才算整段正文——`as_question` 用的是同一套
    `_ASK_HINT`，两处口径一致。
    """
    s = str(text or "").strip()
    if not s:
        return True
    if _STEP_NUM.search(s):
        return True
    return len(s) > _QUESTION_MAX and not any(k in s for k in _ASK_HINT)


def missing_fragment(text: str) -> str:
    """从整段正文里捞出引号中的原文片段（真正缺的那句文案）。

    只认**带提示文案特征**的片段：引号里也可能是页面名/页签名
    （某查询页、某结果table），那些不是缺失的文案。
    """
    for m in _FRAG.finditer(str(text or "")):
        frag = m.group(1).strip()
        if not (2 <= len(frag) <= 30):
            continue
        if not any(k in frag for k in _COPY_HINT):
            continue
        return frag
    return ""


def generic_question(title: str) -> str:
    """连片段都捞不到时，给一句能直接问产品的话（而不是抄用例正文）。"""
    t = str(title or "").strip()
    if not t:
        return "需产品确认：该用例引用的口径 PRD 未定义"
    return f"{t}：该用例引用的口径 PRD 未定义，需产品确认"


# 交付层 E5 修复注入的是**内部标记**，不是产品可答的问题：完整问题已由
# delivery_dangling 的 items 单独登记。不剔的话 question() 会把「需产品确认：」
# 当问题起点，切出「具体目标态/取值，见待澄清清单）」抄进清单首行
# （2026-11-12 交付预演实测 T-01）。只作用于抽取，不改用例正文。
_FIX_MARK = re.compile(
    r"[（(]需产品确认：[^（）()]*?见待澄清清单[）)]")


def question(case: dict) -> str:
    """待确认问题：要能直接拿去问产品，不是把用例标题抄一遍。

    模型实际写法有三种（都见过）：备注「T-01 缺：…，需产品确认」、
    备注/预期「待产品确认：…」、预期里就地标「…【待确认】」。
    """
    title = _FIX_MARK.sub("", str(case.get("用例标题") or ""))
    note = _FIX_MARK.sub("", str(case.get("备注") or ""))
    expect = _FIX_MARK.sub("", str(case.get("预期结果") or ""))
    from core import pending_mark as _pm
    # 备注最贴题，其次占位标题里的那句话，最后才看预期（预期的「需产品确认」常是泛指）。
    for text in (note, title, expect):
        for marker in _Q_MARKERS:
            if marker in text:
                q = text.split(marker, 1)[1]
                q = re.sub(r"^T-\d+[）)]?", "", q).strip(" 　：:｜|")
                q = _unlabel(q)
                q = _Q_TAIL.split(q)[0].strip(" 　，,：:")   # 一句就够，别塞整段备注
                if q and not is_whole_expectation(q):
                    return as_question(q)
    for text in (note, expect):
        for line in text.splitlines():
            if "待确认" not in line:
                continue
            q = re.sub(r"^\s*T-\d+\s*", "", line)
            q = re.sub(r"^\s*\d+、", "", q)
            q = _pm.strip_all(q)
            q = _unlabel(q)
            q = _Q_TAIL.split(q)[0].strip(" 　，,：:")
            if q and not is_whole_expectation(q):
                return as_question(q)
    # 走到这里说明模型给的是整段正文型「问题」：改问真正缺的那句文案。
    frag = missing_fragment(note + "\n" + expect)
    if frag:
        return frag        # 引号片段本身就是答案（缺的那句文案），不再包一层提问
    # 备注里若有一句**不含步骤编号**的实质说明（模型自标的补充解释），
    # 那是模型自己想问的东西，比兜底句贴题。
    for text in (note, title):
        for line in str(text or "").splitlines():
            line = re.sub(r"^\s*T-\d+\s*[:：]?", "", line).strip()
            line = re.sub(r"^\s*\d+[、.]\s*", "", line).strip()
            line = _unlabel(line)
            if not line or is_whole_expectation(line):
                continue
            if any(k in line for k in _ECHO):
                continue
            return as_question(line)
    return generic_question(title)


__all__ = ["generic_question", "is_whole_expectation", "missing_fragment",
           "question"]
