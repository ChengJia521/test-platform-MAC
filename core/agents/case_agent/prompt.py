"""Agent 的系统提示词装配。

生成规则来自 requirement-test-workbench（总控第 7/8/9 条：前置条件只留业务状态、
一条只验证一个测试点、步骤贴近真实业务路径）；
输出格式来自 testcase-standard（固定 10 列、其中 9 列由模型产出、一模块一 sheet、P0/P1/P2）。
覆盖要求是硬约束，不得为省 token 砍掉正常/异常/边界任何一类。

结构（2026-11-01 拆分 + 瘦身）：
- 正文各节 → `prompt_sections`（纯文本，无逻辑）；装配顺序 → `prompt_order`；
- 设计方法选择（3.2）→ `prompt_methods`（技能包方法论收敛进代码，不再依赖外部 skill）；
- 本文件只负责句式示例表的项目化替换 + 按需注入「双文档模式 / 单条补生成」两节。

瘦身口径：常规单文档生成不再携带那两节（约 540 字符），只在输入命中标记时注入。
规则一条没删——`SYSTEM_PROMPT_FULL` 仍是全量正文，单测逐条钉住每个口径锚点。

2026-10-28 增补（V3.2 精华落地）：
- 8 维覆盖矩阵与优先级判定（P0 八维 / P1 四维 / P2 两维）；
- 单步可映射：UI 走 step_vocabulary 白名单句式，API 走「前置/步骤/预期」三段结构；
- 交付门禁：编号、P0 主路径、待澄清汇总、UI 子集筛选，全部由代码判定，
  prompt 只负责让模型第一遍就写对。
"""

from __future__ import annotations

from core.agents.case_agent import prompt_order as _po
from core.agents.case_agent import prompt_sections as _ps

# 提示词里「本页实测文案」一节的字符上限：只放最可能被用到的几条，
# 多了会挤掉规则本身的注意力（工具 `page_texts` 负责按关键词查全量）。
MAX_FACTS = 520

# G5 白名单句式示例（默认域）。项目可在 config/vocab_steps.json 用
# {"examples": [{family, pattern, example}]} 整体替换成自己的业务话术。
_EXAMPLES_DEFAULT = (
    ("导航", "打开/进入/访问 + 对象", "进入「车辆查询」页面"),
    ("点击", "点击 + 【按钮】/「菜单」", "点击【查询】"),
    ("页签", "切换至 + 对象 + table/页签", "切换至「历史轨迹」table标签"),
    ("输入", "输入 + 「字段」+「值」", "输入「车牌号」「云F07017D」"),
    ("输入", "在 +「字段」+ 输入框输入 +「值」", "在「备注」输入框输入「abc」"),
    ("选择", "选择 + 「字段」+ 为 + 值", "选择「车牌颜色」为蓝色"),
    ("勾选", "勾选/取消勾选 + 对象", "勾选「云F07017D」"),
    ("上传", "上传 + 文件", "上传「批量实时位置查询模板」"),
    ("下载/导出", "下载/导出 + 对象", "导出「实时定位信息」"),
    ("设置", "设置/改为 + 「字段」+ 为 + 值", "设置「停车时长阈值」为 10"),
    ("清空/刷新/返回", "清空 + 对象 / 刷新页面 / 返回 + 目标", "清空「车牌号」"),
    ("查看（只产生断言）", "查看 + 对象 + 的取值", "查看「停车时长阈值（分钟）」的取值"),
)


def examples_table(project: str = "") -> str:
    """渲染句式示例表；项目配置不合规/为空时回落默认域。"""
    rows = list(_EXAMPLES_DEFAULT)
    try:
        from core import project_config as _pc
        from core import registry_schema as _rs
        ov = _pc.load(project, "vocab_steps.json", None, cache=False) or {}
        if not _rs.validate_vocab("steps", ov):
            custom = [(str(e.get("family", "")), str(e.get("pattern", "")),
                       str(e.get("example", "")))
                      for e in ov.get("examples") or []
                      if isinstance(e, dict)
                      and all(str(e.get(k) or "").strip()
                              for k in ("family", "pattern", "example"))]
            if custom:
                rows = custom
    except Exception:                          # noqa: BLE001
        pass
    return "| 动作族 | 句式 | 例 |\n|---|---|---|\n" + "\n".join(
        f"| {a} | {b} | {c} |" for a, b, c in rows)


def _page_facts_block(project: str) -> str:
    """把探针采到的「页面实测文案」压成一小段，附在系统提示词末尾。

    为什么不只靠 `page_texts` 工具：主模型超时会切到降级链，那条链是**单轮直出、
    不调任何工具**，工具里的证据就全丢了。真机 2026-11-03 实证：主模型第 5 轮
    504 之后，20/39 条又退回【待确认】，而证据库里明明躺着「请输入××」这类原文。
    所以关键事实要进提示词，工具只作为「还能查更多」的补充。

    体积：只取前 `MAX_FACTS` 字符；没有探针数据的项目返回空串，一个字不加。
    """
    proj = str(project or "").strip()
    if not proj:
        return ""
    try:
        from core.generator import page_texts as _pt
        out = _pt.summary(proj)
    except Exception:                          # noqa: BLE001  探针数据坏了不能挡生成
        return ""
    if not out.get("ok"):
        return ""
    text = out["text"]
    if len(text) > MAX_FACTS:
        text = text[:MAX_FACTS] + "…"
    return ("\n\n## 十四、本页实测文案（探针在页面上实际触发后采到）\n"
            + text
            + "\n上面对应场景的预期**照抄引号里的原文**，不要再写【待确认】；"
            "没列到的才按需求原文写、需求也没写才标【待确认】。")


def _render(body: str, project: str) -> str:
    return (_ps.HEADER + "\n" + body).replace("__EXAMPLES_TABLE__",
                                             examples_table(project))


# 常规生成（单文档）用的系统提示词；也是「不传 requirement」时的默认值。
SYSTEM_PROMPT = _render(_po.BODY, "")

# 全量正文（含双文档模式、单条补生成两节）：交付核对与单测锚点用。
SYSTEM_PROMPT_FULL = _render(_po.body(dual=True, single=True), "")


def needs_dual_doc(requirement: str) -> bool:
    """输入里有没有「基线 + 本次变更」的双文档标记。"""
    text = requirement or ""
    return any(k in text for k in _po.DUAL_DOC_TRIGGERS)


def needs_single_mode(requirement: str) -> bool:
    """输入是不是「单条补生成」（人工打回后的定点重写）。"""
    text = requirement or ""
    return any(k in text for k in _po.SINGLE_TRIGGERS)


def build_system_prompt(project: str = "", requirement: str = "") -> str:
    """按项目域渲染系统提示词。

    project：换成该项目的句式示例表，其余逐字不变。
    requirement：给了才按需注入「双文档模式 / 单条补生成」两节——
    常规需求不命中，提示词更短更聚焦；给了标记就补齐规则，不靠调用方记忆。
    不传 requirement 时与 `SYSTEM_PROMPT` 完全一致（老调用点行为不变）。
    """
    if not requirement:
        if not project:
            return SYSTEM_PROMPT
        return _render(_po.BODY, project) + _page_facts_block(project)
    body = _po.body(dual=needs_dual_doc(requirement),
                    single=needs_single_mode(requirement))
    return _render(body, project) + _page_facts_block(project)
