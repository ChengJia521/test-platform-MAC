# -*- coding: utf-8 -*-
"""前置条件四要素（2026-11-04）：让每条用例都能被另一个人照着复现。

## 为什么改

原先前置统一写「1. 已登录并进入「X」页。」——这正是评审标准里点名的
「系统已登录」式表述：**复现不了**。换个人执行，不知道用谁的账号、要什么
角色、环境里该有什么数据、从哪个入口进。45 条用例 45 条全中，前置维度
直接 0 分。

## 四要素从哪来（不猜）

    账号与角色     config/env_profile.json → accounts[{role, note}]
    数据起始状态   config/env_profile.json → data_sets；或 config/precondition.json
                   的 key_field=key_value（环境里确有数据的那条）
    环境与版本     config/env_profile.json → base_url
    入口路径       config/env_profile.json → entry；缺省按「菜单 → 模块」

项目没登记的一律写「未登记」并进待澄清清单，**不编一个 admin 出来**——写了
假账号比写「已登录」更坏：执行人照着登不进去，会以为是自己环境的问题。

project 用 contextvar 传：`case()` 被字段/阈值/场景等六个补全器共用，逐个改
签名会把调用面铺得很开，而 project 在一次生成里是常量。
"""

from __future__ import annotations

import contextvars
import json
import os
import re

__all__ = ["set_project", "current_project", "build", "needs", "ensure", "enrich"]

_CTX: contextvars.ContextVar[str] = contextvars.ContextVar(
    "pre_cond_project", default="")
_UNSET = "未登记"


def set_project(name: str) -> None:
    """一次生成开始时调一次；不调用时退化为「未登记」文案，不报错。"""
    _CTX.set(str(name or "").strip())


def current_project() -> str:
    return _CTX.get()


def _cfg(project: str, name: str) -> dict:
    if not project:
        return {}
    base = os.path.join("data", "projects", project, "config")
    for p in (os.path.join(base, name),
              os.path.join("data", "projects", project, name)):
        if os.path.exists(p):
            try:
                with open(p, encoding="utf-8") as f:
                    d = json.load(f)
                return d if isinstance(d, dict) else {}
            except Exception:  # noqa: BLE001  配置坏了不能挡住生成
                return {}
    return {}


def _account(env: dict) -> str:
    """账号与角色一句话。

    字段口径（2026-12-03 修）：accounts 里 `role` 是角色、`user` 是登录名，两者语义不同。
    - 只有 role：原样用（某项目 `role=user_001` 这类把登录名填在 role 里的项目靠这条）
    - 只有 user：用 user（某项目只写 user 也能读出账号，否则 D 维账号项恒缺）
    - 两者都有：`user（role）`，登录名在前、角色在括注——执行人先要能登进去
    - note 不提供角色（某项目的 note 是权限情况描述），只在名字后括注补充说明
    """
    accts = env.get("accounts") or []
    if isinstance(accts, dict):
        accts = [accts]
    parts = []
    for a in accts[:2]:
        if not isinstance(a, dict):
            continue
        role = str(a.get("role") or "").strip()
        user = str(a.get("user") or a.get("username") or "").strip()
        note = str(a.get("note") or "").strip()
        if user and role:
            name = f"{user}（{role}）"
        else:
            name = user or role
        if not name:
            continue
        # 名字里已带括注时 note 用逗号接，避免「admin（平台运营）（实测可见…）」双括号
        if not note:
            parts.append(name)
        elif "（" in name:
            parts.append(f"{name}，{note}")
        else:
            parts.append(f"{name}（{note}）")
    return "；".join(parts)


def _data(env: dict, project: str, body: str = "", module: str = "") -> str:
    """数据起始状态一句话；正文与数据池同源核对在 `pre_data`（2026-11-06 拆出）。

    module 一并传入：数据池有对象类型，跨类型硬塞就是串台（2026-11-10）。
    """
    from core.generator import pre_data
    return pre_data.statement(env, project, body, module)


def _env(env: dict) -> str:
    url = str(env.get("base_url") or "").strip()
    ver = str(env.get("version") or "").strip()
    if url:
        return f"{url}" + (f"，版本 {ver}" if ver else "，浏览器 Chrome 最新版")
    return _UNSET


