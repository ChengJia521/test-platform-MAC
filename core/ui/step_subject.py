"""借步骤主语：预期只说「做成了什么」，控件名与值要回配对的步骤取。

真机口径（2026-11-03 盘点 98 条用例）：18 句「X 录入成功」全落 TODO，原因写的
是「状态文案页面无可断证据」——判据没错，结论不完整。这类句子的真值不是一句
文案（页面根本不会显示「条件录入成功」），而是**上一步的录入确实生效了**：
输入框里应当回显刚输入的值。步骤与预期一一对应是平台硬约束（用例模板），
所以「借」不算猜。

两种步骤写法都要认：:

    在「<控件>」输入框输入AB12345        ← 引号写法（旧口径已支持）
    输入<控件>AB12345，<下拉控件>选项甲      ← 无引号写法（现场更常见）

无引号写法不能靠「猜字段名长度」：「<控件>AB12345」里字段与值粘在一起，
按中文串贪婪取到的是「<控件>A」。所以分两路取，都取不到就返回空让调用方留
TODO（宁缺勿假）：

① **字段表优先**：用项目侦察到的控件名做前缀匹配——事实来自页面，
   不是把业务词写进代码；
② **值优先**：先按「值」的形态定位值（ASCII 标识串 / 中文首字+字母数字），
   再把它前面紧邻的中文当字段名。
"""

from __future__ import annotations

import re

__all__ = ["subject_from_step", "is_fill_status"]

# 录入类动词：只收「往控件里放东西」的动作。「提交/保存」不收——那类是真的
# 会出 toast 的状态文案，走原有状态分支，不该被借主语抢走。
_VERB = re.compile(r"(?:输入|填入|填写|录入|选择|勾选|设置为|设为|填)")

# 段内清洗：步骤里常带「在/将/把」和「为/：/＝」这类连接词。
# 步骤编号必须一起剥：`split_steps` 的切分是「在编号前断开」，编号仍挂在
# 段首（「2、输入<控件>AB12345」），不剥就会被当成字段名的一部分
# （实测生成 `_expect_value(page, "2、<控件>", ...)`）。
_LEAD = re.compile(r"^(?:\d+\s*[、.．)]\s*|在|将|把|先|然后|并|再)+")
# 控件构件名（跟在引号控件名后面的那截）：「字段乙」**输入框**里输入X。
_CTRL = re.compile(r"^\s*(?:输入框|下拉框|文本框|选择框|搜索框|字段|栏)?\s*(?:中|内|里|上)?\s*")
_SEP = re.compile(r"[，,；;。]")
_TAIL = re.compile(r"(?:中|内|里|后|完成后|，.*)$")

# 「录入成功」类状态句：页面不会显示这句话，但它一定意味着「录入动作生效了」。
_FILL_STATUS = re.compile(
    r"(?:录入|填写|填入|输入|设置|选择)\s*(?:成功|完成|已完成)")

# 值末尾容易粘上的虚词/标点（「选项甲，」已由 _SEP 切掉，这里收句内残留）。
_TRIM = "，。；、,;:： 　"


def is_fill_status(src: str) -> bool:
    """这句预期是不是「录入动作成功」类的状态陈述。"""
    return bool(_FILL_STATUS.search(str(src or "")))


def _known_fields(project: str) -> list[str]:
    """项目侦察到的控件名，长的排前面（前缀匹配要最长优先）。"""
    try:
        from core.ui import page_facts as _pf
        names = _pf.fields(project)
    except Exception:                        # noqa: BLE001  无事实库 = 无这一路
        return []
    return sorted({n for n in names if n}, key=len, reverse=True)


def _matched(name: str, known: list[str]) -> bool:
    """这个名字对得上项目已知控件吗（含「A ⊂ 请选择A」这种包含关系）。"""
    if not name or not re.search(r"[\u4e00-\u9fa5]", name):
        return False
    return any(name == k or (len(name) >= 2 and name in k) for k in known)


def _from_known(body: str, known: list[str]) -> tuple[str, str]:
    """字段表前缀匹配：「<下拉控件>选项甲」→ (<下拉控件>, 选项甲)。"""
    for name in known:
        if not body.startswith(name) or len(body) <= len(name):
            continue
        rest = body[len(name):]
        rest = _VERB.sub("", rest, count=1).lstrip("为:：= ").strip(_TRIM)
        if rest:
            return name, rest
    return "", ""


def _from_value(body: str, known: list[str]) -> tuple[str, str]:
    """值优先：在「中文名 / ASCII 值」的交界处切，切出的字段名要对得上页面事实。

    切点本身有歧义（`字段甲AB12345` 可以是 `字段甲|AB12345`，也可以是
    `字段|甲AB12345`），语言层面判不出谁对，所以拿项目侦察到的控件名裁决：
    哪个切法的字段名是真控件就用哪个，都算不上就**不猜**（宁缺勿假）。
    """
    best = ("", "")
    for i in range(1, len(body)):
        field = body[:i].strip(_TRIM + "为:：=")
        value = body[i:].strip(_TRIM)
        if not field or not value or not re.search(r"[A-Za-z0-9]", value):
            continue
        if not _matched(field, known):
            continue
        if len(field) > len(best[0]):
            best = (field, value)
    return best


def subject_from_step(step: str, project: str = "") -> tuple[str, str]:
    """从配对步骤里取 (控件名, 输入值)；取不到返回 ("", "")。"""
    known = _known_fields(project)
    for seg in _SEP.split(str(step or "")):
        seg = seg.strip()
        if not seg:
            continue
        quoted = re.search(r"[「『]([^」』]{2,20})[」』]", seg)
        if quoted:                           # 引号写法：字段名是作者点名的
            rest = seg[quoted.end():]
            # 「输入框里输入X」先剥构件名，否则 `_VERB` 会把「输入框」的「输入」
            # 当动词删掉，值变成「框输入X」。
            rest = _CTRL.sub("", rest)
            rest = _VERB.sub("", rest, count=1).lstrip("为:：= ").strip(_TRIM)
            rest = _TAIL.sub("", rest).strip(_TRIM)
            if rest:
                return quoted.group(1).strip(), rest
            continue
        body = _LEAD.sub("", seg).strip()
        field, value = _from_known(body, known)
        if field and value:
            return field, value
        body = _VERB.sub("", body, count=1).lstrip("为:：= ").strip(_TRIM)
        field, value = _from_value(body, known)
        if field and value:
            return field, value
    return "", ""
