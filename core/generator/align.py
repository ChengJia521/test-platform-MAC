# -*- coding: utf-8 -*-
"""需求对齐结论（align）：生成前与产品/测试确认的范围约束，注入首轮指令。

为什么要有这一层：`case_prompt.build_prompt` 早留着 grill 插座（范围/核心/通过
标准），但全仓没有任何调用方喂数据——插座是死的。模型自己猜测试边界正是覆盖率
不足的常见根因（同 case_prompt 注释），边界该由人定一次、常驻生效，而不是每轮
生成靠模型即兴。工作电脑合入的「追问闭环」管的是**生成后**缺什么口径（问产品）；
这一层管的是**生成前**已定的口径（喂生成），两头都走 `pending_questions.json`
之外的独立小文件，互不掺混。

通用性：字段是「范围 / 核心 / 通过标准 / 补充约束」四类，任何项目都有；
模块不含任何业务词，示例措辞用「模块甲」这类占位。

落盘位置：`data/projects/<项目>/config/align.json`（与 env_profile.json 同级同
惯例）。没填就返回空串、提示词逐字不变——与 lesson/facts 同一条缓存纪律。
"""

from __future__ import annotations

import json
import os

NAME = "align.json"

__all__ = ["load", "facts", "summary", "generate_outline"]

# 首轮注入的固定标签：措辞与 case_prompt.build_prompt(grill=) 逐字一致，
# 两条链（主 Agent / 直连兜底）产出的约束段必须完全相同。
_FIELDS = (("g_scope", "本次测试范围"),
           ("g_core", "核心模块（这些出问题即判定不通过）"),
           ("g_criteria", "通过标准"),
           ("g_extra", "其他约束与关注点"))


def load(project: str) -> dict:
    """读对齐结论；没有/坏文件一律 {}（可选增强，不许挡主流程）。"""
    try:
        from core import project_config as _pc
        p = _pc.path(project, NAME)
    except Exception:                        # noqa: BLE001
        return {}
    if not p or not os.path.isfile(p):
        return {}
    try:
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:                        # noqa: BLE001
        return {}
    return data if isinstance(data, dict) else {}


def save(project: str, data: dict) -> str:
    """落盘到项目 config/（原子写）。调用方负责只传四个已知键。"""
    from core import project_config as _pc
    d = _pc.config_dir(project)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, NAME)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({k: str(data.get(k) or "").strip() for k, _ in _FIELDS},
                  fh, ensure_ascii=False, indent=1)
    os.replace(tmp, p)
    return p


def facts(project: str) -> str:
    """注入段；未填任何一项返回空串（提示词逐字不变，护住缓存）。"""
    d = load(project)
    lines = [f"- {label}：{str(d.get(key) or '').strip()}"
             for key, label in _FIELDS if str(d.get(key) or "").strip()]
    if not lines:
        return ""
    return ("## 需求对齐结论（已与用户确认，必须遵守）\n"
            + "\n".join(lines))


def summary(project: str) -> str:
    """一句话状态，给日志与页面用。直接数已填字段——facts() 为空串时
    splitlines 是 []，旧写法会算出 -1 项。"""
    d = load(project)
    n = sum(1 for k, _ in _FIELDS if str(d.get(k) or "").strip())
    return f"已确认 {n} 项对齐口径" if n else "未做需求对齐（按 PRD 原文生成）"


# 对齐提纲模板：把 workbench 评审清单的六类问题改写成「要你填的口径」，
# 纯结构、无业务词；哪些类值得出现按 PRD 信号词裁（复用 dim_questions 的信号
# 思路），PRD 已写明的项标「PRD 已给，确认即可」。
_GROUPS = (
    ("范围", "本次测哪些模块、明确不测哪些（不写=模型自己猜边界）", ()),
    ("核心", "哪些模块出问题直接判不通过（用来定 P0 归属）", ()),
    ("角色与权限", "涉及哪些角色、各自能看到/操作什么",
     ("权限", "角色", "鉴权", "授权", "越权", "未登录", "登录态")),
    ("规则与校验", "必填、取值范围、唯一性、状态流转的关键口径",
     ("必填", "校验", "状态", "启用", "禁用", "唯一")),
    ("异常与边界", "接口失败、数据异常、超限时的预期表现",
     ("异常", "失败", "超时", "错误", "提示")),
    ("通过标准", "怎样算测过（可判定的验收现象，不是「功能正常」）", ()),
)


def generate_outline(prd_text: str) -> str:
    """从 PRD 生成对齐提纲（markdown，直接当表单默认值）。

    只做「按结构挑该问哪几类 + PRD 里找到相关原句当线索」，不判断对错、
    不生成用例——结论由人填，平台只负责把问题摆到生成之前。
    """
    low = str(prd_text or "").lower()
    out = ["# 需求对齐提纲（生成前确认，填完保存到项目）", ""]
    for title, ask, signals in _GROUPS:
        if signals and not any(w.lower() in low for w in signals):
            continue          # PRD 没这类信号就不占你的填写时间
        hints = []
        for w in signals:
            i = low.find(w.lower())
            if i >= 0:
                seg = str(prd_text)[i:i + 60].split("\n")[0].strip()
                if seg and seg not in hints:
                    hints.append(seg)
            if len(hints) >= 2:
                break
        block = [f"## {title}", f"问：{ask}"]
        if hints:
            block.append("PRD 相关原文（确认是否就是这个口径）："
                         + "；".join(hints))
        block.append("答：")
        out.append("\n".join(block) + "\n")
    return "\n".join(out)
