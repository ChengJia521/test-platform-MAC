# -*- coding: utf-8 -*-
"""audit8 D/I 缺口的**旁路兜底检测**（R4，2026-12-03 定位下调后）：只报告，不改盘。

## 定位（2026-12-03 真跑后下调，别再把这里当提分机制）

- **正常生成链路已由 `pre_cond.enrich` 覆盖，本模块在正常链路上基本不产出。**
  `core/agents/case_agent/spec_io.py` 落盘时调 `pre_cond.enrich(cases)`，D 维四要素
  在回灌之前就已补全；实测（某项目 3 章 53 条）回灌「D 补 153」是在未增强的内存副本
  上重复计算，落盘文件 D 已是 2/2，净收益 0。`quality_close.fix_cleanup` 同理覆盖 I。
- 它真正的价值在**旁路**：`scripts/boundary_fill`、`scripts/case_gap_fill`、以及未来
  任何绕过 `spec_io.write_workbook` 直接写 xlsx 的脚本。那些路径不过 pre_cond，若真
  产出缺 D/I 的条目，日志里要留痕让人介入——所以 `web/case_jobs` 与 `boundary_fill`
  一律传 `apply=False`，只取统计，不写文件、不改内存。
- 两套逻辑写同一列（persist vs pre_cond）是"两把尺子并行"的隐患，已在本轮撤掉主链路
  与 boundary_fill 的写盘调用。`persist()` 保留给确实需要复算的离线场景。

## 为什么需要这一层

audit8 的 D（前置可复现）/I（清理完备）两维是**纯正则判据**（audit8_dims._d/_i，
无模型调用），扣分原因一律是「缺文本要素」，而补齐手段也是拼字符串。生成侧其实
已有两处确定性修复：`pre_cond.enrich` 补前置四要素、`quality_close.fix_cleanup`
补清理说明——但它们各有自己的词表，跟审计那把尺子**不是同一份**；更要紧的是，
脱出主链路原地追加的用例（`scripts/boundary_fill` 直接写回交付稿）两处都不过，
审计照样扣分。2026-12-03 实测某项目稿 336 条：D 1/2（UI-256/257/258/259 前置缺
账号/环境/入口）、I 1/2（UI-092/UI-202 写型用例没交代残留数据怎么处理）。

本层因此只做一件事：**先用审计自己的判据算出「缺哪一项」，再用有出处的文本补**。
判据一行不改（直接 import audit8_dims 的正则与 _D_NEG，与 quality_close 复用
_H_ENTITY 同一先例），不调模型，不新增用例。

## 每一处补入的出处（补不出就计入 skipped，宁缺不编）

    账号/角色      项目 config/env_profile.json → accounts（没登记就不补）
    数据起始状态  pre_data.statement：data_pool 命中正文写具体记录，否则「现场构造」
    环境/版本     env_profile.json → base_url（没有就不补，绝不猜一个 URL）
    入口路径      页面菜单 / menu_tree.path_of 核实过的真机菜单与路由（查不到不补）
    清理说明      写型用例补 quality_close._CLEANUP_NOTE（沿用同一句，12-02 UI-004 先例）

不编泛称账号（「管理员」）、不猜端口、不把模块名冒充成菜单名——写了假的比缺着更坏，
执行人照着登不进去会以为是自己环境的问题（pre_cond 同款纪律）。
"""

from __future__ import annotations

import re

__all__ = ["backfill", "persist", "summary"]

# 尺子：审计侧的判据与负向词，一行不改地复用（改了就不是「按同一口径补」）
from core.generator.audit8_dims import (_CLEANUP, _D_NEG, _D_PARTS, _WRITE_ACT,
                                        _strip_paren)
from core.generator import pre_cond, pre_data
from core.generator.quality_close import _CLEANUP_NOTE

_NUM = re.compile(r"^\s*(\d+)\s*[、.．]\s*")
_LABEL = {"账号/角色": "账号与角色", "数据起始状态": "数据起始状态",
          "环境/版本": "环境与版本", "入口路径": "入口路径"}


def _rows(pre: str) -> list[str]:
    return [r for r in str(pre or "").splitlines() if r.strip()]


def _missing(pre: str) -> list[str]:
    """审计口径下缺哪几项（与 audit8_dims._d 逐行判定完全同构）。"""
    rows = _rows(pre)
    miss = []
    for key, pat in _D_PARTS.items():
        hit = [r for r in rows if pat.search(r)]
        if not hit or all(_D_NEG.search(_strip_paren(r)) for r in hit):
            miss.append(key)
    return miss


def _body(case: dict) -> str:
    return (str(case.get("测试步骤") or "") + "\n"
            + str(case.get("预期结果") or ""))


