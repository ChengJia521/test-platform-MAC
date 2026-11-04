"""【待确认】标记的统一识别与净化（2026-11-01）。

## 为什么要有这个模块

`【待确认】` 全平台有**两种写法、两个消费口径**，长期错位：

1. 平台自己追加的是完整写法 `【待确认】`（`pending_confirm.scan`），
   断言层 `"【待确认】" in text` 能认出来 → 降级 TODO。
2. 模型和平台自补用例写的是**带描述的变体**：`【待确认提示文案】`、
   `【待确认具体条数】`、`【待确认命名规则】`。字符串完整匹配**认不出来**，
   于是这些「作者自己都说不确定」的片段被当成硬真值去断言
   ——`assertion_map` 里记载的真机事故（test_11/12 把
   「提示取值范围5~10000【待确认】」当硬真值，页面实际写
   「请输入5-10000内的正整数」，一字之差全挂）就是这么来的。

实测 4 份真实产物、420 条用例：**192 处标记里 124 处是空描述**（平台追加），
另 68 处是带描述的变体（隐形标记）。

## 两种处理

- `has_mark()` / `describe()`：统一识别，消费端不再各写一套字符串匹配；
- `sanitize()`：**先净化再断言**。原文含一处未知就把整句判死，等于让
  2/3 可判定的内容陪葬（真实样本
  「不发起查询，…提示必填文案【待确认】，焦点定位到「车牌号」输入框」
  里「不发起查询」「焦点定位」都是可断言的）。净化剥掉未知片段后
  交给规则引擎，能断就断、断不了再 TODO。

## 净化是「宁可不动」的

判死条件（任一命中就返回原文，不做净化），都是踩过的：

- 标记描述里写「文案」且句子里有引号文案 —— 引号里那句话本身就是猜的，
  剥了标记它就成了硬真值，必假失败；
- 剥完还含数字 —— 数字最容易被当硬真值（上面那条事故就是数字）；
- 剥完还含「文案 / 条数 / 清单 / 命名规则」等抽象词 —— 说明这句的断言点
  本身就是那个未知的东西，没有可判定部分可留；
- 剥完是残句（以「，」「的」「为」收尾）或短到不成句。
"""

from __future__ import annotations

import re

# 统一标记：完整写法与带描述变体都算。【待确认】/【待确认提示文案】/【待确认：…】
MARK = re.compile(r"【待确认[^】]*】")

# 括号式文案说明：「（文案【待确认】）」整段就是「文案未知」的注脚，可整体删。
# 限长避免跨句误吃（真实样本最长「（文案为「请输入5-10000内的正整数」【待确认】）」）。
_PAREN_NOTE = re.compile(r"[（(][^）)\n]{0,30}【待确认[^】]*】[^）)\n]{0,4}[）)]")

# 剥完还留着这些词 → 这句的断言点就是那个未知项，没有可判定部分。
_ABSTRACT = ("文案", "条数", "清单", "命名规则", "取值规则", "标识规则",
             "格式要求", "列名", "文件名")

_DIGIT = re.compile(r"\d")
_QUOTE = re.compile(r"[「『\"“]")
_QUOTE_BODY = re.compile(r"(?:提示|文案为|文案是|显示为|展示为|写的是)\s*"
                         r"[「『\"“]([^」』\"”]{2,})")

# 像「具体文案」而不是「语义分类」的表述：净化后留着它们，等于把模型猜的整句
# 提示语升格成硬真值——真实样本「提示结束时间不能早于开始时间【待确认】」，
# 页面实际可能是「结束时间需晚于开始时间」，断「不能早于」必假失败。
# 「提示查询失败 / 提示必填 / 提示非法车牌号」是状态分类，不受这条影响。
_DICTATED = re.compile(r"(不能|不可|不得|禁止|请|须|应当|应该|必须|需要|需)")
_EMPTY_PAREN = re.compile(r"[（(]\s*[）)]")
_BROKEN_TAIL = ("，", ",", "的", "为", "是", "以", "：", ":")
_MIN_LEN = 4


def has_mark(text) -> bool:
    """有没有待确认标记（含带描述的变体）。消费端统一用这个判断。"""
    return bool(MARK.search(str(text or "")))


