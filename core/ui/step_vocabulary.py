"""UI 步骤白名单句式（step_vocabulary）。

为什么要有白名单：整套 UI 生成链路是「按句式翻译」的（core/ui/step_patterns），
句式之外的写法翻不出定位器，只能在脚本里留 TODO。于是「用例写得随便一点，
脚本就废一条」。把可翻译的句式固化成**可枚举的词表**，用例侧就能机械校验：

- 一条步骤 = 一个动作（`VOCAB_MULTI`：一句里出现两个动作词，断言只能挂到其中一个）
- 动作必须带操作对象（`VOCAB_NO_OBJECT`：「输入云F07017D」不知道往哪个框输入）
- 句式必须在词表内（`VOCAB_UNMAPPED`：翻不出定位器）
- 不许写不可判定的描述（`VOCAB_VAGUE`：「系统应正常工作」）

词表数据（默认动词/句式/不可判定词/环境等待正则）在 `step_lexicon`（数据册），
本模块只留校验逻辑。**两处必须同步**：新增一种动作，先在 lexicon 登记句式，
再补翻译分支；反之翻译器支持而这里没登记，会被误判成 UNMAPPED（2026-11-01
U4 归因实录：「将「X」设为Y」翻译器早支持、词表漏登记，整批被判缺对象）。
"""

from __future__ import annotations

import re

from core.ui.step_lexicon import (_STEP_OBJ_Q, STEP_ENV_RE, STEP_VAGUE,
                                  STEP_VOCAB, STEP_VERBS)

# 步骤序号前缀「1、」「2.」「3)」——校验前必须剥掉，否则句式永远匹配不上。
_STEP_NO = re.compile(r"^\s*\d+\s*[、.)）]\s*")
# 前导修饰词（「连续点击」「再次点击」）：修饰的是**同一个**动作，不算第二个动作。
_LEAD_MOD = re.compile(r"^(?:连续两次|连续|重复|再次|依次|快速|同时|手动|先|然后|接着|再|并)"
                       r"[\s，,、]*")

_QUOTED = _STEP_OBJ_Q

VERBS: tuple[str, ...] = STEP_VERBS
VOCAB: tuple[dict, ...] = STEP_VOCAB
_VAGUE = re.compile(STEP_VAGUE)
_ENV_STEP = re.compile(STEP_ENV_RE)

_COMPILED = tuple({**e, "rx": re.compile(e["re"])} for e in VOCAB)

# 词表外置（C3）：叠加文件 config/vocab_steps.json {"verbs": [...],
# "vocab": [{code,action,re}], "vague": [...]}。verbs/vague 追加；vocab 按
# code 覆盖或新增；坏正则不进词表。use("")（或无配置）= 内置默认，零变化。
_VERBS_DEFAULT = STEP_VERBS
_VOCAB_DEFAULT = STEP_VOCAB
_VAGUE_DEFAULT = STEP_VAGUE
_VAGUE_DEFAULT_GROUPED = ["(?:%s)" % _VAGUE_DEFAULT]


def use(project: str = "") -> None:
    """重载词表：内置默认 ⊕ config/vocab_steps.json，重建编译产物。"""
    global VERBS, VOCAB, _VAGUE, _COMPILED
    try:
        from core import project_config as _pc
        from core import registry_schema as _rs
        ov = _pc.load(project, "vocab_steps.json", None, cache=False) or {}
        errs = _rs.validate_vocab("steps", ov)
        if errs:
            import warnings
            warnings.warn("vocab_steps.json 有 %d 处不合规（首位：%s），"
                          "按空叠加处理" % (len(errs), errs[0]))
            ov = {}
    except Exception:                          # noqa: BLE001
        ov = {}
    verbs = list(_VERBS_DEFAULT)
    for v in ov.get("verbs") or []:
        v = str(v).strip()
        if v and v not in verbs:
            verbs.append(v)
    vocab, by_code = list(_VOCAB_DEFAULT), {
        e["code"]: i for i, e in enumerate(_VOCAB_DEFAULT)}
    for e in ov.get("vocab") or []:
        if not isinstance(e, dict) or not e.get("code"):
            continue
        item = {"code": str(e["code"]), "action": str(e.get("action") or "click"),
                "re": str(e.get("re") or "")}
        if e.get("assert_only"):
            item["assert_only"] = True
        try:
            re.compile(item["re"])
        except re.error:
            continue                           # 坏正则不进词表
        if item["code"] in by_code:
            vocab[by_code[item["code"]]] = item
        else:
            by_code[item["code"]] = len(vocab)
            vocab.append(item)
    VERBS, VOCAB = tuple(verbs), tuple(vocab)
    _VAGUE = re.compile("|".join(_VAGUE_DEFAULT_GROUPED
                                 + ["(?:%s)" % v for v in ov.get("vague") or []]))
    _COMPILED = tuple({**e, "rx": re.compile(e["re"])} for e in VOCAB)

