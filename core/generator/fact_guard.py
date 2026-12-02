# -*- coding: utf-8 -*-
"""事实落地闸：用例里写的控件/动作，必须在**需求原文或侦察快照**里真实存在。

为什么需要（2026-11-03 真机评估）：
补充层（field_matrix / matrix_ext / special_matrix / dim_ext）按「表单 CRUD」
模板造用例，模板里写死了「点击【保存】」「列表新增 1 条记录」。但真实页面
往往没有保存按钮——它只有【查询】。于是凭空产出「清空某字段→点【保存】→
列表不新增记录」这种执行者根本点不到的用例：50 条里有 15 条（30%）是这样
的**事实性错误**，比漏测更糟，因为它让人以为已经覆盖了。

口径（宁可漏报不误报）：
1. 闸只判**动作与控件名**（`【X】`形式），不判字段值与文案；
2. 控件名在需求原文里出现 → 放行（需求写了就是产品要的东西，即使当前
   测试环境没实现）；
3. 控件名在侦察快照里出现 → 放行（页面真有，哪怕 PRD 没提）；
4. 两边都查不到 → **不删除**，改写成「待澄清」：把「这个按钮叫什么/存不存在」
   抛给产品，而不是平台自己编一个。删用例会丢覆盖，改成提问只丢确定性。

只认**通用交互词**（保存/提交/查询/上传/下载/导入/导出/删除/重置/返回/
开始/取消/校验…），不含任何项目名或业务名词——与平台其他模块同口径。
"""

from __future__ import annotations

import re

# 通用交互词表：只有这些词才可能成为「动作控件名」。
# 不含业务名词，所以本文件可以进任何项目（业务词门禁也过得去）。
_GENERIC_ACTIONS = (
    "保存", "提交", "查询", "搜索", "上传", "下载", "导入", "导出", "删除",
    "新增", "编辑", "修改", "重置", "返回", "开始", "取消", "确认", "校验",
    "开始校验", "开始查询", "查看结果", "重新上传", "下载模板", "上传文件",
    "开始校验", "关闭", "打开", "复制", "打印",
)

# 用例里引用的控件：只认【X】与「X」（方括号/书名号）两种强标记。
# 「」引号在需求里大量用于字段名与页签名，不作为控件证据（字段名另走
# field_spec 的规格校验，不在本闸职责内）。
_REF = re.compile(r"[【\[]([^】\]\n]{1,20})[】\]]")

# 需要在原文/快照里找证据的**动作**类词：这些词本身是交互动作，
# 出现在用例里就是在指一个可点的控件。
_ACTIONISH = re.compile(
    r"^(?:保存|提交|查询|搜索|上传|下载|导入|导出|删除|新增|编辑|修改|重置|"
    r"返回|开始|取消|确认|校验|查看结果|重新上传|下载模板|"
    r"开始校验|开始查询|关闭|打开|复制|打印)")


def _norm(text: str) -> str:
    """归一化：去空白、全角转半角，用于「是否在原文出现过」判断。"""
    s = str(text or "")
    table = str.maketrans("０１２３４５６７８９（）［］【】",
                          "0123456789()[][]")
    return re.sub(r"\s+", "", s.translate(table))


def action_refs(case: dict) -> list[str]:
    """这条用例引用了哪些动作型控件名（去重保序）。"""
    blob = " ".join(str(case.get(k) or "") for k in
                    ("测试步骤", "预期结果", "用例标题"))
    out: list[str] = []
    for m in _REF.finditer(blob):
        name = m.group(1).strip()
        if not name or name in out:
            continue
        if _ACTIONISH.match(name):
            out.append(name)
    return out


