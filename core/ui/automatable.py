"""「这条用例能不能转成浏览器脚本」：步骤切分 + 关键词判定。

从 script_generator.py 拆出（单文件 ≤300 行）：判定规则是**用例筛选**的语义，
和「脚本怎么拼」是两件事，混在一起每加一个关键词都要动生成器。

两处必须共用 `split_steps`：历史上 is_automatable 按数字前缀切、generate 只按
换行切，整段「1、…；2、…」会被当成 1 个步骤，翻译时只取第一个动作，其余静默
丢失（2026-10-26 实测 78 条受影响）。
"""

from __future__ import annotations

import re

# 换行、或段首/「；、」之后的数字编号（1、 2. …）。
_STEP_SPLIT_RE = re.compile(
    r"(?:\A|(?<=[；;、]))(?=\d+[.、])|\r\n|[\r\n\u2028\u2029]")

_UI_KW = ("点击", "输入", "填写", "选择", "勾选", "打开", "进入", "查看", "验证",
          "提示", "页面", "上传", "下载", "导出", "刷新",
          # 2026-10-26 扩量：本平台真实动作（地图/轨迹类前端特有）
          "切换", "切Tab", "页签", "标签页", "双击", "右键", "悬浮", "悬停",
          "滚动", "拖动", "拖拽", "缩放", "放大", "缩小", "框选",
          "回放", "播放", "暂停", "倍速", "时间轴",
          "地图", "上图", "图层", "显隐", "热力", "测距", "测面", "定位", "轨迹")

# 纯后端/接口核对：没有页面动作时，这些词说明要人拿数据比，用例不该进 UI 套件。
_BACKEND_RE = re.compile(
    r"接口返回|响应报文|抓包|数据库|后台数据|落库|表结构|服务端下发|SQL|日志内容")
# 纯导出内容比对：脚本只能验「下载成功」，文件内逐行核对得靠人。
_EXPORT_CMP_RE = re.compile(
    r"(?:导出|下载)[^。；]{0,12}(?:文件|表格|excel|xlsx|csv)[^。；]{0,12}"
    r"(?:比对|核对|内容一致|逐行|校验内容)"
    r"|(?:比对|核对)[^。；]{0,12}(?:导出|下载)[^。；]{0,12}(?:文件|表格)")
# 「真在页面上动手」的词：用来区分「要人去核对」和「要点按钮」。
_PAGE_KW = ("点击", "输入", "填写", "选择", "勾选", "切换", "双击", "右键",
            "悬浮", "滚动", "拖动", "拖拽", "缩放", "框选", "回放", "播放",
            "暂停", "打开", "进入", "查看", "上传")
_BASE_REASON = "步骤不含 UI 操作关键词，偏后端/数据校验"
# 明确写了「人工看/人工比」的步骤：脚本无能为力，直接归人工执行，不占可执行数。
_MANUAL_RE = re.compile(r"人工观察|人工核对|人工比对|人工确认|人工检查|人工判断"
                        r"|目测|肉眼")

__all__ = ["split_steps", "is_automatable", "manual_reason", "STEP_SPLIT_RE"]


def split_steps(steps) -> list[str]:
    """把「测试步骤」切成单步列表：按换行或数字前缀（1、 2. …）切，剔除空串。

    步骤在单元格里常是「1、…；2、…」一整段（无换行）。数字前缀要求出现在段首
    或 ；/、之后：空格/标点后的数字多为数据（如「2026.01.01」），不能当编号切。
    """
    if not steps:
        return []
    chunks = [steps] if isinstance(steps, str) else [str(x) for x in steps]
    out: list[str] = []
    for chunk in chunks:
        out.extend(s.strip() for s in _STEP_SPLIT_RE.split(chunk.strip())
                   if s and s.strip())
    return out


def manual_reason(case: dict) -> str:
    """显式「人工观察/核对」步骤 → 返回原因（空串表示交给 is_automatable 判）。"""
    for step in split_steps(case.get("测试步骤", [])):
        if _MANUAL_RE.search(step):
            return f"含人工观察/核对步骤，归人工执行：{step[:40]}"
    return ""


def is_automatable(case: dict) -> tuple[bool, str]:
    """Decide whether a case can be turned into a browser test."""
    steps = split_steps(case.get("测试步骤", []))
    text = " ".join(str(s) for s in steps) + " " + str(case.get("用例标题", ""))
    if not steps or not str(steps).strip("[]'"):
        return False, "无测试步骤，无法生成脚本"
    page_action = any(k in text for k in _PAGE_KW)
    # 前缀保持稳定（下游按它分类），后缀说明到底为什么不可自动化。
    if not page_action and _EXPORT_CMP_RE.search(text):
        return False, _BASE_REASON + "；导出文件内容比对只能人工核对（脚本仅能验下载成功）"
    if not page_action and _BACKEND_RE.search(text):
        return False, _BASE_REASON + "；检测到接口/数据库类核对，属纯后端校验，需另做接口用例"
    if not any(k in text for k in _UI_KW):
        return False, _BASE_REASON
    return True, ""