__all__ = ["VOCAB", "VERBS", "check_step", "check_case", "mapped_ratio",
           "clean_step", "suggest", "iter_issues", "step_action"]


def clean_step(step) -> str:
    """剥掉「1、」序号与首尾空白——句式匹配必须从第一个字开始。"""
    return _STEP_NO.sub("", str(step or "")).strip().rstrip("。；;，,")


def _strip_mods(text: str) -> str:
    """剥前导修饰词（最多三轮）：「连续点击【提交】」→「点击【提交】」。"""
    for _ in range(3):
        new = _LEAD_MOD.sub("", text, count=1)
        if new == text:
            break
        text = new
    return text.strip()


def _verbs(text: str) -> list[str]:
    """按最长优先扫描动作词，命中的片段遮掉后继续扫（避免重复计数）。"""
    found: list[str] = []
    rest = text
    for verb in VERBS:
        while verb in rest:
            found.append(verb)
            rest = rest.replace(verb, "\0", 1)
    return found


def _match(step: str):
    """返回命中的句式条目；都没命中返回 None。"""
    for entry in _COMPILED:
        m = entry["rx"].match(step)
        if m:
            obj = (m.groupdict().get("obj") or "").strip()
            if obj or entry["code"] in ("REFRESH", "CLEAR", "RETURN", "RESIZE",
                                        "PREPARE", "LAUNCH"):
                return entry, m
    return None


def step_action(step) -> str:
    """单步的动作族（assert_only/click/fill/…，未命中白名单返回 ""）。

    筛选侧（ui_subset）要区分「动作步」与「查看步」：check_step 只报违规，
    合格步骤拿不到动作信息，这里补一个只读出口，避免倒查内部正则。
    """
    entry = _match(_strip_mods(clean_step(step)))
    return entry[0]["action"] if entry else ""


def check_step(step) -> list[dict]:
    """校验单步，返回 [{code, detail}]，空列表 = 合格。"""
    text = clean_step(step)
    if not text:
        return [{"code": "VOCAB_EMPTY", "detail": "空步骤"}]
    issues: list[dict] = []
    if _VAGUE.search(text):
        issues.append({"code": "VOCAB_VAGUE",
                       "detail": f"含不可判定描述：{_VAGUE.search(text).group(0)}"})
    if _ENV_STEP.match(text):
        issues.append({"code": "VOCAB_ENV",
                       "detail": "环境等待类步骤（会话过期/后台处理完成），应写进前置条件或归人工执行"})
        return issues
    verbs = _verbs(text)
    # 整句本身就是一句断言（「查看跳转后的页面地址」命中 VERIFY/assert_only）：
    # 里面的「跳转/查看」是在描述要看什么，不产生第二个动作。
    _whole = _match(_strip_mods(text))
    if _whole and _whole[0].get("assert_only"):
        return issues
    # 同一个动作重复出现（「在「备注」输入框输入」）不算两个动作，去重后再判；
    # 但**不同分句各带动词**（「点击菜单A，点击B」）是两个动作——去重会把它们
    # 合成一个、漏判成「缺对象」，链式翻译本来能逐句翻，先按 MULTI 提示拆句。
    distinct = list(dict.fromkeys(verbs))
    clauses = [c for c in re.split(r"[，,；;]", text) if c.strip()]
    if len(clauses) > 1 and sum(1 for c in clauses if _verbs(c)) >= 2:
        issues.append({"code": "VOCAB_MULTI",
                       "detail": f"一句含 {len(clauses)} 个分句动作，须拆成「一句一动作」"})
        return issues
    if len(distinct) >= 2:
        issues.append({"code": "VOCAB_MULTI",
                       "detail": f"一句含 {len(distinct)} 个动作"
                                 f"（{'、'.join(distinct)}），须拆成「一句一动作」"})
        return issues
    entry = _match(_strip_mods(text))
    if entry is None:
        if verbs:
            issues.append({"code": "VOCAB_NO_OBJECT",
                           "detail": f"动作「{verbs[0]}」缺少可定位的操作对象，"
                                     "如「在「车牌号」输入框输入「云F07017D」」"})
        else:
            issues.append({"code": "VOCAB_UNMAPPED",
                           "detail": "未命中白名单句式（动词开头 + 操作对象），"
                                     "如「点击【查询】」「查看「车牌号」」"})
    return issues


