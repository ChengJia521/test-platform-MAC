"""从步骤文本里抽「字段名 + 值」，值只保留最短的干净 token。

从 step_patterns.py 拆出（单文件 ≤300 行约定）。step_patterns 负责「这句话是
什么动作」，本模块只负责「这个动作作用在哪个字段、填什么值」。

三类真实错误（由生成 script 反查出来）：
    在「A号」输入框输入 V1，并选择「B颜色」为蓝色
        → fill("V1，并")            值越界，把下一个动作的连接词吞进来
    选择B颜色蓝色
        → select_option("B颜色蓝色")  值里带了字段名
    保持「A号」输入框为空
        → fill("框为空")            「为空」被当成文本

规则只有三条：
  1. 值到「标点 / 连接词+动词」为止（最短 token）；
  2. 值前面粘着的字段名一律剥掉，剥下来的名字还能当定位用的 label；
  3. 为空/清空类步骤的值是空串 ""。
"""

from __future__ import annotations

import re

__all__ = ["clean_value", "split_field", "is_empty_step", "is_noisy",
           "EMPTY_WORDS"]

# 全角/弯引号：字段名、按钮名常被这些包住。
_L = "「『【'\"“‘［\\["
_R = "」』】'\"”’］\\]"

# 值的硬边界：句读类标点。空格**不是**边界（「2026-05-25 08:00～…」含空格），
# 冒号也不是（时间 08:00），非数字后的冒号另用 _COLON_RE 切。
_STOP_RE = re.compile(r"[，,。；;、！!？?（）()【】「」『』《》<>\"'“”‘’]")
_COLON_RE = re.compile(r"(?<![0-9])[：:]")

# 软边界：连接词后面紧跟动作词时，值到此为止（「V1并点击查询」）。
_CHAIN = re.compile(
    r"(?:然后|接着|之后|并|再|且|后)"
    r"(?=(?:点击|输入|填写|填入|选择|勾选|查看|打开|进入|切换|上传|下载|导出|刷新|按|回车))")
# 值尾部残留的连接词/语助词，逐个剥干净。
_TAIL_RE = re.compile(r"(?:然后|接着|之后|并|再|且|后|了|呢|的)+$")

# 「为空」类步骤：值是空串，不能把「框为空」「空值」填进去。
EMPTY_WORDS = ("为空", "空值", "置空", "清空", "留空", "不填", "空", "无", "是空")
_EMPTY_RE = re.compile(r"^(?:" + "|".join(EMPTY_WORDS) + r")$")
# 页面元素名词不是值：「查看页面并核对本地文件选择窗口」曾被译成
# select_option("窗口")——「文件选择窗口」里的「选择」不是动作。
_ELEMENT_WORDS = ("窗口", "按钮", "图标", "页面", "列表", "文件", "菜单",
                  "页签", "选项", "弹窗", "区域", "输入框", "下拉框", "字段", "栏")
# 空值步骤的判定：字段（可带引号）后面跟 输入框/框/字段 再跟「为空」。
_EMPTY_STEP_RE = re.compile(
    rf"(?:保持|让|将|把|在)?\s*[{_L}]?([^{_L}{_R}，。；、\s]{{2,12}}?)[{_R}]?"
    r"(?:输入框|文本框|搜索框|框|字段|栏|下拉框)?\s*(?:中)?\s*"
    r"(?:为空|空值|留空|不填|是空的|没有值)")

# 字段名词典：值前面粘着的字段名。只收**通用 UI 词**（时间/日期类），
# 业务字段名（如某项目的「××时段」）一律不进词典——通用性红线。
_FIELD_NOUNS = (
    "开始时间", "结束时间", "开始日期", "结束日期", "起始时间", "时间范围",
)
# 兜底启发式：字段名多以这些词收尾，遇到没进词典的新字段也能切开。
# 配合 split_field 的**最长优先**扫描：长字段名（「A时长阈值」这类「中间词
# 也以后缀结尾」的复合名）先按整体命中，不会被中间的「时长」切半。
_FIELD_SUFFIX = ("时间", "时段", "阈值", "窗口", "名称", "类型", "状态", "级别",
                 "时长", "数量", "编码", "范围", "间隔", "日期", "地址",
                 "号码", "号", "色", "名", "值", "码", "框", "栏", "键", "率")


