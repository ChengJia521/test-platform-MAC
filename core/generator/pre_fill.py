"""前置条件要素级补全：缺哪项补哪项（2026-12-14 第三轮评审返工 5）。

和 `delivery_fixes.fix_preconditions` 的分工：那个只把「未登记」占位换成环境口径，
补的是一个**已有的坑**；这里补的是**整项缺失**——模型没写「入口路径」这一行，
审计 D 就判缺，而环境档案里 `base_url` 明明有。

口径纪律（不越红线）：
- 只从项目 `config/env_profile.json` 取事实，档案没写的项**不编**（保持缺，让审计如实报）；
- 补的是要素行，不写账号密码、不写数据条数；
- 标签沿用 `pre_fmt.LABELS` 的口径，不新增词表。
"""

from __future__ import annotations

import re

from core.generator import env_profile as _ep
from core.generator import pre_fmt as _fmt

__all__ = ["elements", "fill", "reconcile", "summary", "fill_for_meta"]


def fill_for_meta(cases: list[dict], meta: dict | None) -> dict:
    """写盘入口用的薄封装：从 meta 取 project，没项目就不补。

    为什么放在写盘那一层：生成链路有 5 处会重写工作簿（落库/补全矩阵/自检页重拍/
    导出/CLI），只在其中一处补，后写的那个就把补好的行覆盖回去——实测三轮，
    落库时补了 11 条，交付稿里仍缺 26 条，审计 D 恒 0/2（2026-12-14）。
    """
    proj = str((meta or {}).get("project") or "").strip()
    req = str((meta or {}).get("requirement") or "").strip()
    return fill(cases, proj, req) if proj else {"补全条数": 0, "明细": []}

# 要素 → 补进去那行的正文。都来自档案，取不到就不补。
def elements(project: str) -> dict[str, str]:
    """项目环境档案 → {要素: 值}；取不到的要素不出现在结果里。"""
    p = _ep.load(project)
    if not p:
        return {}
    out: dict[str, str] = {}
    roles = [str(a.get("role") or "").strip()
             for a in (p.get("accounts") or []) if isinstance(a, dict)]
    roles = [r for r in roles if r]
    if roles:
        out["账号与角色"] = "使用具备「" + "」「".join(dict.fromkeys(roles)) + "」权限的账号登录"
    raw = p.get("data_sets") or []
    # 档案里 data_sets 有两种写法：{"名称": "说明"} 字典（真机档案现状）与
    # [{"name": ...}] 列表。只认一种会让「数据起始状态」永远是缺项。
    sets = ([str(k).strip() for k in raw] if isinstance(raw, dict)
            else [str(d.get("name") or "").strip() for d in raw if isinstance(d, dict)])
    sets = [s for s in sets if s]
    if sets:
        uniq = list(dict.fromkeys(sets))
        out["数据起始状态"] = "已存在：" + "、".join(uniq[:3]) + (
            f" 等 {len(uniq)} 类主数据" if len(uniq) > 3 else "")
    else:
        out["数据起始状态"] = "无既有数据依赖，按步骤在本环境自造所需数据"
    url = str(p.get("base_url") or "").strip()
    if url:
        out["入口路径"] = f"从 {url} 登录后进入对应菜单"
        out["环境与版本"] = "测试环境"
    login = (p.get("login") or {}) if isinstance(p.get("login"), dict) else {}
    page = str(login.get("url") or "").strip()
    if page:
        out["入口路径"] = f"从 {page} 进入并登录"
    return out


_PERM_NEED = re.compile(
    r"无权限|越权|未授权|无该模块|没有权限|无操作权限|受限")


def _role_value(case: dict, project: str, requirement: str, default: str) -> str:
    """只写角色级权限需求，不写账号实例、不写待补/执行受阻等环境后勤措辞。"""
    if not requirement:
        return default
    from core.generator import validity_guards as _vg
    plan = _vg.role_plan(case, requirement, project)
    allowed = [str(r) for r in (plan.get("allowed") or []) if r]
    ops = [str(o) for o in (plan.get("ops") or []) if o]
    op = ops[0] if ops else ""
    text = " ".join(str(case.get(k) or "") for k in
                    "用例标题 前置条件 测试步骤 预期结果".split())
    if _permission_denied(case, plan, text) or (op and not allowed):
        return f"需无「{op}」权限的受限账号登录" if op else "需无该操作权限的受限账号登录"
    if any(str(r) not in allowed for r in (plan.get("extracted") or []) if r):
        return default
    if not allowed:
        return default
    suffix = f"（执行「{op}」）" if op else ""
    if len(allowed) == 1:
        return f"需具备「{allowed[0]}」权限的账号登录{suffix}"
    return "需具备「" + "」「".join(allowed) + "」任一权限的账号登录" + suffix


