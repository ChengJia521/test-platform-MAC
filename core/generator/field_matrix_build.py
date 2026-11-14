# -*- coding: utf-8 -*-
"""逐字段展开校验用例（从 field_matrix 拆出，2026-11-03）。

为什么拆：field_matrix 原本 325 行，超过平台 300 行红线。这个文件只做
「一个字段的规格 → 若干条用例」这一件事，不碰章节切分与模块匹配（那两件
仍在 field_matrix），拆开后两边都能各自演进。

口径要点：
- 动作按钮名与结果区措辞由 `action_plan` 从**本段原文**推导（act/res 参数），
  不写死「保存」——查表页面点不到保存按钮，写死它会产出点不动按钮的假用例
  （2026-11-03 真机评估：某项目 8 个章节里「保存」出现 0 次，15/50 条
  用例因此点了不存在的【保存】）。
- 预期只写**可判定**的部分（被拒绝 / 不接受 / 不写入 / 无刷新）；提示文案这类
  执行时才看得见的东西不进预期，写进备注「以实测为准」——预期里挂【待确认】
  等于把一条能执行的用例变成一道问答题。真正缺业务口径的（上限、联动规则）
  才用 `_pending` 出独立占位行。
- 读操作（查询）与写操作（保存/导入）的「没生效」不是同一句话：统一走
  `act_kind.no_effect / accepted`，不再出现「查询成功，新增一条记录」。
"""

from __future__ import annotations

from core.generator.act_kind import accepted, is_read, no_effect
from core.generator.case_skeleton import case as _case, pending as _pending

__all__ = ["build_cases"]


