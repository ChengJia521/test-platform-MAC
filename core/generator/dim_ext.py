# -*- coding: utf-8 -*-
"""幂等（I）/ 依赖（D）两维补全器（2026-11-01）。

为什么单独补这两维：8 维里其余六维（正常/边界/类型/异常/权限/安全）都能从
PRD 的字段规格、校验规则、角色矩阵里**读**出来，只有这两维要靠「系统怎么挂」
的想象力——

    I 幂等   重复提交、连点、重复上传、刷新后重复累加
    D 依赖   上游超时、回调丢失、第三方不可用、消息重复消费

实测（2026-11-01 真实产物 88 条 vs 人工金标准 459 条）平台的 I 覆盖 18%
（人工 41%）、D 覆盖 2%（人工 5%），是八维里差距最大的两项。原因不是模型
不会写，而是 PRD 从头到尾没提，模型自然不会想到。

所以这一层是「按 PRD 的**存在性信号**触发」的追问器：
- 正文出现了【写操作按钮】→ 幂等是该问的（有没有防重复机制）
- 正文出现了外部系统词    → 依赖是该问的（它挂了会怎样）

三条纪律（与 field_matrix / matrix_ext 一致）：

1. **只按信号触发**：抽不到具体按钮名就不造 I 用例——「点击提交按钮」这种
   指代不明的步骤，执行的人找不到对象，等于没写。
2. **不替产品拍板**：防重复的提示文案、超时后的补偿时限、是否允许重试，
   PRD 没写一律 `【待确认】`；连「有没有补偿机制」都看不出来时，退化成
   `T-xx 待澄清` 占位，把问题抛给产品。
3. 步骤一律走 `core/ui/step_vocabulary` 白名单句式（`点击【X】`/`再次点击【X】`/
   `刷新页面`/`查看…`，一句一动作），否则平台自己补的用例反而把 G5 残留顶上去。
"""

from __future__ import annotations

import re

# 正文里的按钮候选。真实 PRD 的写法五花八门，只认【】会一条都抽不出来
# （实测某章节写的是「点击“确定”保存」「（二）保存按钮」「操作按钮区（新增、导入、导出）」，
# 一个【】都没有）。三种标记都收，最后靠 _WRITE_ACT 过滤，误判风险很低——
# 字段名不会叫「保存」「导入」。
_BTN = re.compile(r"【([^】\n]{1,20})】"
                  r"|[“\"]([^”\"\n]{1,20})[”\"]"
                  r"|「([^」\n]{1,20})」")
# 「X按钮」句式：把「保存按钮」「新增按钮」里的动作名捞出来。
_BTN_SUFFIX = re.compile(r"([\u4e00-\u9fa5]{2,8})(?:按钮|按钮处)")
# 「操作按钮区（新增、导入、导出）」这类顿号列举：只在明说是按钮区时才展开，
# 否则「（状态、编码）」这种字段枚举也会被当成按钮。
_BTN_GROUP = re.compile(r"(?:按钮区|操作区|工具栏|按钮栏|操作按钮区)"
                        r"[^（(]{0,12}[（(]([^）)]{2,60})[）)]")

# 写操作动作词：按钮名命中任意一个才算「提交类动作」，才值得问幂等。
# 顺序有意义——_pick 按这个词表顺序找，所以「保存」比「确定」优先，
# 用例标题里写成「点击【保存】」比「点击【确定】」清楚。
_WRITE_ACT = ("提交", "保存", "导入", "上传", "发布", "新增", "创建", "生成",
              "下单", "支付", "扣款", "同步", "启用", "停用", "确定")

# 外部依赖词：正文命中任意一个才问「它挂了会怎样」。全是通用技术词，
# 不含任何业务名词——具体系统名从正文的按钮/字段里取。
_DEP_WORDS = ("第三方", "外部系统", "上游", "下游", "回调", "推送", "对接",
              "接口", "短信", "邮件", "定时任务", "消息队列", "鉴权",
              "网关", "webhook", "Webhook", "MQ", "kafka")

# 「有补偿/重试机制」的证据词：没有这些就别造「最终一致」用例，
# 因为无法判断是「设计成最终一致」还是「就是个 bug」。
_RETRY_WORDS = ("重试", "补偿", "对账", "重推", "再次推送", "失败告警", "轮询")


def _case(title: str, module: str, menu: str, steps: list[str],
          expects: list[str], prio: str, note: str = "") -> dict:
    """与 field_matrix / matrix_ext 同构的用例骨架（列与格式完全一致）。"""
    return {
        "用例标题": title[:60],
        "前置条件": f"1. 已登录并进入「{module}」页。" if module else "1. 已登录。",
        "测试步骤": "\n".join(f"{i}、{s}" for i, s in enumerate(steps, 1)),
        "预期结果": "\n".join(f"{i}、{e}" for i, e in enumerate(expects, 1)),
        "优先级": prio,
        "备注": note,
        "页面菜单": menu or module,
        "模块": module,
        "测试结果": "",
        "截图": "",
    }


def _pending(question: str, module: str, menu: str, hint: str) -> dict:
    """待澄清占位：问题抛给产品，不猜答案。"""
    return _case(f"T-xx 待澄清：{hint}"[:60], module, menu,
                 [f"查看「{hint}」的规则与提示文案。"],
                 [f"需产品确认：{question}"], "P2",
                 note=f"待产品确认：{question}")


def _buttons(text: str) -> list[str]:
    """正文里的按钮候选（去重保序）：三种引号 + 「X按钮」 + 按钮区顿号列举。"""
    out: list[str] = []

    def _add(name: str) -> None:
        name = str(name or "").strip()
        if name and name not in out:
            out.append(name)

    for m in _BTN.finditer(text or ""):
        _add(next((g for g in m.groups() if g), ""))
    for m in _BTN_SUFFIX.finditer(text or ""):
        _add(m.group(1))
    for m in _BTN_GROUP.finditer(text or ""):
        for part in re.split(r"[、,，/]", m.group(1)):
            _add(part)
    return out