def build(module: str, menu: str = "", body: str = "") -> str:
    """生成四行前置条件。缺的项目事实写「未登记」，由待澄清清单去问。

    body（2026-11-06）：用例正文（步骤+预期）。数据起始状态要与正文用的数据
    **同一条**——正文查 B 车而前置准备 A 车的自相矛盾就出在这里（99 条实测）。
    """
    project = current_project()
    env = _cfg(project, "env_profile.json")
    entry = str(env.get("entry") or "").strip()
    if entry:
        path = f"登录后经「{entry}」进入「{module}」页"
    elif menu:
        path = f"登录后经菜单「{menu}」进入「{module}」页"
    else:
        # 菜单名没出处就不写成「经菜单「X」」（2026-11-06）：那会把模块名冒充成
        # 一行菜单标签，执行人照着点不到，判据也会把它记成编造。写「以实测为准」
        # 至少是诚实的——执行前问一句就能补，写错了没人会怀疑。
        path = f"登录后进入「{module}」页（该页菜单名以实测为准）"
    acct = _account(env) or _UNSET
    # 权限对象用页面菜单：模块按生成口径就填章节标题（case_prompt.py:237），
    # 拿它当权限对象会写成「需具备『（7）状态机（如涉及）』的访问权限」（2026-12-14 实测 15/17 条）。
    perm = menu or module
    lines = [
        f"1. 账号与角色：{acct}，需具备「{perm}」的访问权限。",
        f"2. 数据起始状态：{_data(env, project, body, module)}。",
        f"3. 环境与版本：{_env(env)}。",
        f"4. 入口路径：{path}。",
    ]
    return "\n".join(lines)


def needs(module: str = "") -> dict:
    """哪些要素没登记（给待澄清清单用）。返回 {要素: 缺失说明}。"""
    project = current_project()
    env = _cfg(project, "env_profile.json")
    miss: dict[str, str] = {}
    if not _account(env):
        miss["账号与角色"] = ("用例前置需要写明执行账号与角色权限；"
                            "请在 config/env_profile.json 的 accounts 里登记")
    if not str(env.get("base_url") or "").strip():
        miss["环境与版本"] = ("用例前置需要写明测试环境地址与版本；"
                            "请在 config/env_profile.json 的 base_url 里登记")
    return miss


_ELEMS = {k: re.compile(v) for k, v in (
    # 账号 = 用谁的账号：只写「已登录」不算（同一页面企业管理员能审批、企业成员不能、
    # 运营端进的是后台）。角色口径来自业务方 2026-12-11 的口述：企业成员/企业管理员/
    # 运营端账号。未登录、会话失效这类负向场景缺账号是故意的，由 _UNAUTH 豁免。
    ("账号与角色", r"账号|账户|用户名|角色|权限"),
    ("数据起始状态", r"已存在|已录入|已上传|已配置|数据(?:起始|准备|状态)|前置数据|现场构造"),
    ("环境与版本", r"环境|版本|http|浏览器"),
    # 入口 = 「怎么点到这个页面」，不是「有没有菜单权限」（2026-11-16 实测）：
    # 原来把「菜单」算进关键词，模型写的「已获授权限管理菜单及新增按钮权限」这句
    # 权限描述被当成入口行命中，四要素判成齐全 → 入口行永远补不上，而成立性判据
    # 先看「入口/路径/进入」再判，两边一个说齐、一个说不齐（权限管理 4 条中招）。
    ("入口路径", r"路径|入口|导航|进入|菜单位置|左侧菜单|顶部菜单|页面入口"),
)}
# 标签识别与形态整形移至 pre_fmt（2026-11-06 拆分，本文件守住 300 行）。
from core.generator.pre_fmt import (  # noqa: E402
    drop_dup_supp as _drop_dup_supp, normalize_legacy as _normalize_legacy,
    is_elem_row as _is_elem_row, renumber as _renumber,
    split_merged as _split_merged)
