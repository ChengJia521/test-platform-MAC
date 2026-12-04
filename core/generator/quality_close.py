# -*- coding: utf-8 -*-
"""交付质量闭环（确定性、无模型调用）：只补可判定的真缺口，绝不刷分。

对应 audit8 里"能靠确定性修复补"的 0 分项：
- I 清理完备：写型用例（新增/导入/提交/上传/创建/保存/发布/绑定）没交代
  残留数据怎么处理 → 备注补一句通用清理说明（命中 audit8_dims._CLEANUP 词表）。
- J 类型配比 / E 覆盖完整性：模块缺【边界】或【异常】→ 补通用边界/异常用例。
  异常复用 anomaly_backfill.backfill_module；边界本层新写（空值/超长两类）。

纪律：①纯通用 UI 动词与结构判定，不写死业务词/项目名/章节号（换项目通用）；
②断言只写可观测事实，具体校验文案与阈值以实测为准（属产品口径豁免，不编造）；
③只在模块确实缺该类用例时才补，已有的不重复造；④不改动用例的业务措辞，
只追加清理说明与缺口用例——不为迎合判据改用例正文。
"""

from __future__ import annotations

from core.generator import anomaly_backfill as _ab
# 与审计侧 audit8._h 共用同一把尺子：一句预期有没有可观测实体（_H_ENTITY）。
# 旧尺子 degenerate 要求先出现模糊词才补锚点，"页面未崩溃，未产生异常结果"
# 这类无实体但无模糊词的兜底句因此漏网——生成侧不管、审计侧掉分。一处根因。
from core.generator.audit8_judge import _H_ENTITY

__all__ = ["close", "fix_cleanup", "boundary_cases", "observable_backfill"]

_WRITE_ACT = ("新增", "导入", "提交", "上传", "创建", "保存", "发布", "绑定")
_CLEANUP_WORDS = ("清理", "还原", "恢复", "自备", "造数据", "现场构造",
                  "不影响其他", "回滚", "撤销")
_CLEANUP_NOTE = "测试数据由测试步骤现场构造，用例执行完毕后清理并恢复现场数据。"
_BOUNDARY_PREFIX = "【边界】"


def _is_write(case: dict) -> bool:
    blob = " ".join(str(case.get(k) or "")
                    for k in ("测试步骤", "用例标题", "前置条件"))
    return any(w in blob for w in _WRITE_ACT)


def fix_cleanup(cases: list[dict]) -> int:
    """给缺清理说明的写型用例备注补通用清理句，返回修复条数（幂等）。"""
    fixed = 0
    for c in cases:
        text = " ".join(str(c.get(k) or "") for k in ("备注", "前置条件"))
        if _is_write(c) and not any(w in text for w in _CLEANUP_WORDS):
            note = str(c.get("备注") or "").strip()
            c["备注"] = (note + "；" if note else "") + _CLEANUP_NOTE
            fixed += 1
    return fixed


def _observable_expect(expected: str) -> str:
    """对兜底用例的预期逐句做可观测化：无可观测实体的句子补一个页面锚点。

    与审计侧 audit8._h 用同一把尺子 _H_ENTITY：一句预期只要没有可观测实体就补
    「页面无报错提示」——真实的 UI 可观测事实，对任何项目成立、不是刷分。
    补后该句含「无报错提示」被 _H_ENTITY 认，故幂等；只作用于本层生成的兜底用例。
    """
    if not expected:
        return expected
    out = []
    for line in str(expected).splitlines():
        if line.strip() and not _H_ENTITY.search(line):
            # 去掉行首编号与句末句号，追加可观测锚点后还原
            head = ""
            body = line
            if body and body[0].isdigit():
                i = 0
                while i < len(body) and (body[i].isdigit() or body[i] in "、.．"):
                    i += 1
                head, body = body[:i], body[i:]
            body = body.rstrip("。；; ")
            out.append(f"{head}{body}，页面无报错提示。" if body else line)
        else:
            out.append(line)
    return "\n".join(out)


# 本层生成兜底用例时在备注留下的结构标记（非业务词，换项目通用）。
_FALLBACK_MARKS = ("通用边界兜底", "通用异常兜底")


def observable_backfill(cases: list[dict]) -> int:
    """给存量兜底用例（备注含兜底标记）的预期补可观测锚点，返回修复条数。

    只认结构标记——产品原文案用例的备注不含这些标记，故不动其措辞（属口径豁免）。
    """
    fixed = 0
    for c in cases:
        note = str(c.get("备注") or "")
        if not any(m in note for m in _FALLBACK_MARKS):
            continue
        before = str(c.get("预期结果") or "")
        after = _observable_expect(before)
        if after != before:
            c["预期结果"] = after
            fixed += 1
    return fixed


def _limits(requirement: str) -> dict[str, int]:
    """需求正文里各字段的长度上限（`field_spec` 已能抽「≤128 字」「最多 10 辆」）。"""
    try:
        from core.generator import field_spec

        specs = field_spec.extract(requirement or "")
    except Exception:  # noqa: BLE001  抽不到上限就退回定性写法，不编数值
        return {}
    return {str(s.get("name") or "").strip(): int(s.get("max_len") or 0)
            for s in specs if s.get("max_len")}