class FactGuard:
    """事实落地闸：判定某个动作控件名是否在需求原文/侦察快照里落地。"""

    def __init__(self, requirement: str = "", project: str = "",
                 allowed: list[str] | None = None) -> None:
        self.requirement = _norm(requirement)
        self.project = str(project or "").strip()
        self.snapshot = self._load_snapshot(self.project)
        # 豁免集合：本层按原文推导出来的动作名（action_plan 的产物）。
        # 这些不是凭空造的——原文里出现了这个动作词，或它是原文完全没提
        # 动作时的通用兜底（这种 PRD 本来就没写操作方式，不该按幽灵控件报）。
        self.allowed = {_norm(a) for a in (allowed or []) if a}

    # ---------------------------------------------------------------- 快照
    @staticmethod
    def _load_snapshot(project: str) -> str:
        """侦察快照里的全部控件名（归一化后拼成一个长串）。

        快照是「页面真有的控件」的第一手证据（`data/kb/selectors/<项目>/*.json`
        的条目名 + name + label + placeholder）。查不到就退化成空串——
        没有快照的项目只靠需求原文判。
        """
        if not project:
            return ""
        try:
            from core.ui import selector_map
            table, _metas = selector_map.load_project(project)
        except Exception:                    # noqa: BLE001 快照坏了不拦生成
            return ""
        parts: list[str] = []
        for key, entry in (table or {}).items():
            parts.append(str(key or ""))
            if isinstance(entry, dict):
                for k in ("name", "label", "placeholder", "aria_label"):
                    v = entry.get(k)
                    if v:
                        parts.append(str(v))
        # 真机侧栏菜单也是「页面上真实存在」的证据：页面/Tab 名取自菜单树时，
        # 不该被判成凭空换页（此前这类名字只能靠 PRD，PRD 没写就登记待澄清）。
        try:
            from core.ui import menu_tree
            for name, path in menu_tree.paths(project):
                parts.extend((name, path))
        except Exception:                # noqa: BLE001  菜单树坏了不拦生成
            pass
        # 只读探针采到的**动态文案**（空提交/非法输入/越界后新出现的提示语、
        # 弹窗按钮名）。PRD 基本不写这些，页面却真的有：2026-11-13 实测
        # 某个弹窗按钮名在 3 份动作后快照与探针库里都存在，事实核对层只认
        # selector 表 → 整批用例里被报出十几处「字段名编造」。
        # 这里并的是**已去背景噪声的短文案**，不是整页 HTML，避免把标签里的
        # 通用词当证据、把该拦的编造放行。
        try:
            from core.generator import page_texts
            parts.extend(page_texts.known_texts(project))
        except Exception:                # noqa: BLE001  没跑过探针就退回旧口径
            pass
        return _norm(" ".join(parts))

    def observed(self, name: str) -> bool:
        """这个名字在页面快照/探针里**实测出现过**吗（不看需求原文）。

        用途：区分「PRD 里的小标题被当控件」与「页面真有这个控件」。
        三态：没项目上下文、没采到 → False，不自信放行。
        """
        if not self.project:
            return False
        try:
            from core.ui import page_evidence
            if page_evidence.has(str(name), self.project):
                return True
        except Exception:                # noqa: BLE001
            pass
        try:
            from core.ui import state_facts
            return bool(state_facts.has(str(name), self.project))
        except Exception:                # noqa: BLE001
            return False

    # ---------------------------------------------------------------- 判定
    def grounded(self, name: str) -> bool:
        """这个控件名是否在需求原文或侦察快照里落地。"""
        key = _norm(name)
        if not key:
            return True
        if key in self.allowed:
            # 豁免：本层按原文**推导**出来的动作（action_plan 的结果）。
            # 它不是凭空造的——原文里出现了这个动作词（或它是原文没提
            # 动作时的通用兜底），所以不按幽灵控件处理。
            return True
        return key in self.requirement or key in self.snapshot

    def check(self, case: dict) -> list[str]:
        """返回这条用例里**查无实据**的动作控件名（空列表=全部有据）。"""
        return [n for n in action_refs(case) if not self.grounded(n)]


