# -*- coding: utf-8 -*-
"""交付稿正文修复：只认语言模式，不含任何项目词；每条修复返回留痕举证。

规则：环境真值脱敏；「未登记」清占位；拼接重复/模板词取回原文；结果导向
异常用例的状态句搬进前置条件保 1:1；步骤↔预期 N:1 只合并原文不新增断言；
备注占位换待澄清编号；清单按问题文本合并重复（删了不补号、不复用）。
项目专有单条补丁走 `apply_patches`；整条新增用例走 `add_cases`；
口径类待澄清注册走 `register_clarifications`。
"""
from __future__ import annotations

import re

PROMPT_RE = re.compile(r"提示|弹出|toast|浮窗", re.I)
# 「无报错提示/未出现…提示」是自洽否定判据，不需要产品给文案，不算缺文案
_NEG_PROMPT = re.compile(r"(?:无|未|不|没有)[^，。；\n]{0,10}?提示")
_UNREG = re.compile(r"^(\d+)\.\s*([^：:\n]{2,12})：未登记[，,]?\s*([^\n]*)$", re.M)
_TREF = re.compile(r"T-\d{2,}")
_TPL = re.compile(r"以(「[^」]+」)的形式")
_EMPTY_TPL = "以的形式"
_INTRANET = re.compile(r"https?://(?:10|172\.(?:1[6-9]|2\d|3[01])|192\.168)\.\d{1,3}\.\d{1,3}(?::\d+)?/?[^\s，。；）」]*")
_ACCOUNT = re.compile(r"(账号(?:与角色)?\s*[：:]?\s*)[A-Za-z][A-Za-z0-9_]{3,}(?:（[^）]{0,40}测试账号[^）]{0,60}）)?")
_TEXT_COLS = ("用例标题", "前置条件", "测试步骤", "预期结果", "备注")
_DUP_CTRL = re.compile(r"(输入框)输入框")
_STATE_SENT = re.compile(
    r"^\d+、(?:页面默认选中|「[^」]+」table为选中态|「[^」]+」输入框取值为|「[^」]+」取值为"
    r"|页面展示「[^」]+」条件配置区|页面进入「[^」]+」并默认选中)")
# 结果导向异常用例：页面根本走不到配置区，开头状态句不是逐步骤断言。
_RESULT_ONLY = ("会话过期", "接口超时", "接口报错")


def redact_env_secrets(cases: list[dict]) -> list[str]:
    """模型把环境档案的内网地址/账号名写进正文，交付前脱敏；不动断言与文案。"""
    out: list[str] = []
    for c in cases:
        for col in _TEXT_COLS:
            v = str(c.get(col) or "")
            fixed = _INTRANET.sub("（测试环境入口地址见项目环境档案）", v)
            fixed = _ACCOUNT.sub(r"\1（测试账号见项目环境档案）", fixed)
            if fixed != v:
                c[col] = fixed
                out.append(f"{c.get('用例编号')} {col} 脱敏")
    return out


def prompt_cases(cases: list[dict]) -> list[dict]:
    """预期里写了提示类断言的用例：文案要有落点，否则这句今天没法判定。"""
    return [c for c in cases if has_open_prompt(str(c.get("预期结果") or ""))]


def has_open_prompt(text: str) -> bool:
    """剔除否定式提示后仍命中提示词，才算待产品给文案的缺口。"""
    return bool(PROMPT_RE.search(_NEG_PROMPT.sub("", str(text))))


def fix_preconditions(cases: list[dict], env_text: str) -> list[str]:
    """清「未登记」：不删有信息量的后半句，也不编一个环境名/版本号。"""
    out: list[str] = []
    for c in cases:
        pre = str(c.get("前置条件") or "")
        if "未登记" not in pre:
            continue

        def _repl(m: re.Match) -> str:
            num, key = m.group(1), m.group(2)
            rest = m.group(3).strip().rstrip("。")
            return (f"{num}. {key}：{env_text}" if not rest
                    else f"{num}. {key}：{rest}。")

        fixed = _UNREG.sub(_repl, pre)
        c["前置条件"] = fixed
        tail = '脱敏环境口径' if env_text in fixed else '保留有效权限要求'
        out.append(f"{c.get('用例编号')} 前置条件「未登记」→ {tail}")
    return out


def fix_empty_template(cases: list[dict], flow_text: str) -> list[str]:
    """从流程页同一步的原文取回被吃掉的模板词，不从零编一句。"""
    m = _TPL.search(flow_text)
    if not m:
        return []
    out = []
    for c in cases:
        exp = str(c.get("预期结果") or "")
        if _EMPTY_TPL not in exp:
            continue
        c["预期结果"] = exp.replace(_EMPTY_TPL, f"以{m.group(1)}的形式")
        out.append(f"{c.get('用例编号')} 预期补回模板词 {m.group(1)}")
    return out


