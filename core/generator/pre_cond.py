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
    accts = env.get("accounts") or []
    if isinstance(accts, dict):
        accts = [accts]
    parts = []
    for a in accts[:2]:
        if not isinstance(a, dict):
            continue
        role = str(a.get("role") or "").strip()
        note = str(a.get("note") or "").strip()
        if role:
            parts.append(role + (f"（{note}）" if note else ""))
    return "；".join(parts)


def _data(env: dict, project: str) -> str:
    sets = env.get("data_sets") or {}
    if isinstance(sets, dict) and sets:
        k, v = next(iter(sets.items()))
        return f"环境中已有「{k}」数据（{v}）" if v else f"环境中已有「{k}」数据"
    pre = _cfg(project, "precondition.json")
    key, val = pre.get("key_field"), pre.get("key_value")
    if key and val:
        # 环境里确有数据的那条键值，来自项目配置而非平台猜测。
        return f"环境中已存在 {key} = {val} 的记录"
    return "本用例所需数据由测试步骤现场构造，不依赖环境既有数据"


def _env(env: dict) -> str:
    url = str(env.get("base_url") or "").strip()
    ver = str(env.get("version") or "").strip()
    if url:
        return f"{url}" + (f"，版本 {ver}" if ver else "，浏览器 Chrome 最新版")
    return _UNSET


def build(module: str, menu: str = "") -> str:
    """生成四行前置条件。缺的项目事实写「未登记」，由待澄清清单去问。"""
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
    lines = [
        f"1. 账号与角色：{acct}，需具备「{module}」的访问权限。",
        f"2. 数据起始状态：{_data(env, project)}。",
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
    ("账号与角色", r"账号|账户|用户名|角色|权限"),
    ("数据起始状态", r"已存在|已录入|已上传|已配置|数据(?:起始|准备|状态)|前置数据|现场构造"),
    ("环境与版本", r"环境|版本|http|浏览器"),
    ("入口路径", r"路径|菜单|入口|导航|进入"),
)}
# 行首标签：`1. 环境与版本：…` → 「环境与版本」。按标签认要素，不按关键词全文搜。
# 全文搜会把别项的行算进来（实测「数据起始状态：…不依赖**环境**既有数据」这句
# 让「环境与版本」这一项永远查得到、永远不算缺——而那一行其实写着「未登记」）。
_LABEL = re.compile(r"^\s*(?:\d+[、.]\s*)?([^：:]{2,14})[：:]")
_LABEL_WORDS = {
    "账号与角色": ("账号", "账户", "角色", "登录", "用户"),
    "数据起始状态": ("数据", "前置数据"),
    "环境与版本": ("环境", "版本"),
    "入口路径": ("入口", "路径", "导航"),
}
# 写着「未登记」等于没写：审计按缺项算，不许用一句免责话术把自己洗成合规。
_NEG = re.compile(r"未登记|待补充|待确认|TODO|未配置|未知")


def _label_of(row: str) -> str:
    m = _LABEL.match(str(row or ""))
    return m.group(1).strip() if m else ""


def _is_elem_row(row: str, key: str) -> bool:
    lab = _label_of(row)
    return bool(lab) and any(w in lab for w in _LABEL_WORDS.get(key, ()))


def _missing(pre: str) -> list[str]:
    rows = [r for r in str(pre or "").splitlines() if r.strip()]
    miss = []
    for key, pat in _ELEMS.items():
        named = [r for r in rows if _is_elem_row(r, key)]
        # 有明确标签行就只认标签行；没有标签（自由格式）才退回关键词全文搜
        hit = named or [r for r in rows if pat.search(r)]
        if not hit or all(_NEG.search(r) for r in hit):
            miss.append(key)
    return miss