# 只有明确的权限拒绝/越权场景才跳过角色修正。「失败」这种普通校验负例
# （名称为空、格式错误）仍要修正操作者角色，否则会批量留下错误账号。
_PERM_DENY = re.compile(
    r"无权限|无权访问|无权操作|没有权限|无操作权限|无该模块|无此权限|无访问权限|"
    r"越权|未授权|权限不足|403|禁止访问|不允许访问")
# 没写「权限」二字、但由矩阵受限角色叠加操作语境构成的明确拒绝表现。
_DENY_ACT = re.compile(
    r"无[^。；\n]{0,20}(?:入口|按钮)|"
    r"(?:没有|不提供|未提供)[^。；\n]{0,20}(?:入口|按钮|操作)|"
    r"(?:入口|按钮|操作|功能)[^。；\n]{0,12}"
    r"(?:不可用|禁用|置灰|不可点击|无法点击|不显示|不展示|不可见)|"
    r"(?:不可用|禁用|置灰|不可点击|无法点击|不可见|不显示|不展示)[^。；\n]{0,12}"
    r"(?:入口|按钮|操作|功能)|"
    r"(?:操作|点击|访问|请求)[^。；\n]{0,10}被拒绝|"
    r"被拒绝[^。；\n]{0,6}(?:操作|访问|请求)|"
    r"拒绝(?:操作|访问|请求)|不允许操作|禁止操作|无法操作|不可操作|无法执行")


def _permission_denied(case: dict, plan: dict, text: str | None = None) -> bool:
    """明确的权限拒绝意图：显式权限/受限措辞，或矩阵受限角色叠加拒绝语境。"""
    if text is None:
        text = " ".join(str(case.get(k) or "") for k in
                        "用例标题 前置条件 测试步骤 预期结果".split())
    if _PERM_DENY.search(text) or _PERM_NEED.search(text):
        return True
    rows = (plan or {}).get("rows") or []
    present = {str(r) for r in (plan or {}).get("found") or []} | {
        str(r) for r in (plan or {}).get("extracted") or []}
    if not rows or not present or not _DENY_ACT.search(text):
        return False
    from core.generator import validity_guards as _vg
    for op, role, cell in rows:
        if role not in present:
            continue
        if cell.strip() not in _vg._DENY_CELL and not cell.strip().startswith("无"):
            continue
        if any(t in text for t in _vg._op_tokens(op)):
            return True
    return False
# 角色词的操作者语境（账号/登录/身份…）与业务对象语境（列表/管理/详情…）。
_ACTOR_CTX = re.compile(r"账号|登录|身份|角色|权限|操作人|执行人|操作者")
_OBJECT_CTX = re.compile(r"列表|管理|详情|信息|数据|中心|模块|菜单|页面|配置|设置|档案|记录")
# 角色词之后的观察窗：名词短语到动词为止（动词来自 act_kind，不新增词表）。
_FWD_SPAN = 12


def _role_side(val: str, start: int) -> str:
    """角色词在当前位置是操作者（"actor"）还是业务对象（"object"），判不出返回 ""。

    判据是名词短语的**中心词**，不是「窗口里出现了哪个词」：
    「平台运营角色列表」中心词是「列表」（对象），「平台运营账号已登录」中心词是
    「账号」（操作者）。旧实现见「角色」就按操作者处理，于是前者被整段替换。
    """
    from core.generator.act_kind import NAV_ACTS, READ_ACTS, WRITE_ACTS

    run = val[start:start + _FWD_SPAN]
    verbs = sorted(set(READ_ACTS + WRITE_ACTS + NAV_ACTS), key=len, reverse=True)
    cut = min((run.find(v) for v in verbs if v in run), default=len(run))
    m = re.match(r"[\u4e00-\u9fa5]+", run[:cut])
    run = m.group(0) if m else ""
    best, side = -1, ""
    for rx, s in ((_ACTOR_CTX, "actor"), (_OBJECT_CTX, "object")):
        for hit in rx.finditer(run):
            if hit.start() > best:
                best, side = hit.start(), s
    return side