def to_pending(case: dict, ghosts: list[str]) -> dict:
    """把一条查无实据的用例改写成「待澄清」占位。

    不删用例（删了丢覆盖），也不留假动作（留着让人以为测过了）——
    改成问产品：这个按钮在这个页面上到底叫什么/存不存在。

    控件名用「」而不是【】：方括号是**强标记**，断言层会拿它当定位目标、
    事实闸也会拿它当控件引用二次命中。用「」表达「这是个待确认的名字」，
    既保住了信息（产品知道问的是哪个按钮），又不会被当成可执行动作。
    """
    names = "、".join(f"「{g}」" for g in ghosts)
    title = str(case.get("用例标题", "") or "")[:60]
    q = (f"用例里写的动作控件 {names} 在需求原文与页面侦察快照里都找不到，"
         "需产品确认该页面实际的操作入口名称")
    out = dict(case or {})
    out["用例标题"] = f"T-xx 待澄清：{names}操作入口未定义"[:60]
    out["前置条件"] = "1. 已登录并进入该功能页面。"
    out["测试步骤"] = f"1、查看 {names} 在该页面是否存在及其真实名称。"
    out["预期结果"] = f"1、需产品确认：{q}"
    out["优先级"] = "P2"
    out["备注"] = f"待产品确认：{q}（原用例标题：{title}）"
    out["测试结果"] = ""
    out["截图"] = ""
    return out


_PRE_EXIST = re.compile(
    r"环境中(?:已存在|已有)\s*([^=＝，。\n]{1,12})\s*[=＝]\s*([^，。\n]{1,60}?)\s*的记录")
_GENERIC_PRE = "本用例所需数据取环境中现有数据，执行前按页面实际可选项选择对象"


def pre_scope_ok(case: dict, project: str = "") -> bool:
    """前置「环境中已存在 键 = 值 的记录」里的值，正文真用到了吗。

    只查控件名（上一节）查不出这类缺陷：前置句里一个【】都没有，但执行人按
    前置准备的是一条对象错配的数据（2026-12-02 实测：不同对象的模块共用同一键字段）。
    """
    pre = str(case.get("前置条件") or "")
    m = _PRE_EXIST.search(pre)
    if not m:
        return True
    # 项目声明了导航键的适用范围且本模块命中 → 对象类型是对的，保留具体值
    # （写明环境里确有这条数据，比「取环境中现有数据」对执行人更有用）。
    if project:
        try:
            from core.generator import pre_data
            cfg = pre_data._cfg(project, "precondition.json") or {}
            applies = [str(t) for t in (cfg.get("key_applies") or []) if str(t)]
            hay = str(case.get("模块") or "") + str(case.get("页面菜单") or "")
            if applies and m.group(1).strip() == str(cfg.get("key_field") or "") \
                    and any(t in hay for t in applies):
                return True
        except Exception:                # noqa: BLE001  配置坏了按严格口径判
            pass
    body = str(case.get("测试步骤") or "") + str(case.get("预期结果") or "")
    vals = [v.strip() for v in re.split(r"[、,，]", m.group(2) or "") if v.strip()]
    return (not vals) or any(v in body for v in vals)


def apply(cases: list[dict], requirement: str = "", project: str = "",
          guard: FactGuard | None = None,
          allowed: list[str] | None = None) -> tuple[list[dict], dict]:
    """对一批用例跑事实落地闸；返回 (改写后的用例, 统计)。

    只改写**补充层自己产**的用例（调用方负责划范围）；模型层的用例是读需求
    原文写的，天然有据，不重复过闸。

    allowed：本层推导出来的动作名（豁免），由调用方从 action_plan 收集。
    """
    g = guard or FactGuard(requirement, project, allowed)
    out: list[dict] = []
    stat = {"checked": 0, "rewritten": 0, "ghosts": {}}
    for case in cases or []:
        stat["checked"] += 1
        if not pre_scope_ok(case, g.project):
            # 降级不删除：前置句换成不承诺具体数据的那句，用例仍可执行。
            stat["pre_downgraded"] = stat.get("pre_downgraded", 0) + 1
            case = dict(case)
            case["前置条件"] = _PRE_EXIST.sub(_GENERIC_PRE,
                                              str(case.get("前置条件") or ""))
        ghosts = g.check(case)
        if not ghosts:
            out.append(case)
            continue
        stat["rewritten"] += 1
        for name in ghosts:
            stat["ghosts"][name] = stat["ghosts"].get(name, 0) + 1
        out.append(to_pending(case, ghosts))
    return out, stat


__all__ = ["FactGuard", "action_refs", "apply", "pre_scope_ok",
           "to_pending"]