def ensure(pre: str, module: str, menu: str = "") -> str:
    """把已有前置修正到四要素齐全；齐全的原样返回（不覆盖模型写的具体信息）。

    **逐项自愈，不整段重写**：缺哪项补哪项，模型写对了的账号/数据行一个字不动。

    「缺」有两种形态，必须分开处理：
    - **整项没有** → 追加一行；
    - **有这一项但写着「未登记」** → **就地换掉那一行**。早先两种都走追加，结果是
      同一个格子里既有「1. 账号与角色：未登记」又有「补充：账号与角色：user_001」，
      读者看到的是自相矛盾，而审计因为「有一行不带负向词」把它判成合规（实测
      66 条里 29 条中招，D 维从该有的 1 分变成 2 分）。
    """
    old = _split_merged(str(pre or "").strip())
    if not old:
        return _renumber(build(module, menu))
    miss = _missing(old)
    if not miss:
        return _renumber(_drop_dup_supp(old))
    fresh = build(module, menu).splitlines()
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


_NUM = re.compile(r"^\s*\d+\s*[、.．)）]\s*")
# 行中间又冒出一个编号：`1. 使用 user_001 账号登录平台 2. 该账号具备「X」菜单权限`
# ——模型把两项写进了同一行（2026-11-06 交付评审实测 12 条）。只认「空格 + 数字 +
# 点/顿号 + 空格 + 汉字或引号」，避开「取值 5. 5」「08:00」这类正常内容。
_MERGED_NUM = re.compile(r"[ \t\u3000]+(?=\d{1,2}[、.．]\s*[\u4e00-\u9fa5「『])")


def _split_merged(pre: str) -> str:
    """把「一行里挤了两项」的前置条件拆成两行（只对已经有编号的行生效）。"""
    out: list[str] = []
    for r in str(pre or "").splitlines():
        if not _NUM.match(r):
            out.append(r)
            continue
        out.extend(p for p in _MERGED_NUM.split(r) if p.strip())
    return "\n".join(out)


def _renumber(pre: str) -> str:
    """编号行按出现顺序重排 1..N（2026-11-06）。

    模型写的前置条件常自己编号，且会写重：实测一条用例里出现两个「2.」
    （「2. 该账号具备…」与「2. 数据起始状态…」），第 4 项直接消失。评审读的
    时候会以为漏了一项，而审计只看四要素齐不齐，判它合规——这种"看着齐、
    读着乱"的格子比缺项更费口舌。不带编号的行原样留着（可能是模型的补充说明）。
    """
    out, n = [], 0
    for r in _split_merged(pre).splitlines():
        m = _NUM.match(r)
        if m:
            n += 1
            out.append(f"{n}. " + r[m.end():])
        else:
            out.append(r)
    return "\n".join(out)


def _drop_dup_supp(pre: str) -> str:
    """删掉与编号行重复的「补充：…」。

    早先版本把缺项追加成「补充：账号与角色：…」，下一次自愈又会把编号行也改成
    同一个值 —— 一个格子里两套一样的账号，读者照样看懵。按「编号行已覆盖该要素」
    判重：只有该要素**没有**编号行时，补充句才有存在价值。
    """
    rows = [r for r in str(pre or "").splitlines() if r.strip()]
    numbered = [r for r in rows if not r.lstrip().startswith("补充")]
    keep = []
    for r in rows:
        if not r.lstrip().startswith("补充"):
            keep.append(r)
            continue
        body = r.lstrip()[len("补充"):].lstrip("：: ")
        if any(_is_elem_row(body, key)
               and any(_is_elem_row(n, key) for n in numbered) for key in _ELEMS):
            continue
        keep.append(r)
    return "\n".join(keep)


def enrich(cases: list[dict]) -> int:
    """落盘前统一自愈前置条件；返回被改写的条数。"""
    n = 0
    for c in cases or []:
        if not isinstance(c, dict):
            continue
        old = str(c.get("前置条件") or "")
        new = ensure(old, str(c.get("模块") or ""), str(c.get("页面菜单") or ""))
        if new != old:
            c["前置条件"] = new
            n += 1
    return n