def describe(text) -> list[str]:
    """取出标记内的描述文本。【待确认】→ ""；【待确认提示文案】→ "提示文案"。"""
    return [m.group(0)[4:-1].strip() for m in MARK.finditer(str(text or ""))]


def strip_all(text) -> str:
    """只去标记本身（不动内容），用于展示场景，不做断言。"""
    return MARK.sub("", str(text or "")).strip()


def sanitize(sentence) -> tuple[str, bool]:
    """一句预期 → (可断言的净化句, 是否净化成功)。

    返回 `(原句, False)` 表示「这句的未知是核心，按原逻辑降级」，
    调用方保持既有的 TODO / 跳过行为即可——**净化失败不等于出错**。
    """
    src = str(sentence or "")
    if not MARK.search(src):
        return src, True

    desc = "".join(describe(src))
    # 描述里点明「文案」+ 句子里有引号 → 引号内容本身是猜的，剥了必假失败。
    if "文案" in desc and _QUOTE.search(src):
        return src, False
    # 描述说的是「清单 / 列 / 条数 / 命名」→ 未知的是**内容本身**，剥掉标记等于把
    # 猜出来的内容升格成事实（真实样本「模板含品类代码、品类名称等列【待确认列清单】」）。
    if any(k in desc for k in ("清单", "列", "条数", "命名", "规则")):
        return src, False

    out = _PAREN_NOTE.sub("", src)          # 先整体删括号式注脚
    out = MARK.sub("", out)                 # 再删裸标记
    out = _EMPTY_PAREN.sub("", out)
    out = re.sub(r"文案(?![为是])", "", out)  # 「提示必填文案」→「提示必填」
    out = out.strip(" 　，,；;、。")

    if len(out) < _MIN_LEN:
        return src, False
    if _DIGIT.search(out):                  # 数字最易成硬真值，见模块注释
        return src, False
    if _DICTATED.search(out):               # 像具体文案而非语义分类
        return src, False
    # 剥完还留着一段像文案的引号内容（「机型代码」已存在）→ 那段本身就是待确认对象。
    # 单字符引号（按「-」展示）不算文案，放行。
    if _QUOTE_BODY.search(out):
        return src, False
    if any(k in out for k in _ABSTRACT):
        return src, False
    if out.endswith(_BROKEN_TAIL):
        return src, False
    return out, True


def sanitize_all(expected) -> tuple[list[str], list[str], bool]:
    """整条预期 → (净化后的句子列表, 未被净化句子的原文, 是否全部净化成功)。

    期望结果是「N 句预期对应 N 步」的硬约定，净化只改句内文字、**不增删句**，
    所以条数恒定；有一条净化不了就整条交给调用方按老逻辑降级。
    """
    from core.ui.assertion_map import split_expect

    items = split_expect(expected)
    if not items:
        return [], [], True
    clean, failed = [], []
    for s in items:
        got, ok = sanitize(s)
        clean.append(got)
        if not ok:
            failed.append(s)
    return clean, failed, not failed


# 「整条都待确认」的哨兵：备注只说「待产品确认（T-03）」、没写第几句时用它。
WHOLE = -1

_LINE_NO = re.compile(r"预期第\s*(\d+)\s*句")
_TAG = re.compile(r"(?:待产品确认|待确认)\s*[（(]\s*T-?\d+")


def pending_lines(note) -> set[int]:
    """从**备注**解析「哪几句预期真值未定」。返回句号集合，空集 = 无。

    为什么读备注而不是读正文（2026-11-01 改动）：以前平台把 `【待确认】` 插进
    预期正文，正文带着标记去评审像没做完。现在正文保持干净，位置信息写进备注
    （`待产品确认（T-03）文案待确认·预期第2句`），本函数就是那个约定的读取端。

    两种粒度：
    - **句级**（`·预期第N句`）：只有那一句判死，同条用例其它句照常断言——
      以前是整条一起陪葬，一条用例里 4 句预期有 1 句待确认，4 句全废；
    - **整条**（备注只有 T-xx、没写第几句）：返回 `{WHOLE}`，调用方整条判死。
    """
    s = str(note or "")
    got = {int(m.group(1)) for m in _LINE_NO.finditer(s)}
    if got:
        return got
    if _TAG.search(s):
        return {WHOLE}
    return set()