def check_case(case: dict) -> dict:
    """整条用例的粒度检查：{total, mapped, ratio, issues:[{step, code, detail}]}。"""
    from core.ui.automatable import split_steps

    steps = split_steps(case.get("测试步骤", []))
    issues: list[dict] = []
    mapped = 0
    for no, step in enumerate(steps, 1):
        got = check_step(step)
        if not got:
            mapped += 1
            continue
        for item in got:
            issues.append({"step": no, "text": clean_step(step)[:40], **item})
    total = len(steps)
    return {"total": total, "mapped": mapped,
            "ratio": round(mapped / total, 3) if total else 0.0,
            "issues": issues}


def mapped_ratio(case: dict) -> float:
    """单步可映射率（**严格**：一句多动作也不算合格），门禁报告用它。"""
    return check_case(case)["ratio"]


# 链式翻译能处理、但断言归属不精确的码：子集筛选时容忍，门禁报告时照报。
_CHAIN_OK = {"VOCAB_MULTI"}


def translatable_ratio(case: dict) -> float:
    """单步**可翻译**率（宽松版）：只要不是句式不认/缺对象/不可判定/环境等待，
    就认为翻译器能出语句。UI 子集筛选用它——一句两动作属于「写法待优化」，
    不该直接把用例踢出自动化，否则存量用例会被一刀切成「全部不可自动化」。
    """
    from core.ui.automatable import split_steps

    steps = split_steps(case.get("测试步骤", []))
    if not steps:
        return 0.0
    ok = 0
    for step in steps:
        codes = {i["code"] for i in check_step(step)}
        if not (codes - _CHAIN_OK):
            ok += 1
    return round(ok / len(steps), 3)


def suggest(step) -> str:
    """给不合格步骤一句改写建议，直接回给模型/用户，省得它猜。"""
    issues = check_step(step)
    if not issues:
        return ""
    code = issues[0]["code"]
    text = clean_step(step)
    if code == "VOCAB_MULTI":
        return "拆句：把每个动作单独写成一句，如「点击【查询】」+「查看「结果列表」」"
    if code == "VOCAB_NO_OBJECT":
        return "补对象：写明字段名/按钮名并加引号，如「在「车牌号」输入框输入「云F07017D」」"
    if code == "VOCAB_UNMAPPED":
        return "改句式：动词开头 + 操作对象，如「点击菜单「车辆查询」」「将「状态」设为启用」"
    if code == "VOCAB_VAGUE":
        return "换断言：写具体文案/数值/状态，如「提示「查询失败，请稍后重试」」"
    if code == "VOCAB_ENV":
        return "移前置：把环境等待写进「前置条件」，或标人工执行"
    return f"检查该步骤：{text[:30]}"


def iter_issues(cases: list[dict]) -> list[dict]:
    """整批粒度问题，带标题，供门禁汇总（只列前 N 条由调用方截断）。"""
    out: list[dict] = []
    for case in cases:
        res = check_case(case)
        for item in res["issues"]:
            out.append({"title": str(case.get("用例标题", ""))[:40], **item})
    return out