def rewrite_notes(cases: list[dict], text_tid: str) -> int:
    """备注里所有文案占位与提示类断言，统一指向同一条待澄清编号。"""
    n = 0
    for c in cases:
        note = str(c.get("备注") or "")
        if text_tid and "以实测为准" in note:
            note = note.replace("提示文案需求未写，以实测为准",
                                f"提示文案见 {text_tid}")
            note = note.replace("，以实测为准", f"，见 {text_tid}").replace(
                "以实测为准", f"见 {text_tid}")
        if text_tid and text_tid not in note and has_open_prompt(str(c.get("预期结果") or "")):
            note = (note + "；" if note else "") + f"提示文案见 {text_tid}"
            n += 1
        c["备注"] = note
    return n


def merge_duplicate_pending(pending: list[dict], cases: list[dict]):
    """按问题文本合并同一问，关联用例取并集，返回 (清单, 旧号→保留号, 合并对)。
    引用号刻意不重编（删了不补号不复用，重编会让百余处引用一起改号）。
    """
    seen: dict[str, dict] = {}
    keep: list[dict] = []
    dup: dict[str, str] = {}
    pairs: list[tuple[str, str]] = []
    for it in pending:
        key = re.sub(r"\s+", "", str(it.get("question") or ""))
        tid = str(it.get("id") or "")
        if key and key in seen:
            first = seen[key]
            parts = (str(first.get("ref") or "") + "、" +
                     str(it.get("ref") or "")).split("、")
            first["ref"] = "、".join(dict.fromkeys(x for x in parts if x))
            dup[tid] = str(first["id"])
            pairs.append((tid, str(first["id"])))
        else:
            if key:
                seen[key] = it
            keep.append(it)
    if dup:
        for c in cases:
            for col in _TEXT_COLS:
                v = str(c.get(col) or "")
                if _TREF.search(v):
                    c[col] = _TREF.sub(
                        lambda m: dup.get(m.group(0), m.group(0)), v)
    return keep, dup, pairs


def _split_numbered(text: str) -> list[str]:
    out = []
    for ln in str(text or "").split("\n"):
        s = ln.strip()
        if not s:
            continue
        m = re.match(r"^\d+、(.*)$", s)
        out.append(m.group(1) if m else s)
    return out


def _join_numbered(items: list[str]) -> str:
    return "\n".join(f"{i}、{s}" for i, s in enumerate(items, 1))


def _leading_states(expect: str) -> int:
    k = 0
    for ln in str(expect or "").split("\n"):
        s = ln.strip()
        if not s:
            continue
        if _STATE_SENT.match(s):
            k += 1
        else:
            break
    return k


def _move_setup(case: dict, k: int) -> str | None:
    steps = _split_numbered(case.get("测试步骤"))
    exps = _split_numbered(case.get("预期结果"))
    if not (0 < k < len(steps) and k < len(exps) and len(steps) == len(exps)):
        return None
    pre = str(case.get("前置条件") or "").rstrip()
    nums = [int(x) for x in re.findall(r"^\s*(\d+)[.、]", pre, re.M)] or [0]
    setup = "；".join(steps[:k])
    case["前置条件"] = pre + f"\n{max(nums) + 1}. 已按以下操作进入待测状态：{setup}"
    case["测试步骤"] = _join_numbered(steps[k:])
    case["预期结果"] = _join_numbered(exps[k:])
    return f"前置状态 {k} 组移入前置条件：{setup[:60]}"


def fix_general_wording(cases: list[dict]) -> list[str]:
    """三类通用正文硬伤：拼接重复 / 前置状态错位 / 步骤预期 N:1。"""
    out: list[str] = []
    for c in cases:
        no = str(c.get("用例编号") or "")
        for col in _TEXT_COLS:
            raw = str(c.get(col) or "")
            if _DUP_CTRL.search(raw):
                fixed = _DUP_CTRL.sub(r"\1", raw)
                c[col] = fixed
                out.append(f"{no} 拼接重复：{col} {raw[:40]} → {fixed[:40]}")
        title = str(c.get("用例标题") or "")
        if any(m in title for m in _RESULT_ONLY):
            k = _leading_states(c.get("预期结果"))
            if k:
                msg = _move_setup(c, k)
                if msg:
                    out.append(f"{no} @{title[:22]}：{msg}")
        steps = _split_numbered(c.get("测试步骤"))
        exps = _split_numbered(c.get("预期结果"))
        if len(exps) == 1 and len(steps) > 1:
            c["测试步骤"] = _join_numbered(["；".join(steps)])
            out.append(f"{no} 步骤↔预期 {len(steps)}:1 → 1:1（原文合并，不新增断言）")
    return out