def _replace_actor(val: str, wrong: str, target: str, actor_field: bool) -> str:
    """只替换操作者角色的出现，业务对象里的同名角色（「企业用户列表」）原样保留。

    actor_field：前置条件整段就是执行账号说明，没有语境标记时按操作者处理；
    其他字段没有操作者语境就默认保留，宁可漏修也不改坏业务对象。
    """
    out: list[str] = []
    i = 0
    while True:
        j = val.find(wrong, i)
        if j < 0:
            out.append(val[i:])
            return "".join(out)
        out.append(val[i:j])
        win = val[max(0, j - 8):j + len(wrong) + 8]
        side = _role_side(val, j + len(wrong))
        if side == "object":
            keep = True
        elif side == "actor":
            keep = False
        else:
            actor = bool(_ACTOR_CTX.search(win))
            keep = not actor and (bool(_OBJECT_CTX.search(win)) or not actor_field)
        out.append(wrong if keep else target)
        i = j + len(wrong)


def reconcile(cases: list[dict], project: str, requirement: str = "") -> int:
    """统一正例前置角色：权限矩阵只允许某角色时，把旧稿里冲突的角色替换掉。"""
    if not requirement:
        return 0
    from core.generator import validity_guards as _vg
    fixed = 0
    for c in cases or []:
        if not isinstance(c, dict):
            continue
        text = " ".join(str(c.get(k) or "") for k in "用例标题 前置条件 测试步骤 预期结果".split())
        plan = _vg.role_plan(c, requirement, project)
        if _permission_denied(c, plan, text):
            continue
        allowed = [str(r) for r in (plan.get("allowed") or []) if r]
        if not allowed:
            continue
        present = [r for r in (plan.get("found") or []) if r]
        target = next((r for r in present if r in allowed), allowed[0])
        wrong = sorted({r for r in present if r not in allowed}, key=len, reverse=True)
        if not wrong:
            continue
        changed = False
        for field in "用例标题 前置条件 测试步骤 预期结果".split():
            val = str(c.get(field) or "")
            new = val
            for r in wrong:
                new = _replace_actor(new, r, target, field == "前置条件")
            if new != val:
                c[field] = new
                changed = True
        if changed:
            fixed += 1
    return fixed


def fill(cases: list[dict], project: str, requirement: str = "") -> dict:
    """就地补缺项、统一角色并按权限矩阵给出角色级需求；返回统计。"""
    want = elements(project)
    stat = {"补全条数": 0, "角色修正条数": 0, "明细": []}
    fixed_n = reconcile(cases, project, requirement)
    stat["角色修正条数"] += fixed_n
    if fixed_n:
        stat["明细"].append(f"角色统一 {fixed_n} 条")
    if not want:
        return stat
    for c in cases or []:
        if not isinstance(c, dict):
            continue
        pre = str(c.get("前置条件") or "")
        add = []
        role_fixed = False
        for k, v in want.items():
            val = _role_value(c, project, requirement, v) if (
                k == "账号与角色" and requirement) else v
            if _has(pre, k):
                if k == "账号与角色" and val != v:
                    fixed = _set_account_line(pre, val)
                    if fixed != pre:
                        pre = fixed
                        role_fixed = True
                continue
            add.append(f"{k}：{val}")
        if add:
            base = (pre if pre.strip() else "").rstrip() + (
                "\n" if pre.strip() else "")
            n = len([x for x in pre.splitlines() if x.strip()])
            pre = base + "\n".join(
                f"{n + i + 1}. {t}" for i, t in enumerate(add))
        if add or role_fixed:
            c["前置条件"] = pre
            stat["补全条数"] += 1 if add else 0
            stat["角色修正条数"] += 1 if role_fixed else 0
            stat["明细"].append(
                f"{c.get('用例编号') or c.get('用例标题') or '?'}："
                + ("补 " + "、".join(t.split("：", 1)[0] for t in add) if add else "")
                + (" 角色修正" if role_fixed else ""))
    return stat


def _set_account_line(pre: str, val: str) -> str:
    """替换既有「账号与角色」行，保留原有编号前缀。"""
    import re
    pat = re.compile(r"^(?P<num>\s*\d+[.、]\s*)?账号与角色\s*[:：].*$")
    out = []
    for line in str(pre or "").splitlines():
        m = pat.match(line)
        if m:
            out.append(f"{m.group('num') or ''}账号与角色：{val}")
        else:
            out.append(line)
    return "\n".join(out)


def _has(pre: str, key: str) -> bool:
    """某项要素是否已写：只认**规范标签原文**（如「数据起始状态」）。

    曾按 pre_fmt.LABELS 的短词（数据/登录/入口…）判，几乎每行都命中——
    「1. 登录系统」被算成已有「账号与角色」，于是该补的没补，审计 D 一直 0/2
    （2026-12-14 实测 28/32 条缺项却判为已写）。
    """
    return key in str(pre or "")


def summary(stat: dict) -> str:
    n = int((stat or {}).get("补全条数") or 0)
    return f"前置要素补全 {n} 条" if n else ""