def _pick(names: list[str], words) -> str:
    """按**词表顺序**取第一个命中的名字（不是按出现顺序）。

    这样「保存」「导入」这类明确动词优先于「确定」这种通用词，
    标题里写「点击【保存】」比「点击【确定】」对执行的人更清楚。
    """
    for w in words:
        for n in names:
            if w in n:
                return n
    return ""


def _submit_button(text: str) -> str:
    """挑一个**真正会写数据**的按钮；导航类（返回/取消/重新上传）不算。

    2026-11-06 交付评审据此删掉 6 条：`_pick` 曾经只看「名字里有没有写动作词」，
    「重新上传」含「上传」就被当成提交按钮，于是三个同类章节各产出一条
    「连续两次点击【重新上传】→ 列表新增 1 条记录」。点那个按钮只是回到文件
    上传页并弹本地文件选择窗口，列表不新增任何东西——用例一执行就红，而且
    红的原因是用例本身写错了。
    """
    from core.generator.act_kind import is_nav

    return _pick([b for b in _buttons(text) if not is_nav(b)], _WRITE_ACT)


def idempotent_cases(text: str, module: str = "", menu: str = "",
                     plan: dict | None = None) -> list[dict]:
    """幂等（I）两条：连点只生效一次、刷新后不重复累加。

    抽不到具体写操作按钮就返回空——没有可点对象，用例写出来也执行不了。
    """
    btn = _submit_button(text)
    if not btn:
        return []
    act = next((w for w in _WRITE_ACT if w in btn), "提交")
    plan = plan or {}
    res = str(plan.get("result") or "结果")
    return [
        _case(f"【异常】幂等-连续两次点击【{btn}】只生效一次", module, menu,
              [f"点击【{btn}】。", f"再次点击【{btn}】。"],
              [f"{act}成功，{res}新增 1 条记录。",
               f"仍只有 1 条记录，未产生重复数据。"],
              "P1",
              note=f"重复{act}的拦截方式（按钮置灰/后端去重/允许重复）"
                   f"与提示文案以实测为准；本条只校验「不产生重复记录」"),
        _case(f"【异常】幂等-刷新后【{btn}】的结果不重复累加", module, menu,
              [f"点击【{btn}】。", "刷新页面。", "查看列表条数。"],
              [f"{act}成功，{res}新增 1 条记录。",
               f"页面重新加载，{res}仍展示刷新前的结果。",
               "条数与刷新前一致，未因刷新再次触发提交。"],
              "P1",
              note="刷新重放上一次提交是常见缺陷点；条数增加即判定为缺陷"),
    ]


def dependent_cases(text: str, module: str = "", menu: str = "",
                    plan: dict | None = None) -> list[dict]:
    """依赖（D）两条：外部系统不可用、回调丢失后的最终一致。

    正文没有任何外部依赖词就返回空——不凭空发明「第三方接口」。
    抽不到可点的触发按钮时，退化成待澄清占位而不是编一个按钮名。
    """
    dep = next((w for w in _DEP_WORDS if w in (text or "")), "")
    if not dep:
        return []
    plan = plan or {}
    res = str(plan.get("result") or "结果")
    btn = _submit_button(text)
    if not btn:
        return [_pending(f"该功能依赖「{dep}」，其不可用时的表现与提示文案未定义",
                         module, menu, f"{dep}异常时的表现")]

    out = [
        _case(f"【异常】依赖-{dep}不可用时操作被拦截且提示明确", module, menu,
              [f"点击【{btn}】。", "查看页面提示与数据状态。"],
              [f"页面出现失败或降级提示（提示文案以实测为准）。",
               f"本次{btn}未生效，{res}中的数据状态保持不变。"],
              "P1",
              note=f"「{dep}」不可用时的降级策略（拦截/排队/静默失败）以实测为准；"
                   f"本条只校验「不静默成功、数据状态不变」"),
    ]
    if not any(w in (text or "") for w in _RETRY_WORDS):
        # 连「重试/补偿/对账」都没提，就不能假定它是最终一致的。
        out.append(_pending(
            f"「{dep}」回调丢失或超时后，是否有重试/补偿/对账机制、"
            f"数据在多长时间内最终一致，PRD 均未写明",
            module, menu, f"{dep}回调丢失的补偿机制"))
    else:
        out.append(
            _case(f"【异常】依赖-{dep}回调延迟到达后数据不重复", module, menu,
                  # 措辞避开「返回」（它是动作词）与前置状语（会破坏
                  # REFRESH/VERIFY 的整句锚定，被判成「有动作没对象」）。
                  # 时序语义放到预期里表达，步骤只保留可执行动作。
                  [f"点击【{btn}】。", "刷新页面。", "查看该条数据。"],
                  [f"{btn}已受理，页面出现处理中提示（状态名称以实测为准）。",
                   "刷新后仍为处理中，不会因刷新而重复发起请求。",
                   "回调到达后状态更新为终态，且只更新一次、无重复记录。"],
                  "P1",
                  note=f"PRD 提到重试/补偿；回调延迟与重复回调的处理只校验"
                       f"「只更新一次、无重复记录」，状态名称以实测为准"))
    return out


def build(text: str, module: str = "", menu: str = "",
          plan: dict | None = None) -> list[dict]:
    """按信号产出 I/D 两维的补充用例（没信号就返回空列表）。"""
    return (idempotent_cases(text, module, menu, plan)
            + dependent_cases(text, module, menu, plan))
