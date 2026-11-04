"""A/D/S/I 维度缺口的「标准追问清单」（2026-11-01）。

为什么不补用例而是补问题
--------------------------------
PRD 没写权限规则、没写上游依赖、没写幂等口径时，平台**不臆造**——按这些
口径编出来的用例评审时站不住，反而要一条条撤。但这批用例拿去评审，产品
第一句就问「权限和依赖怎么没覆盖」。缺的不是用例，是 PRD 的口径。

所以这一层不生成用例，把「缺失」转成「已提出的问题」，附进待澄清清单：
评审核对的是「产品是否回答了这些口径」，而不是「平台为什么漏测」。

只问四维
--------------------------------
N/B/T/E 缺了是平台自己的责任（门禁 G3 会硬拦），甩给产品是推责。
A 权限 / D 依赖 / I 幂等 / S 安全 这四类必须由产品给口径，才值得追问。

按维度聚合而不是按模块
--------------------------------
同一维度（比如权限）在 5 个模块都缺，问 5 遍会让清单长到没人看。这里合成
一条，附模块清单——权限角色体系通常是全局口径，产品答一次就能覆盖多模块。
反过来某个模块确实特殊时，回答里点名即可，不影响用例落地。
"""

from __future__ import annotations

# 追问的四个维度。顺序即清单展示顺序：权限最常被问，幂等最常被漏。
ASK_DIMS = ("A", "D", "I", "S")

KIND = "维度缺口"

# PRD 里出现过该类信号词 → 措辞从「PRD 未描述」改为「PRD 提了但没给口径」。
# 后者对产品更有指向性：他知道自己写过，只是当时没写全。
_SIGNALS = {
    "A": ("权限", "角色", "鉴权", "授权", "越权", "未登录", "登录态", "会话过期"),
    "D": ("第三方", "外部系统", "外部接口", "上游", "下游", "回调", "消息队列",
          "定时同步", "依赖"),
    "I": ("幂等", "重复提交", "重复点击", "连续点击", "防重", "多次提交",
          "二次提交", "重复导入"),
    "S": ("安全", "加密", "脱敏", "注入", "敏感", "明文", "篡改", "xss", "csrf"),
}

# 每个维度两套措辞：{mods} 是模块清单占位。
_TPL = {
    "A": (
        "PRD 提到权限/角色相关要求，但{mods}没有任何权限场景。请确认："
        "无权限角色访问这些功能时的入口表现（隐藏/置灰/可点后报错）、"
        "提示文案，以及是否存在数据级权限（仅本人/仅本部门可见）。",
        "PRD 未描述权限控制。{mods}是否需要按角色限制访问？如需，"
        "请给出角色清单与无权限时的表现（入口隐藏/按钮置灰/提示文案）。",
    ),
    "D": (
        "PRD 提到外部系统或接口依赖，但{mods}没有依赖异常场景。请确认："
        "依赖调用超时/返回异常/回调丢失时，用户可见的表现与提示文案，"
        "以及是否允许降级或重试。",
        "PRD 未描述上游依赖。{mods}是否调用外部系统或上游服务？如需，"
        "请给出依赖不可用时的表现（阻断并提示/降级展示/后台重试）。",
    ),
    "I": (
        "PRD 提到防重复要求，但{mods}没有幂等场景。请确认：重复触发的判定"
        "窗口与结果（拒绝并提示/覆盖旧结果/生成多份），以及提示文案。",
        "{mods}存在新增记录或产生结果的操作，但 PRD 未说明重复触发的预期。"
        "请确认：用户连续点击、重复发起同一请求、重复导入同一份数据时，"
        "系统应拒绝并提示、覆盖旧结果，还是生成多份？",
    ),
    "S": (
        "PRD 提到安全要求，但{mods}没有对应校验场景。请确认：输入的安全校验"
        "范围（脚本注入/超长串/特殊字符）与提示文案；展示字段是否需要脱敏"
        "（手机号/证件号/金额）。",
        "PRD 未描述安全校验。{mods}的输入字段是否需要防脚本注入、超长串与"
        "特殊字符？展示类字段是否需要脱敏？如需，请给出口径。",
    ),
}

# 正文里最多点名几个模块；再多就折成「共 N 个」。点名太多会把问题串拖成
# 一句读不完的长句，而完整清单在「关联用例」列里能看全，不必挤在正文。
_MOD_LIMIT = 3

# 占位模块名：模型没给模块时用例会落进「未分类」。直接拿去发文，产品第一反应是
# 「这是哪个模块？」——加一句说明，指向的其实是「这批用例没分模块」。
_PLACEHOLDER_MODS = {"未分类": "未分类（用例模块名缺失）"}


def _mods_text(mods: list[str]) -> str:
    """模块清单：正文只点名前几个，其余折成总数。"""
    shown = "、".join(f"「{_PLACEHOLDER_MODS.get(m, m)}」" for m in mods[:_MOD_LIMIT])
    if len(mods) > _MOD_LIMIT:
        shown += f"等（共 {len(mods)} 个模块）"
    return shown


def collect(module_cases: dict[str, list[dict]],
            prd_text: str = "") -> list[dict]:
    """按维度缺口生成追问项，返回 [{"question", "ref", "kind", "dims", "modules"}]。

    module_cases 与 `spec.group_by_module` 一致（{模块名: 用例列表}）；
    prd_text 只用来判断「PRD 提过没有」，决定措辞，不参与是否追问。
    """
    from core.generator.dimensions import dim_name, matrix

    if not module_cases:
        return []
    mat = matrix(module_cases)
    low = str(prd_text or "").lower()
    gaps: dict[str, list[str]] = {d: [] for d in ASK_DIMS}
    for row in mat["modules"]:
        name = str(row.get("module") or "").strip()
        if not name:
            continue
        covered = row.get("covered") or {}
        for dim in ASK_DIMS:
            if dim in covered:
                continue
            # 幂等只对写操作有意义：纯查询模块问「重复提交怎么办」是噪音。
            if dim == "I" and not (row.get("ops") or {}).get("write"):
                continue
            gaps[dim].append(name)

    out: list[dict] = []
    for dim in ASK_DIMS:
        mods = gaps[dim]
        if not mods:
            continue
        hit = any(w in low for w in _SIGNALS[dim])
        tpl = _TPL[dim][0 if hit else 1]
        out.append({
            "kind": KIND,
            "dims": [dim],
            "modules": list(mods),
            "question": tpl.format(mods=_mods_text(mods)),
            # 关联列放完整模块清单：正文只点名前几个，产品要知道「问的是哪几个
            # 模块」得能查全，否则答复完还得回头问「剩下的是哪些」。
            "ref": f"{KIND}·{dim}-{dim_name(dim)}：{'、'.join(mods)}",
        })
    return out


def summary(items: list[dict]) -> str:
    """一行汇总，给进度日志与自检表用。"""
    if not items:
        return "四维（权限/依赖/幂等/安全）均有覆盖，无需追问"
    from core.generator.dimensions import dim_labels
    dims: list[str] = []
    for it in items:
        dims += [d for d in it.get("dims") or [] if d not in dims]
    n_mod = len({m for it in items for m in it.get("modules") or []})
    return (f"已生成 {len(items)} 条维度缺口追问（{dim_labels(dims)}），"
            f"涉及 {n_mod} 个模块")


def as_pending_items(items: list[dict]) -> list[dict]:
    """转成 collect_pending 吃的形态（只认 question / ref）。"""
    return [{"question": it["question"], "ref": it["ref"]} for it in items]