def _entry(project: str, module: str, menu: str) -> str:
    """入口路径的出处：项目登记 entry > 页面菜单已在真机核实 > 菜单树按模块查。

    真机菜单树/路由表（core/ui/menu_tree）才是「这个页面点得进去」的第一手事实；
    查不到返回空串 → 调用方不补（宁缺，不写「该页菜单名以实测为准」这种免责句，
    审计的入口正则收「进入」二字，写了就把缺项洗成合规）。
    """
    env = pre_cond._cfg(project, "env_profile.json")
    entry = str(env.get("entry") or "").strip()
    if entry:                                    # 项目配置登记过的入口
        return f"登录后经「{entry}」进入「{module}」页"
    if not project or not module:
        return ""
    from core.ui import menu_tree
    try:
        known = {p for _n, p in menu_tree.paths(project)}
        path = str(menu or "").strip()
        if path and path in known:
            return f"登录后经菜单「{path}」进入「{module}」页"
        route = menu_tree.path_of(project, module)
    except Exception:  # noqa: BLE001  采集坏了不拦生成（与 menu_tree 同口径）
        return ""
    return f"登录后经菜单「{route}」进入「{module}」页" if route else ""


def _candidates(project: str, case: dict) -> tuple[dict, dict]:
    """(能补的要素文本, 补不了的要素及原因)。每一项都先过出处闸。"""
    env = pre_cond._cfg(project, "env_profile.json")
    module = str(case.get("模块") or "").strip()
    menu = str(case.get("页面菜单") or "").strip()
    body = _body(case)
    ok: dict[str, str] = {}
    why: dict[str, str] = {}
    acct = pre_cond._account(env)
    if acct:
        ok["账号/角色"] = f"账号与角色：{acct}，需具备「{menu or module}」的访问权限。"
    else:
        why["账号/角色"] = "config/env_profile.json 未登记 accounts"
    # 出处是**测试步骤**：步骤里用到的池值写具体记录，没用到的走平台既有口径
    # 「由测试步骤现场构造」。步骤本身是空的就没有任何依据 → 不补。
    if str(case.get("测试步骤") or "").strip():
        ok["数据起始状态"] = "数据起始状态：" + pre_data.statement(
            env, project, body, module) + "。"
    else:
        why["数据起始状态"] = "测试步骤与预期为空，无法判断起始数据"
    base = str(env.get("base_url") or "").strip()
    if base:
        ok["环境/版本"] = f"环境与版本：{pre_cond._env(env)}。"
    else:
        why["环境/版本"] = "config/env_profile.json 未登记 base_url"
    line = _entry(project, module, menu)
    if line:
        ok["入口路径"] = f"入口路径：{line}。"
    else:
        why["入口路径"] = "页面菜单未在真机菜单树/路由表核实"
    return ok, why


def _put(pre: str, key: str, text: str) -> str:
    """把一项补进前置条件：有「未登记」占位行就地换掉，否则追加一条（不重排、不动别的行）。"""
    rows = _rows(pre)
    pat = _D_PARTS[key]
    for i, r in enumerate(rows):
        if pat.search(r) and _D_NEG.search(_strip_paren(r)):
            # 只替换写着「未登记」的占位行本身（pre_cond.ensure 同款：追加会和占位行
            # 自相矛盾，执行人看到两个账号）
            num = _NUM.match(r)
            rows[i] = (f"{num.group(1)}. " if num else "") + text
            return "\n".join(rows)
    nums = [int(m.group(1)) for r in rows if (m := _NUM.match(r))]
    # 原块整体无编号（手写/流程稿常见）就跟着不加号：只给新增行加号会看出「跳号」，
    # 而给老行补号算改动已有行，两样都不做。
    if nums and len(nums) == len(rows):
        rows.append(f"{max(nums) + 1}. {text}")
    else:
        rows.append(text)
    return "\n".join(rows)


def _cleanup_note(case: dict) -> str:
    """写型用例缺清理说明时返回要补的那句，否则空串（判据同 audit8_dims._i）。"""
    act = "%s %s" % (case.get("测试步骤") or "", case.get("前置条件") or "")
    if not _WRITE_ACT.search(act):
        return ""
    cover = "%s %s" % (case.get("备注") or "", case.get("前置条件") or "")
    return "" if _CLEANUP.search(cover) else _CLEANUP_NOTE


