"""动作词表与共用小工具（从 action_map 拆出，单文件 ≤300 行约定）。

引号字符集、汉字数字、序数、名字抽取、剩余片段修剪——这些既被「点击/导出」族用，
也被「地图/勾选/回放」族用，单独成模块避免 action_map 与 action_map_visual 互相
import 成环。改动这里等于改所有动作的解析口径，别在别处另抄一份。
"""

from __future__ import annotations

import re

from core.ui.data_files import _quote as _q


_L = "「『【'\"“‘［\\["
_R = "」』】'\"”’］\\]"
_NAME = rf"[{_L}]([^{_L}{_R}]{{1,24}})[{_R}]"

# 名字里混进这些词 = 定位串串到了别的动作上，交回上层走通用分支。
_OTHER_VERBS = ("点击", "输入", "填写", "填入", "选择", "查看", "切换", "拖动",
                "双击", "右键", "悬浮", "滚动", "勾选", "导出", "回放", "暂停")

_CN_NUM = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _noisy(text: str) -> bool:
    return not text or any(w in text for w in _OTHER_VERBS)


def _names(s: str) -> list[str]:
    """步骤里所有引号段（「」『』【】'"），已去空白。"""
    return [x.strip() for x in re.findall(_NAME, s) if x.strip()]


def _count(s: str) -> int:
    """「勾选2台」「开启5台」→ 2 / 5；汉字数字也认，0 表示没写数量。"""
    m = re.search(r"(\d{1,2})\s*(?:台|个|条|辆|张|项|款|列)", s)
    if m:
        return max(1, min(int(m.group(1)), 50))
    m = re.search(r"([一二两三四五六七八九十])\s*(?:台|个|条|辆|张|项|款|列)", s)
    return _CN_NUM.get(m.group(1), 0) if m else 0


def _ordinal(s: str) -> int:
    """「第2辆车」「第 3 个」→ 2 / 3；没写序数返回 0。

    与 `_count` 分开：`_count` 是「一共操作几个」，序数是「操作列表里第几个」，
    「再勾选显隐开关选中第2辆车」只该点第 2 个开关，不能点前 2 个。
    """
    m = re.search(r"第\s*(\d{1,2}|[一二两三四五六七八九十])\s*(?:辆|台|个|条)", s)
    if not m:
        return 0
    got = m.group(1)
    return int(got) if got.isdigit() else _CN_NUM.get(got, 0)


def _after(s: str, m: re.Match) -> str:
    return s[m.end():].lstrip(" 　，,、；;后并再")


# 剩余片段里还有这些动作才值得接着翻；否则说明只是「…后查看/观察…」这类
# 结果描述，属于预期结果范畴，硬翻只会重复同一动作或生成空断言。
# 设置/修改/清空必须在内：动作命中后紧跟的常是**字段赋值**
# （「切换至「历史轨迹」table，将「停车时长阈值（分钟）」修改为10」），
# 漏了它这句赋值会被静默丢掉——tab 切过去了，值却没改，用例白跑。
_KEEP_VERBS = ("点击", "输入", "填写", "填入", "选择", "勾选", "切换", "双击", "右键",
               "悬浮", "滚动", "拖动", "拖拽", "缩放", "导出", "框选", "打开",
               "设置", "修改", "调整", "清空", "设为", "改为")


def _rest(rest: str) -> str:
    return rest if any(v in rest for v in _KEEP_VERBS) else ""


def _one_name(text: str) -> str:
    """从一段可能含多个引号段的文本里取**单个**名字（取最后一个 = 动作目标）。

    踩过：步骤写「切换至「实时位置」「历史轨迹」table」时，无引号兜底分支会把
    两个名字整体当字段名，产出 name="「实时位置」「历史轨迹」"——页面上永远
    匹配不到，每条白等 30 秒。这里按引号段拆开，只留最后一个（切换的目标）。
    """
    parts = [x.strip() for x in re.findall(_NAME, text) if x.strip()]
    if parts:
        return parts[-1]
    return re.sub(rf"[{_L}{_R}]", "", str(text or "")).strip()


# ------------------------------------------------------------------ 切页签

# 车牌文本形态（省份简称汉字 + 字母 + 4~6 位字母数字）：从步骤里抠车牌用。
_PLATE_IN_STEP = re.compile(r"[\u4e00-\u9fa5][A-Z][A-Z0-9]{4,6}")