def _is_cjk(s: str) -> bool:
    return bool(s) and all("\u4e00" <= ch <= "\u9fff" for ch in s)


# 捕获结果里混进这些词 = 抓的是另一个动作的串，宁可放弃也不生成错误定位器。
_ACTION_VERBS = ("点击", "输入", "填写", "填入", "选择", "勾选")
_VERIFY_WORDS = ("查看", "检查", "验证", "确认", "观察")

# 字段名/按钮名常带注解：「统一信用代码（待确认：实测口径）」。注解是**给人看的
# 说明**，不是名字的一部分——判噪前先摘掉，否则注解里的「确认」「验证」会把整个
# 字段名判成噪音（2026-11-15 实测：该字段两步全落 TODO）。
_ANNOT_RE = re.compile(r"[（(【\[][^）)】\]]{0,30}[）)】\]]")


def strip_note(txt: str) -> str:
    """去掉名字里的括号注解：「A（待确认：×）」→「A」；只摘注解，不动别的字。"""
    return _ANNOT_RE.sub("", str(txt or "")).strip()


def is_noisy(txt: str) -> bool:
    """字段名/值里是否混入了其他动作词（括号注解先摘掉再判）。"""
    t = strip_note(txt)
    return (any(w in t for w in _ACTION_VERBS)
            or any(w in t for w in _VERIFY_WORDS))


def is_empty_step(s: str) -> tuple[bool, str]:
    """「X 输入框为空」→ (True, "X")；不是空值步骤 → (False, "")。"""
    m = _EMPTY_STEP_RE.search(s)
    return (True, m.group(1).strip()) if m else (False, "")


def split_field(token: str) -> tuple[str, str]:
    """「A号V1」→ ("A号", "V1")；分不开就回 ("", 原样)。

    只在「字段名 + 值」粘连（中间没有输入框/冒号）时才用得上，典型写法
    「输入A号V1」「选择B颜色蓝色」。词典命中后走**最长优先**的后缀扫描：
    复合名（「A时长阈值10」）按整体切出，不会被中间的「时长」切半。
    """
    if not token:
        return "", ""
    for noun in sorted(_FIELD_NOUNS, key=len, reverse=True):
        if token.startswith(noun) and len(token) > len(noun):
            return noun, token[len(noun):]
    for i in range(min(len(token), 9) - 1, 1, -1):
        head = token[:i]
        if _is_cjk(head) and head.endswith(_FIELD_SUFFIX):
            return head, token[i:]
    return "", token


def clean_value(raw: str, label: str = "") -> tuple[str, str]:
    """把「输入/填写/选择」后面的原文收敛成 (label, 值)。

    label 传入已知字段名（来自引号段），值时若又粘了一遍同样的字段名会被剥掉；
    没传 label 时按词典/后缀启发式从值里切出字段名。空值步骤返回 ""。
    """
    s = re.sub(r"^[\s为成是=：:]+", "", str(raw or ""))
    # 先剥引号再切标点：值本身可能就是「蓝色」，先切标点会把引号当正文切没。
    s = s.strip().strip(_L + _R).strip()
    sep = _COLON_RE.search(s)                   # 「字段：值」→ 冒号是字段分隔
    if sep and sep.start() > 0 and s[sep.end():].strip():
        head = s[:sep.start()].strip().strip(_L + _R).strip()
        if _is_cjk(head) and len(head) <= 12:
            label, s = (label or head), s[sep.end():]
    s = _STOP_RE.split(s, maxsplit=1)[0]        # 句读到点即止
    s = _CHAIN.split(s, maxsplit=1)[0]          # 连接词 + 动作词 → 下一句了
    s = s.strip().strip(_L + _R).strip()
    s = _TAIL_RE.sub("", s).strip()
    if label and s.startswith(label) and len(s) > len(label):
        s = _TAIL_RE.sub("", s[len(label):]).strip()
    else:
        head, tail = split_field(s)
        if head:                                # 值自带字段名：剥出来当 label 用
            label, s = (label or head), tail
    # 防御：「输入框为空」被上一级正则漏过来时，别把「框」当值。
    s = re.sub(r"^(?:输入框|文本框|搜索框|框|字段|栏|中)", "", s)
    if not s or _EMPTY_RE.match(s) or s in _ELEMENT_WORDS:
        return label, ""       # 空值 / 抽到的其实是页面元素名，都不算值
    return label, s