def backfill(cases: list[dict], project: str = "",
             requirement: str = "", apply: bool = True) -> tuple[list[dict], dict]:
    """按 audit8 的 D/I 判据算缺失要素，返回 (cases, 统计)。

    apply=True（默认）：返回补全后的新列表（不改入参 dict）。
    apply=False：**原样返回传入的 cases 对象**，只算统计——主链路与 boundary_fill
    都用这个模式做"只检测不改盘"，避免内存与文件不一致、也避免与 pre_cond 抢同一列。

    不改 audit8 判据、不调模型；补不出内容就不补（宁缺不编）。幂等：已经补全的
    用例再跑一次不会有任何变化（判据与补齐用的是同一把尺子）。
    requirement 仅为与生成主链路签名对齐（D/I 两维不需要需求原文），本轮不使用。
    """
    env_project = str(project or pre_cond.current_project() or "").strip()
    out: list[dict] = []
    stat: dict = {"changed": 0, "D": {"filled": 0, "skipped": 0},
                  "I": {"filled": 0, "skipped": 0},
                  "detail": [], "skipped": []}
    for case in cases or []:
        if not isinstance(case, dict):
            out.append(case)
            continue
        new = dict(case)                      # 不改调用方对象，也不动其它列
        cid = str(case.get("用例编号") or case.get("用例标题") or "").strip()
        ok, why = _candidates(env_project, case)
        miss = _missing(str(case.get("前置条件") or ""))
        for key in miss:
            if key in ok:
                new["前置条件"] = _put(str(new.get("前置条件") or ""), key, ok[key])
                stat["D"]["filled"] += 1
                stat["detail"].append({"id": cid, "dim": "D", "elem": key,
                                       "text": ok[key]})
            else:
                stat["D"]["skipped"] += 1
                stat["skipped"].append({"id": cid, "dim": "D", "elem": key,
                                        "why": why.get(key, "无出处")})
        note = _cleanup_note(case)
        if note:
            old = str(new.get("备注") or "").strip()
            new["备注"] = (old + "；" if old else "") + note
            stat["I"]["filled"] += 1
            stat["detail"].append({"id": cid, "dim": "I", "elem": "清理/自备",
                                   "text": note})
        if new != case:
            stat["changed"] += 1
        out.append(new)
    return (out if apply else cases), stat


def summary(stat: dict) -> str:
    """一行日志（接进任务步骤用）。"""
    return (f"D 补 {stat['D']['filled']} 缺/跳 {stat['D']['skipped']}、"
            f"I 补 {stat['I']['filled']} 缺/跳 {stat['I']['skipped']}，"
            f"改写 {stat['changed']} 条")


def _index(cases: list[dict]) -> dict:
    idx = {}
    for c in cases or []:
        if not isinstance(c, dict):
            continue
        key = (str(c.get("用例编号") or "").strip(),
               str(c.get("用例标题") or "").strip())
        idx.setdefault(key, c)
    return idx


def persist(path: str, cases: list[dict]) -> int:
    """把补全后的「前置条件/备注」就地写回交付稿，返回被写的行数。

    ⚠️ **默认不应在生成主链路调用**（web/case_jobs._work / scripts/boundary_fill 都不调）。
    原因：落盘时 `pre_cond.enrich` 已经写过前置列，这里再写一遍就是同一列两套逻辑
    并行——输出撞巧相近，但重编号/去重自愈等只存在于 pre_cond 一侧，谁赢谁丢。
    只在离线复算（把别的脚本产出的稿子拿来补一遍）时才用。

    只动这两列：版式、编号、其它列一字不改（原地写回的先例：scripts/repair_six_dims
    的 write_delivery 会连「模块」列一起写，单 sheet 交付稿上会把模块名刷成 sheet 名，
    这里避开了那个坑）。按 (用例编号, 用例标题) 定位——跨 sheet 允许重号。
    ponytail: 标题改过就定位不到，退化为不写；补前置/备注不会改标题，够用。
    """
    from openpyxl import load_workbook

    idx = _index(cases)
    wb = load_workbook(path)
    written = 0
    for ws in wb.worksheets:
        head = [str(c.value).strip() if c.value is not None else "" for c in ws[1]]
        j = {h: i for i, h in enumerate(head) if h}
        if "用例编号" not in j or "用例标题" not in j:
            continue
        cols = [(k, j[k]) for k in ("前置条件", "备注") if k in j]
        for r in range(2, ws.max_row + 1):
            key = (str(ws.cell(r, j["用例编号"] + 1).value or "").strip(),
                   str(ws.cell(r, j["用例标题"] + 1).value or "").strip())
            c = idx.get(key)
            if not c:
                continue
            for name, col in cols:
                want = str(c.get(name) or "")
                cur = ws.cell(r, col + 1).value
                if str(cur or "") != want:
                    ws.cell(r, col + 1, want)
                    written += 1
    if written:
        wb.save(path)
    return written