def build_cases(specs: list[dict], module: str = "", menu: str = "",
                t_start: int = 1,
                plan: dict | None = None) -> tuple[list[dict], int]:
    """逐字段展开校验用例；返回 (用例列表, 下一个可用 T 号)。

    plan 是本段原文的 `action_plan` 结果（动作名 + 结果区措辞）。
    """
    plan = plan or {}
    act = str(plan.get("action") or "查询")
    res = str(plan.get("result") or "结果")
    out: list[dict] = []
    # 标题动词跟着 act 走：查询页写「可保存」是评审那句「作者没打开过页面」
    # 的另一半（2026-11-15 实测：「恰好100字符时可保存」的步骤是点击【查询】）。
    ok_word = "可通过校验" if is_read(act) else "可保存"

    def _emit(*a, **kw):
        kw.setdefault("act", act)
        kw.setdefault("res", res)
        return _case(*a, **kw)

    for sp in specs:
        name, cats = sp["name"], sp["cats"]
        pre = f"「{name}」"
        if "required" in cats:
            out.append(_emit(
                f"【异常】{name}-为空时提交被拦截", module, menu,
                [f"清空{pre}。", f"点击【{act}】。"],
                [f"{pre}被清空，其余条件保持原值。",
                 f"{pre}出现必填校验提示；" + no_effect(act, res)],
                "P0", note="必填校验的提示文案与标红样式以页面实测为准"))
        n, lo = sp["max_len"], sp["min_len"]
        if n and lo:
            # 区间写法（PRD 明文给了上下限）→ 双向边界：恰好/越界各两条。
            # 标题里的「超上限」「低于下限」是给人工和报告看的措辞，
            # 一眼能分出这条测的是哪一侧，别只从数字里猜。
            out.append(_emit(
                f"【边界】{name}-恰好{n}字符时{ok_word}", module, menu,
                [f"在{pre}输入框输入 {n} 个字符。", f"点击【{act}】。"],
                [f"输入框完整保留 {n} 个字符（末位字符不丢失）。", accepted(act, res)],
                "P2"))
            out.append(_emit(
                f"【边界】{name}-超过上限（{n + 1}字符）时被拦截", module, menu,
                [f"在{pre}输入框输入 {n + 1} 个字符。", f"点击【{act}】。"],
                [f"{n + 1} 个字符被拒绝：该长度无法提交。",
                 no_effect(act, res)], "P2",
                note=f"超过 {n} 字符的拦截位置（录入时/提交时）与提示文案以实测为准"))
            # 下限为 1 时「少一个字符」就是空值，已被必填用例覆盖，不再重复造。
            if lo >= 2:
                out.append(_emit(
                    f"【边界】{name}-恰好{lo}字符时{ok_word}", module, menu,
                    [f"在{pre}输入框输入 {lo} 个字符。", f"点击【{act}】。"],
                    [f"输入框完整保留 {lo} 个字符（末位字符不丢失）。", accepted(act, res)],
                    "P2"))
                out.append(_emit(
                    f"【边界】{name}-低于下限（{lo - 1}字符）时被拦截", module, menu,
                    [f"在{pre}输入框输入 {lo - 1} 个字符。", f"点击【{act}】。"],
                    [f"{lo - 1} 个字符被拒绝：低于下限的长度无法提交。", no_effect(act, res)], "P2",
                    note=f"少于 {lo} 字符的拦截位置与提示文案以实测为准"))
        elif n:
            out.append(_emit(
                f"【边界】{name}-恰好{n}字符时{ok_word}", module, menu,
                [f"在{pre}输入框输入 {n} 个字符。", f"点击【{act}】。"],
                [f"输入框完整保留 {n} 个字符（末位字符不丢失）。", accepted(act, res)],
                "P2"))
            out.append(_emit(
                f"【边界】{name}-超过{n}字符时被拦截", module, menu,
                [f"在{pre}输入框输入 {n + 1} 个字符。", f"点击【{act}】。"],
                [f"{n + 1} 个字符被拒绝：该长度无法提交。",
                 no_effect(act, res)], "P2",
                note=f"超过 {n} 字符的拦截位置（录入时/提交时）与提示文案以实测为准"))
        elif "min_len" in cats:
            # 只给了下限：下限边界照出（PRD 明文写了 N），上限 PRD 没写 →
            # 仍然只出待澄清占位，绝不替产品拍一个上限。
            if lo >= 2:
                out.append(_emit(
                    f"【边界】{name}-低于下限（{lo - 1}字符）时被拦截", module, menu,
                    [f"在{pre}输入框输入 {lo - 1} 个字符。", f"点击【{act}】。"],
                    [f"{lo - 1} 个字符被拒绝：低于下限的长度无法提交。", no_effect(act, res)], "P2",
                    note=f"少于 {lo} 字符的拦截位置与提示文案以实测为准"))
            out.append(_pending(
                name, f"「{name}」只给了长度下限（{sp['min_len']} 字符），"
                      "是否还有长度上限？超上限如何提示？", module, menu,
                f"{name}长度上限未定义"))
        if "nonneg" in cats:
            out.append(_emit(
                f"【异常】{name}-输入负数时被拦截", module, menu,
                [f"在{pre}输入框输入「-1」。", f"点击【{act}】。"],
                ["输入「-1」被拒绝：无法作为有效值提交。", no_effect(act, res)], "P1",
                note="负数校验的提示文案以实测为准"))
            out.append(_emit(
                f"【异常】{name}-输入非数字字符时被拦截", module, menu,
                [f"在{pre}输入框输入「abc」。", f"点击【{act}】。"],
                ["输入「abc」被拒绝：无法作为有效数值提交。", no_effect(act, res)], "P1",
                note="非数字字符校验的提示文案以实测为准"))
        if "alnum" in cats:
            out.append(_emit(
                f"【异常】{name}-含特殊字符时被拦截", module, menu,
                [f"在{pre}输入框输入含特殊字符的值（如「A-1#」）。", f"点击【{act}】。"],
                ["含特殊字符的取值被拒绝：无法提交。",
                 no_effect(act, res)], "P1",
                note="特殊字符校验的提示文案以实测为准"))
        if "date" in cats:
            out.append(_emit(
                f"【异常】{name}-非 YYYY-MM-DD 格式被拦截", module, menu,
                [f"在{pre}输入框输入「2026/13/45」。", f"点击【{act}】。"],
                ["非法日期「2026/13/45」被拒绝：无法提交。",
                 no_effect(act, res)], "P1",
                note="非法日期与错误格式的提示文案以实测为准"))
        if "enum" in cats:
            vals = "/".join(sp["enum"][:6])
            out.append(_emit(
                f"【异常】{name}-表单录入越界值被拦截", module, menu,
                [f"设置{pre}为「其他」。", f"点击【{act}】。"],
                [f"下拉只允许选择：{vals}，无法录入越界值。", no_effect(act, res)],
                "P1", note="本条只验证界面录入路径；越界值能否绕过界面直接写入需接口层单独验证"))
            out.append(_emit(
                f"【异常】{name}-导入越界值被拦截", module, menu,
                [f"上传「{name}越界值模板」。", "点击【导入】。"],
                ["该行导入失败并计入错误行（失败原因以页面实测为准）。",
                 "其余合法行不受影响。"], "P1",
                note="导入错误行的提示文案以实测为准"))
        if "unique" in cats:
            out.append(_emit(
                f"【异常】{name}-与已有记录重复时被拦截", module, menu,
                [f"在{pre}输入框中输入已存在的值。", f"点击【{act}】。"],
                [f"{pre}出现重复校验提示（文案以实测为准）。", no_effect(act, res)], "P0",
                note="重复校验的提示文案以实测为准"))
            out.append(_emit(
                f"【异常】{name}-编辑时改为已有值被拦截", module, menu,
                [f"设置{pre}为另一条记录已有的值。", f"点击【{act}】。"],
                ["编辑改重被拒绝（重复校验是否排除自身以实测为准）。", "原记录内容保持不变。"], "P0",
                note="编辑改重的重复校验口径（是否排除自身）以页面实测为准"))
        if sp.get("vague"):
            out.append(_pending(
                name, f"「{name}」PRD 提到需要校验但未写明口径"
                      "（允许的取值、边界、提示文案），请补充。", module, menu,
                f"{name}校验口径未定义"))
    t_no = t_start + sum(1 for c in out if c["用例标题"].startswith("T-xx"))
    return out, t_no
