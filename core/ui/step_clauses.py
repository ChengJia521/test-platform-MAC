"""合并子句拆分：一步里写了两个动作（「点击菜单A，点击B」「输入X后点击🔍」）。

病史（2026-10-29 真机子集 run 120212）：
- 「点击菜单「车辆查询」，点击「历史轨迹」table」被 action 层当成**一个**切页签动作，
  只产出了 `_click_named(page, "历史轨迹")`——菜单没点、页面还停在别处，B 自然找不到；
- 「输入云F03786D，车牌颜色自动填充黄绿色后点击🔍」把填充与点击挤在同一次翻译里，
  点击紧跟着选择动作发出，下拉弹出层还没收，查询根本没发起（结果区一直空）。

规则只做**保守切分**：切点必须是「标点/后」+「动作动词」，切点不落在引号/括号内，
且**前半段必须本身是个动作**（有动词、不是否定句、不是「查询完成」这类叙述），
否则宁可不切——「不修改「查询时段」…，直接点击【查询】」这种前半段是否定/叙述的
句子，切开会把「不修改」翻成一次真赋值，等于改坏条件。

切完每段仍是同一步（步骤号与断言归属不变），只是逐段按顺序翻译：前面那段翻完
才翻后面那段，天然满足「等填充生效再点查询」。
"""

from __future__ import annotations

import re

__all__ = ["split", "actions"]

# 切点前的标点或承接词；切点后必须是动作动词（避免把「…，车牌颜色填Y」切散）。
_PUNCT = re.compile(r"[，,；;]\s*")
_AFTER = re.compile(r"(?:后|完毕|之后)\s*")
_VERB_ANY = re.compile(r"(?:点击|点开|点选|按下|输入|填写|填入|选择|设置|修改"
                       r"|切换|进入|登录|勾选|上传|导出|下载)")
_VERB_CLICK = re.compile(r"(?:点击|点开|点选|按下|长按|双击)")
# 标点后的承接词：不含「直接」——「…，直接点击【查询】」切开会留下一段叙述。
_CONNECT = re.compile(r"(?:然后|接着|随后|再|并)?")
_AFTER_CONNECT = re.compile(r"(?:然后|接着|随后|再|直接)?")

# 引号/括号：切点落在里面就放弃（「点击【上传模板】」不能被切开）。
_OPEN = "「『【[（("
_CLOSE = "」』】]）)"

# 前半段「本身是个动作」的判定：动作词 + 排除否定句与纯叙述。
_ACTION = re.compile(r"(?:点击|点开|点选|按下|长按|双击|输入|填写|填入|选择"
                     r"|设置|修改|切换|进入|登录|勾选|取消勾选|上传|下载"
                     r"|导出|拖|滚动|悬浮|回放|播放|暂停|查询)")
_NEG = re.compile(r"(?:不|未|无|无需|别|勿)(?:修改|改动|调整|变更|填写|填入|选择"
                  r"|设置|清空|勾选|点击|输入|切换)")


def _depth(text: str, pos: int) -> int:
    """pos 之前未闭合的括号层数（>0 表示切点在某对括号内部）。"""
    depth = 0
    for ch in text[:pos]:
        if ch in _OPEN:
            depth += 1
        elif ch in _CLOSE and depth:
            depth -= 1
    return depth


def _pick(s: str, start: int, end: int, verb: re.Pattern,
          connect: re.Pattern) -> int:
    """切点位置：标点/后之后，跳过承接词，必须是动作动词。"""
    rest = connect.match(s, end)
    pos = rest.end() if rest else end
    return pos if verb.match(s, pos) else -1


def _ok_head(head: str) -> bool:
    """前半段能不能独立成动作：有动作词、不是否定、不是「查询完成」这类叙述。"""
    text = str(head or "").strip(" ，,；;、")
    if not text or _NEG.search(text) or not _ACTION.search(text):
        return False
    # 只剩「查询完成/加载完毕」这类状态叙述（动作词前没有任何操作对象）。
    return not re.fullmatch(r"[^，,；;]{0,6}(?:完成|结束|完毕|之后|后)", text)


def actions(text: str) -> list[int]:
    """返回所有合法切点位置（升序）。"""
    s = str(text or "")
    cuts: list[int] = []
    for m in _PUNCT.finditer(s):
        pos = _pick(s, m.start(), m.end(), _VERB_CLICK, _CONNECT)
        if pos > 0 and _depth(s, m.start()) == 0 and _ok_head(s[:pos]):
            cuts.append(pos)
    for m in _AFTER.finditer(s):
        pos = _pick(s, m.start(), m.end(), _VERB_ANY, _AFTER_CONNECT)
        if pos > 0 and _depth(s, m.start()) == 0 and _ok_head(s[:pos]):
            cuts.append(pos)
    return sorted(set(cuts))


def _tidy(text: str) -> str:
    """去掉子句两端的标点与承接词（「…黄绿色后」→「…黄绿色」）。"""
    out = str(text or "").strip(" ，,；;、")
    return re.sub(r"(?:然后|接着|随后|之后|完毕|后|再|并)$", "",
                  out).strip(" ，,；;、")


def split(text: str) -> list[str]:
    """把一步拆成若干子句；没有合法切点时原样返回单元素列表。"""
    s = str(text or "").strip()
    if not s:
        return []
    parts, last = [], 0
    for pos in actions(s):
        head = _tidy(s[last:pos])
        if head:
            parts.append(head)
            last = pos
    tail = _tidy(s[last:])
    if tail:
        parts.append(tail)
    return [p for p in parts if p] or [s]