def apply_patches(cases: list[dict], patches: list[dict]) -> list[str]:
    """项目适配补丁：「用例编号+字段+原文→新文」，零项目词；set:true 整字段改写。"""
    out: list[str] = []
    for p in patches or []:
        no, field = str(p.get("case_id") or ""), str(p.get("field") or "")
        old, new = str(p.get("from") or ""), str(p.get("to") or "")
        if not (no and field) or (not old and not p.get("set")):
            out.append(f"{no or '?'} 补丁跳过：缺编号/字段，或空 from 未标 set:true")
            continue
        for c in cases:
            if str(c.get("用例编号") or "") != no:
                continue
            cur = str(c.get(field) or "")
            if p.get("set"):
                if cur != new:
                    c[field] = new
                    out.append(f"{no} 项目适配补丁：{field} 整字段改写")
            elif old in cur:
                c[field] = cur.replace(old, new)
                out.append(f"{no} 项目适配补丁：{field} {old} → {new}")
    return out


def _max_platform_no(cases: list[dict], wb) -> int:
    """全稿最大平台号（以工作簿为准，cases 与 wb 不同步也不撞号）。"""
    nums = [int(m.group(1)) for c in cases
            if (m := re.match(r"UI-(\d+)$", str(c.get("用例编号") or "")))]
    for ws in getattr(wb, "worksheets", ()) or []:
        if str(ws.cell(1, 1).value or "").strip() == "用例编号":
            nums += [int(m.group(1)) for r in range(2, ws.max_row + 1)
                     if (m := re.match(r"UI-(\d+)$",
                                       str(ws.cell(r, 1).value or "")))]
    return max(nums or [0])


def add_cases(cases: list[dict], additions: list[dict],
              wb=None, register=None) -> list[str]:
    """按配置整条追加新用例（内容在数据文件里）：落到模块 sheet 末尾，既有
    人读编号/平台号全部保持稳定，新平台号取全稿最大号续编；register 提供时
    登记新行 cell，让后续正文修复照常回写工作簿。
    """
    from core.agents.case_agent.case_ids import next_case_ids
    from core.agents.case_agent.spec_def import STANDARD_COLS

    out: list[str] = []
    for add in additions or []:
        module = str(add.get("module") or "")
        case = {k: v for k, v in dict(add.get("case") or {}).items()
                if k in STANDARD_COLS}
        if not module or not str(case.get("用例标题") or ""):
            continue
        case["用例编号"] = next_case_ids(
            wb, "UI", 1, also=[c.get("用例编号") for c in cases])[0]
        case["模块"] = module
        cases.append(case)
        if wb is not None and module in wb.sheetnames:
            ws = wb[module]
            ws.append([case.get(c) or "" for c in STANDARD_COLS])
            if register:
                register(case, ws, ws.max_row)
        out.append(f"{case['用例编号']} 新增用例（{module}）：{case['用例标题']}")
    return out


def register_clarifications(cases: list[dict], items: list[dict],
                            pending: list[dict], wb, sync=None) -> list[str]:
    """离线整改产出的口径类待澄清：必须在附加页写盘（菜单占位已按最大号
    续编）之后调用，否则会顶走既有占位编号。new_pending 续编 + 清单补行 +
    按标题片段把「口径见 T-xx」回写落点用例备注（sync 同步工作簿）。
    """
    from core.agents.case_agent import sheets_v32_delivery as _dv
    out: list[str] = []
    ws = wb["待澄清清单"] if "待澄清清单" in wb.sheetnames else None
    for it in items or []:
        frag = str(it.get("ref_title") or "")
        hits = [c for c in cases if frag and frag in str(c.get("用例标题") or "")]
        refs = "、".join(str(c.get("用例编号") or "") for c in hits)
        tid = _dv.new_pending(pending, str(it.get("question") or ""), refs)
        if ws is not None:
            ws.append((tid, str(it.get("question") or ""), refs))
        for c in hits:
            note = str(c.get("备注") or "")
            lead = str(it.get("note") or "")
            c["备注"] = (note + "；" if note else "") + f"{lead}口径见 {tid}"
            if sync:
                sync(c)
        out.append(f"{tid} 口径待澄清（{len(hits)} 条落点）："
                   f"{str(it.get('question') or '')[:40]}…")
    return out


__all__ = ["prompt_cases", "fix_preconditions", "fix_empty_template",
           "rewrite_notes", "merge_duplicate_pending", "redact_env_secrets",
           "fix_general_wording", "apply_patches", "add_cases",
           "register_clarifications", "PROMPT_RE"]