# 写着「未登记」等于没写：审计按缺项算，不许用一句免责话术把自己洗成合规。
_NEG = re.compile(r"未登记|待补充|待确认|TODO|未配置|未知")
# 负向场景：前置本身要求「没登录」，缺账号是故意的（2026-12-11 用户确认口径）。
_UNAUTH = re.compile(r"未登录|会话(?:已)?(?:过期|失效)|无当前租户|登录(?:已)?失效")
# 括号里的补充说明先剥掉再判：实测 5803 条前置写着
# 「账号与角色：平台运营（…企业/车主侧无账号，相关场景标【待确认】）…」，
# 主体是明确的平台运营，只是括号里对某个场景标了待确认。整行带负向词就算缺，
# 会把这类已写清的前置全判成缺项（2026-12-11 实测：账号项 6593 → 783）。
_BRACKET = re.compile(r"[（(【\[][^）)】\]]*[）)】\]]")


def _negative(row: str) -> bool:
    """这一行是否「等于没写」：免责话术出现在括号补充之外。

    括号里的是对某个场景的补充说明（「平台运营（…相关场景标【待确认】）」，
    主体已写清）；括号外的是这一项本身没写（「环境与版本：未登记。」）。
    """
    return bool(_NEG.search(_BRACKET.sub("", row)))


def _acct_re(project: str) -> re.Pattern:
    """账号判据：通用词 ∪ 本项目配置里的角色名/账号名。

    为什么不用固定词表（2026-12-11）：写死「管理员|成员|运营端」等于替所有项目
    预设角色名——本项目真实写的「平台运营」「user_001」反被判缺，而根本没在用的
    角色名被判齐全。词改从 config/env_profile.json 的 accounts 取，新项目自动覆盖。
    """
    names: list[str] = []
    for a in (_cfg(project, "env_profile.json").get("accounts") or []):
        if isinstance(a, dict):
            for k in ("role", "user", "username"):
                v = str(a.get(k) or "").strip()
                if v:
                    names.append(v)
    extra = "|" + "|".join(re.escape(n) for n in dict.fromkeys(names)) if names else ""
    return re.compile(_ELEMS["账号与角色"].pattern + extra)


def _missing(pre: str) -> list[str]:
    rows = [r for r in str(pre or "").splitlines() if r.strip()]
    miss = []
    acct = _acct_re(current_project())
    for key, pat in _ELEMS.items():
        if key == "账号与角色":
            pat = acct
        named = [r for r in rows if _is_elem_row(r, key)]
        # 有明确标签行就只认标签行；没有标签（自由格式）才退回关键词全文搜
        hit = named or [r for r in rows if pat.search(r)]
        # 只有「整行都是免责话术」才算缺：行里有实质内容、负向词只在括号补充里时不算。
        if not hit or all(_negative(r) for r in hit):
            if key == "账号与角色" and _UNAUTH.search(str(pre or "")):
                continue  # 负向场景：本来就不该有登录态
            miss.append(key)
    return miss


# 平台模板形态的数据行（build 产的固定句式）。模型手写的「准备 3 行模板数据」
# 有它自己的口径，同源核对不碰它——宁少报不误报。
_TPL_DATA = re.compile(r"环境中已[有存在]")


def _sync_data(pre_text: str, body: str, module: str, menu: str) -> str:
    """数据起始状态行与正文同源（2026-11-06，mac 侧交接指出的自相矛盾）。

    只动**平台模板形态**的行。正文出现池值而行里写的不是那几个值（前置准备
    A 车、正文查 B 车）→ 换成 build(module, menu, body) 产出的同源句；
    正文没提池值 → 原样返回——默认导航键与正文不构成矛盾。
    """
    if not str(body or "").strip():
        return pre_text
    from core.generator import pre_data
    project = current_project()
    used = pre_data.pick_used(project, body)
    want_body = re.sub(r"^\s*\d+[、.]\s*", "",
                       build(module, menu, body).splitlines()[1]).rstrip("。")
    if not used:
        # 正文没用到池值 → 前置不许断言任何具体记录。只清「拿导航键冒充数据起始
        # 状态」的行：2026-12-03 实测某项目稿 190/336 条前置写同一车牌，步骤里 154 条
        # 压根没提车牌、36 条查的是别的车。data_sets 口径不含导航键值，不受影响。
        _kf, nav = pre_data.nav_value(project)
        if not nav or nav in str(body or ""):
            return pre_text
        rows = pre_text.splitlines()
        for i, r in enumerate(rows):
            if not (_is_elem_row(r, "数据起始状态") and _TPL_DATA.search(r)):
                continue
            if nav not in r:
                continue
            num = re.match(r"^\s*(\d+[、.])", r)
            rows[i] = (f"{num.group(1)} " if num else "") + want_body + "。"
            return "\n".join(rows)
        return pre_text
    if not all(v in want_body for v in used):
        return pre_text              # build 对这份正文没给池值口径（如登记了 data_sets）
    rows = pre_text.splitlines()
    for i, r in enumerate(rows):
        if not _is_elem_row(r, "数据起始状态"):
            continue
        if not _TPL_DATA.search(r):
            return pre_text          # 模型手写的口径，不碰
        row_vals = [v for v in pre_data.pool_values(project) if v and v in r]
        if set(row_vals) == set(used):
            return pre_text          # 已经同源
        num = re.match(r"^\s*(\d+[、.])", r)
        rows[i] = (f"{num.group(1)} " if num else "") + want_body + "。"
        return "\n".join(rows)
    return pre_text


