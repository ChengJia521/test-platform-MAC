"""预期结果文案核对（任务1第二块）：可判定性 + 页面话术 vs 页面快照。

为什么单独一层：env_audit 核「取值」对不对环境枚举；本模块核「文案」——
预期结果写得能不能判定、话术页面上有没有。核对是**报告不是改写**：抽取有
句法模糊性，只报位置让人确认，结论由人下。

规则来源（吸收技能包精华，全部语言模式，零业务词）：
- 可判定性（V3.2 技能包 test_point_validation / checkpoint_format + 平台
  testcase-quality-gate 实测清单）：模糊表述（正常/合理/适当/流畅）、
  「操作成功」只说成功不说怎么算成功、「系统支持…」功能宣传句是需求复述
  不是验证点——这三类 PASS/FAIL 判不了，必须补可判定依据；
- 页面话术：预期里「提示/显示 + 「话术」」的字面量用页面快照三态核对
  （page_evidence.check）：miss 报出、none 如实标「未核对」——零快照项目
  不当 miss（没有事实就没有资格判别人错）。

零侦察项目：可判定性块照常能跑（它不依赖环境），页面话术块标「未核对」。
"""

from __future__ import annotations

import re

# 期望句切分：先剥「1、」编号再按句号/分号/换行拆（与 spec 的编号规范一致）。
_NUM_PREFIX = re.compile(r"^\s*\d+、\s*")
_SPLIT = re.compile(r"[。；\n]")
# 可判定性：模糊表述词（技能包实测清单）与功能宣传句。
_VAGUE = ("正常", "合理", "适当", "流畅")
_PROMO = re.compile(r"系统支持|界面展示|系统应正常|功能正常")
# 模糊句长度上限：技能包判定表里的模糊样例都是短句（「操作成功」「正常显示」），
# 长句含模糊词通常伴随具体证据（后半句给文案/数值），宁少报。
_VAGUE_MAX = 12
# 「只说成功」：整句就是（操作/运行/执行/提交/保存）成功，没有任何判定依据。
_SUCCESS_ONLY = re.compile(r"^(?:操作|运行|执行|提交|保存|设置)?成功[。]?$")
# 页面话术引导词：这些动词后面的引号内容是「页面应该出现的一行字」。
_LEAD = ("提示", "显示", "展示", "弹出", "反馈", "文案为")
_QUOTED = re.compile(r"「([^」]{2,30})」")
# 话术豁免：纯数字/日期时间是数据不是文案；字段名/枚举值由 env_audit 传入。
_DATA_ONLY = re.compile(r"^[\d\-:/.年月日时分秒~至]+$")
__all__ = ["audit", "summary", "lines"]


def _expect_sents(case: dict) -> list[str]:
    """预期结果的句列表（剥编号）。"""
    out: list[str] = []
    for raw in re.split(r"\n", str(case.get("预期结果") or "")):
        s = _NUM_PREFIX.sub("", raw).strip()
        if s:
            out.extend(x.strip() for x in _SPLIT.split(s) if x.strip())
    return out


def _concrete(sent: str) -> bool:
    """句子里有没有「具体性证据」：引号话术、数字/状态码、输入值提示。"""
    return bool(_QUOTED.search(sent) or re.search(r"\d", sent))


def audit(cases: list[dict], project: str, known: set[str] | None = None,
          opts: set[str] | None = None) -> dict:
    """一批用例 → 文案核对报告。

    known/opts 来自 env_audit 的侦察事实（字段名/枚举值），用于话术豁免。
    返回 {vague, promo, success_only, copy_off, copy_unchecked,
    checked, summary}。
    """
    known = known or set()
    opts = opts or set()
    res: dict = {"vague": [], "promo": [], "success_only": [],
                 "copy_off": [], "copy_unchecked": 0, "checked": 0,
                 "summary": ""}
    has_snapshot = True
    if str(project or "").strip():
        from core.ui import page_evidence as _pe
        has_snapshot = _pe.check("probe-sentinel", project) != "none"
    for case in cases:
        title = str(case.get("用例标题") or "")
        for sent in _expect_sents(case):
            # ① 可判定性（不依赖环境，所有项目都能跑）
            if _SUCCESS_ONLY.match(sent) or _SUCCESS_ONLY.match(
                    sent.rstrip("了")):
                res["success_only"].append({"sent": sent, "title": title})
                continue
            if _PROMO.search(sent):
                res["promo"].append({"sent": sent, "title": title})
                continue
            # 模糊句：含模糊词 + 无具体性证据 + 短句（长句通常后半句有实据）
            if any(w in sent for w in _VAGUE) and not _concrete(sent) \
                    and len(sent) <= _VAGUE_MAX:
                res["vague"].append({"sent": sent, "title": title})
                continue
            # ② 页面话术：引导词后的引号话术 vs 页面快照
            if not has_snapshot:
                continue
            for m in _QUOTED.finditer(sent):
                phrase = m.group(1).strip()
                if _skip_phrase(phrase, known, opts):
                    continue
                res["checked"] += 1
                from core.ui import page_evidence as _pe
                if _pe.check(phrase, project) == "miss":
                    res["copy_off"].append({"phrase": phrase, "title": title})
    res["vague"].sort(key=lambda r: r["title"])
    res["copy_off"] = _dedup(res["copy_off"], "phrase")
    res["summary"] = _summary(res)
    return res


def _skip_phrase(phrase: str, known: set[str], opts: set[str]) -> bool:
    """话术跳过规则（宁少报）：数据串、字段名、枚举值、包含关系都跳。"""
    if not phrase or _DATA_ONLY.match(phrase):
        return True
    if phrase in known or phrase in opts:
        return True
    return any((k in phrase or phrase in k) for k in known if len(k) >= 2) \
        or any((o in phrase) for o in opts)


def _dedup(rows: list[dict], key: str) -> list[dict]:
    seen: set[str] = set()
    out: list[dict] = []
    for r in rows:
        if r[key] not in seen:
            seen.add(r[key])
            out.append(r)
    return out


def _summary(res: dict) -> str:
    n_bad = len(res["vague"]) + len(res["promo"]) + len(res["success_only"])
    parts = []
    if n_bad:
        parts.append(f"预期可判定性待改 {n_bad} 处")
    if res["checked"] or res["copy_off"]:
        parts.append(f"话术核对 {res['checked']} 处、未命中快照 "
                     f"{len(res['copy_off'])} 处")
    if res["copy_unchecked"]:
        parts.append(f"{res['copy_unchecked']} 处无快照未核对")
    return "；".join(parts)


def summary(res: dict) -> str:
    return str(res.get("summary") or "")


def lines(res: dict, limit: int = 6) -> list[str]:
    """待核对明细行（自检表用）：措辞是「请人工核对」不是「错误」。"""
    out: list[str] = []
    for kind, label in (("vague", "表述模糊"), ("promo", "功能宣传句"),
                        ("success_only", "只说成功")):
        for r in res.get(kind) or []:
            if len(out) >= limit:
                out.append("…另有更多未逐条列出")
                return out
            out.append(f"预期「{r['sent'][:24]}」{label}，"
                       "请补可判定依据（PASS/FAIL 判不了）")
    for r in res.get("copy_off") or []:
        if len(out) >= limit:
            out.append("…另有更多未逐条列出")
            return out
        title = str(r.get("title") or "")[:24]
        out.append(f"话术「{r['phrase']}」未出现在页面快照，请人工核对"
                   + (f"（用例《{title}》）" if title else ""))
    return out