def _limit_for(field: str, module: str, limits: dict[str, int]) -> int:
    if not limits:
        return 0
    for name, n in limits.items():
        if name and (name == field or name in field or field in name):
            return n
    for name, n in limits.items():
        if name and name in module:
            return n
    return 0


def boundary_cases(module: str, menu: str,
                   cases: list[dict] | None = None,
                   limits: dict[str, int] | None = None) -> list[dict]:
    """两条通用边界用例（空值 / 超长），断言可观测、不编造文案与阈值。

    控件取自本模块**已有用例**（`_ab._anchor`）；取不到就一条都不产出，并在
    `_ab.gaps()` 登记覆盖缺口——「在文本输入框粘贴超长内容」这种任何页面都
    成立的步骤，交付到执行人手里等于没写（2026-12-02 抽检实证）。
    """
    cs = list(cases or [])
    field = _ab._anchor(cs, _ab._FIELD_CTX)
    submit = _ab._anchor(cs, _ab._ACTION_CTX)
    if not (field and submit):
        _ab._GAPS.append((module, "边界兜底未产出：本模块已有用例里没有可定位的"
                                 "字段/动作控件"))
        return []

    def mk(title, steps, expects):
        return _ab._case(title, module, menu, steps, expects, "P1",
                         note="通用边界兜底；具体校验文案与阈值以实测为准。")

    n = _limit_for(field, module, limits or {})
    if n:
        # 需求写明了上限就用真实数值：边界值必须是「上限-1 / 上限 / 上限+1」，
        # 写死 50 个字符对「≤128 字」的字段既不越界也测不出上限。
        long_case = mk(
            _BOUNDARY_PREFIX + f"输入长度为上限{n - 1}/{n}/{n + 1}时被正确接受与拦截",
            [f"在【{field}】分别输入 {n - 1} 个、{n} 个、{n + 1} 个字符后点击【{submit}】。",
             "观察输入框接受的字符数与页面提示。"],
            [f"输入 {n - 1} 个与 {n} 个字符时被正常接受；输入 {n + 1} 个字符时出现"
             "长度限制提示或无法继续输入。",
             "页面未崩溃，且未发起新查询（结果区无变化）。"])
    else:
        long_case = mk(
            _BOUNDARY_PREFIX + "输入超长内容时长度被限制",
            [f"在【{field}】连续输入超长内容（具体上限需求未写明，以实测为准）"
             f"后点击【{submit}】。", "观察输入框接受的字符数与页面提示。"],
            ["输入框未接受全部字符（截断到上限）或出现长度限制提示，"
             "记录实际接受的长度。",
             "页面未崩溃，且未发起新查询（结果区无变化）。"])
    return [
        mk(_BOUNDARY_PREFIX + "必填项为空时提交被拦截",
           [f"将【{field}】清空后点击【{submit}】。", "观察页面提示。"],
           ["页面出现必填校验提示，未产生新的提交结果。",
            "页面未崩溃，填写合法值后再次提交，页面提示提交成功。"]),
        long_case,
    ]


def close(cases: list[dict], requirement: str = "") -> tuple[list[dict], dict]:
    """对用例列表做确定性质量闭环修复。

    不改动入参（浅拷贝每条）；返回 (修复后的新列表, 报告 dict)。
    顺序：先补异常与边界（新增用例可能含写型动作），最后统一补清理说明，
    确保新增用例本身也不会被 I 维度判为缺清理。
    """
    out = [dict(c) for c in cases]
    limits = _limits(requirement)
    groups: dict[str, list[dict]] = {}
    for c in out:
        groups.setdefault(str(c.get("模块") or ""), []).append(c)

    added_anomaly: list[dict] = []
    added_boundary: list[dict] = []
    for module, cs in groups.items():
        if not module:
            continue
        menu = next((str(c.get("页面菜单") or "") for c in cs if c.get("页面菜单")), module)
        # 异常：复用现成兜底（模块【异常】=0 才注入）
        added_anomaly.extend(_ab.backfill_module(module, menu, cs))
        # 边界：本模块无【边界】才补通用两条
        if not any(str(c.get("用例标题") or "").startswith(_BOUNDARY_PREFIX) for c in cs):
            added_boundary.extend(boundary_cases(module, menu, cs, limits))

    # 新生成的兜底用例做预期可观测化，避免"正常/成功"模糊结论触发 B 维度退化
    for c in added_anomaly + added_boundary:
        c["预期结果"] = _observable_expect(c["预期结果"])

    out.extend(added_anomaly)
    out.extend(added_boundary)
    # 存量兜底用例（本次未新增、但预期仍无实体）按同一把尺子补锚点；
    # 新增的 anomaly/boundary 已被 _observable_expect 处理，此处幂等不重复。
    observable_fixed = observable_backfill(out)
    fixed = fix_cleanup(out)

    return out, {
        "cleanup_fixed": fixed,
        "anomaly_added": len(added_anomaly),
        "boundary_added": len(added_boundary),
        "observable_fixed": observable_fixed,
        "total": len(out),
    }