def ensure(pre: str, module: str, menu: str = "", body: str = "") -> str:
    """把已有前置修正到四要素齐全；齐全的原样返回（不覆盖模型写的具体信息）。

    **逐项自愈，不整段重写**：缺哪项补哪项，模型写对了的账号/数据行一个字不动
    （数据行只在「与正文不同源」时才换，见 `_sync_data`）。

    「缺」有两种形态，必须分开处理：
    - **整项没有** → 追加一行；
    - **有这一项但写着「未登记」** → **就地换掉那一行**。早先两种都走追加，结果是
      同一个格子里既有「1. 账号与角色：未登记」又有「补充：账号与角色：user_001」，
      读者看到的是自相矛盾，而审计因为「有一行不带负向词」把它判成合规（实测
      66 条里 29 条中招，D 维从该有的 1 分变成 2 分）。
    """
    old = _split_merged(str(pre or "").strip())
    if not old:
        return _renumber(build(module, menu, body))
    fresh = build(module, menu, body).splitlines()
    entry_line = (re.sub(r"^\s*\d+[、.]\s*", "", fresh[3]).strip()
                  if len(fresh) > 3 else "")
    # 旧句式首行没有标签，却让「进入」把「入口路径」判成已有 → 四要素永远补不齐。
    # 先就地换成带标签的入口行，再走原来的逐项自愈（后面就不再重复追加）。
    old = _normalize_legacy(old, entry_line)
    old = _sync_data(old, body, module, menu)
    miss = _missing(old)
    if not miss:
        return _renumber(_drop_dup_supp(old))
    rows = old.splitlines()
    touched = False
    for key in miss:
        idx = list(_ELEMS).index(key)
        if idx >= len(fresh):
            continue
        body = re.sub(r"^\d+[、.]\s*", "", fresh[idx]).strip()
        if not body:
            continue
        done = False
        for i, r in enumerate(rows):
            if _is_elem_row(r, key):
                num = re.match(r"^\s*(\d+[、.])", r)
                rows[i] = (f"{num.group(1)} " if num else "") + body
                done = True
                break
        if done:
            # 历史遗留：早先版本把这一项追加成「补充：账号与角色：…」，和本行重复。
            # 就地替换后必须把那句删掉，否则同一个格子里两套账号（读者照样看懵）。
            rows = [r for r in rows
                    if not (str(r).lstrip().startswith("补充") and _is_elem_row(r, key))]
        if not done:
            nums = [int(m.group(1)) for r in rows
                    if (m := re.match(r"^\s*(\d+)[、.]", r))]
            rows.append(f"{(max(nums) + 1) if nums else len(rows) + 1}. {body}")
        touched = True
    return _renumber(_drop_dup_supp("\n".join(rows)) if touched
                     else _drop_dup_supp(old))


def enrich(cases: list[dict]) -> int:
    """落盘前统一自愈前置条件；返回被改写的条数。

    body = 步骤 + 预期：数据起始状态要跟正文用的数据同一条（2026-11-06）。
    """
    n = 0
    for c in cases or []:
        if not isinstance(c, dict):
            continue
        body = (str(c.get("测试步骤") or "") + "\n"
                + str(c.get("预期结果") or ""))
        old = str(c.get("前置条件") or "")
        new = ensure(old, str(c.get("模块") or ""),
                     str(c.get("页面菜单") or ""), body=body)
        if new != old:
            c["前置条件"] = new
            n += 1
    return n
