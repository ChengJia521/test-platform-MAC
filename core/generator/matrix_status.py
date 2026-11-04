# -*- coding: utf-8 -*-
"""矩阵扩展·状态流转（从 matrix_ext 拆出，单文件 ≤300 行红线）。

有状态枚举对（启用/停用 这类通用成对写法）时补三条：往返、非法跳转、待澄清。
拆出来的理由不是长度，而是判定口径变了：**必须同句共现 + 绑定字段**才能产。
放在 matrix_ext 里和查询组合/跨字段混在一处时，很容易又滑回「整段提到就算」。

## 三条纪律（与 matrix_ext 一致）

1. 只按 PRD 明文的信号触发，宁可不报也不凭空发明状态机；
2. 不替产品拍板：状态机路径、提示文案、是否允许往返 → 待澄清；
3. 全通用词表，不含项目名与业务名词。
"""

from __future__ import annotations

import re

from core.generator.act_kind import is_write
from core.generator.case_skeleton import case as _case, pending as _pending

__all__ = ["status_flow_cases"]

# 状态枚举的常见中文成对写法；命中任意一对才认为该段在讲状态流转。
_STATUS_PAIRS = (("启用", "停用"), ("开启", "关闭"), ("上架", "下架"),
                 ("有效", "无效"), ("激活", "冻结"), ("锁定", "解锁"))

# 同句判据：句/行内同时出现才算在讲这对状态。按整段判会把「达成 N 个后
# 开启某展示」和另一行的「关闭某面板」拼成同一字段的状态机
# （2026-11-04 真机 UI-024/025/026 实证）。
_SENT_SPLIT = re.compile(r"[\n。；;！!？?]")
# 证据句里的字段标签：「状态：可选启用/停用」→「状态」。
_LABEL = re.compile(r"^\s*([^\s：:，,。]{1,10})\s*[：:]")


def _pair_evidence(text: str, on: str, off: str) -> str:
    """返回同时含 on 与 off 的那一句（没有就返回空串）。"""
    for seg in _SENT_SPLIT.split(str(text or "")):
        if on in seg and off in seg:
            return seg.strip()
    return ""


def _label_of(evidence: str) -> str:
    """证据句开头的字段标签（冒号前那一小段），取不到返回空串。"""
    m = _LABEL.match(str(evidence or ""))
    return m.group(1).strip() if m else ""


def _status_is_editable(text: str, field: str) -> bool:
    """状态字段是不是**录入项**而不是筛选条件。

    判据：正文列了「查询条件：…」，而状态字段名不在那串里——说明它只能在
    表单里编辑，状态流转用例成立。没有这句清单就没证据，不产出（宁可少报）。
    """
    body = str(text or "")
    name = str(field or "").strip()
    if not name:
        return False
    m = re.search(r"(?:查询条件|筛选条件|过滤条件|检索条件)[：:]\s*([^\n。；]{2,60})", body)
    return bool(m) and name not in m.group(1)


def status_flow_cases(text: str, specs: list[dict], module: str,
                      menu: str, plan: dict | None = None) -> list[dict]:
    """有状态枚举对（启用/停用…）时补往返与非法跳转两条 + 一条待澄清。"""
    plan = plan or {}
    act = str(plan.get("action") or "查询")
    res = str(plan.get("result") or "结果")

    def _emit(*a, **kw):
        kw.setdefault("act", act)
        kw.setdefault("res", res)
        return _case(*a, **kw)

    pair, evidence = None, ""
    for on_w, off_w in _STATUS_PAIRS:
        ev = _pair_evidence(text, on_w, off_w)
        if ev:
            pair, evidence = (on_w, off_w), ev
            break
    if not pair:
        return []
    on, off = pair
    # 字段来自三处，越靠前越硬：规格表枚举 > 证据句的标签（「状态：…」）。
    field = next((str(sp.get("name") or "") for sp in specs or []
                  if on in " ".join(map(str, sp.get("enum") or []))
                  or off in " ".join(map(str, sp.get("enum") or []))), "")
    field = field or _label_of(evidence)
    # 状态流转要成立，必须满足其一：①该句直接写了可点入口（【启用】【停用】）；
    # ②绑定了字段，且（本段有写操作 或 该字段不在查询条件清单里 = 录入项）。
    # 只按「整段提到这两个词」判，就会在纯查询页产出改不了的状态变更用例。
    has_button = f"【{on}】" in evidence or f"【{off}】" in evidence
    if not (has_button or (field and (is_write(act)
                                      or _status_is_editable(text, field)))):
        return []
    target = f"「{field}」" if field else "该条记录"
    return [
        _emit(f"【边界】状态流转-{off}后可再次{on}（往返）", module, menu,
              [f"设置{target}为「{on}」。", f"设置{target}为「{off}」。",
               f"设置{target}为「{on}」。"],
              [f"状态变更为「{on}」，列表中该记录状态同步更新。",
               f"状态变更为「{off}」，列表中该记录状态同步更新。",
               f"可以重新{on}，状态回到「{on}」，往返不丢配置。"],
              "P1", note=f"口径待澄清：{on}/{off}往返是否允许、是否需要二次确认"),
        _emit("【异常】状态流转-非法状态跳转被拦截", module, menu,
              [f"设置{target}为「{off}」。",
               f"设置{target}为 PRD 未定义的取值（如「待审核」）。"],
              [f"非法取值被拒绝：状态保持「{off}」不变。",
               "页面给出校验提示，不出现既非" + on + "也非" + off + "的中间态。"],
              "P1", note="口径待澄清：状态机允许的流转路径与非法流转的提示文案"),
        _pending(field or "状态字段",
                 f"「{field or '状态'}」的{on}/{off}是否可任意往返、是否允许跳过中间态，"
                 "PRD 未写明状态机与提示文案，请补充。", module, menu,
                 f"{field or '状态字段'}状态机未定义"),
    ]
