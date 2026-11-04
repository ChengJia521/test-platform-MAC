# -*- coding: utf-8 -*-
"""降级产出的定点返修：只改门禁点名的那几条，一轮封顶（2026-11-01）。

为什么需要这一层：主模型路径靠 `write_cases` 的返回值带 `自查`，模型看到阻断
会自己返修（典型 3~4 轮）。降级链是**一次性生成**——`generate()` 拿一批 JSON 回来
就结束了，没有任何返修机会。实测降级产出 20 条里 16 条带格式残留（G5 句式 6 条、
G6 基础规则 10 条），能出东西但还不能直接拿去评审。

为什么不做「多轮返修」：降级模型本来就慢（实测 12.9s~184s 一次），多轮会把
「救回来的产出」重新拖到超时。所以这里**只做一轮**，且只提交被点名的条目，
返修失败就按原样落库——宁可格式有瑕疵，也不能因为返修把产出弄丢。

为什么只修「能定位到用例」的问题：G2（缺正向主路径）/G3（缺维度）是**模块级**
结论，改它们等于整批重写，一轮返修改不动也验不出来；这些留给正式门禁和报告页
如实报出，由人决定要不要重跑。这里只处理带 `title` 的条目级问题（G5 句式、
G6 基础规则、G1 编号）。

调用方约定（`graph._fallback_node`）：拿到 cases → 先 `repair.repair()` 机械自愈 →
再进来 → 返回的 cases 无论成败都必须落库。
"""

from __future__ import annotations

import json
import re
import time

from core.agents.case_agent import repair
from core.agents.case_agent.graph_util import parse_json_array as _parse

# 一轮最多改几条。实测 9 个阻断涉及 ~7 条，旧上限 6 会把第 7 条晾在门外。
MAX_TARGETS = 10
# 返修请求自己的超时上限。它比主生成快得多（只输出几条改写结果），
# 但也不能无限等——返修的定位是「顺手修一下」，不是关键路径。
REPAIR_TIMEOUT = 120
# 条目级问题的处理优先级。G6/G1 是硬结构（必填列、编号），改完就干净；
# G5 是句式（进自动化的前提），排在后面。
_RULE_ORDER = ("G6", "G1", "G5", "G2", "G3", "G4")

SYSTEM = """你是测试用例返修器。只做一件事：按「问题清单」修正给出的用例的**步骤与预期**。

输出格式（只输出 JSON 数组，数组外不要有任何文字、解释、代码块标记）：

[{"用例标题": "<与输入完全一致>",
  "步骤与预期": [{"步骤": "点击「查询」", "预期": "列表在 1 秒内刷新为本单轨迹"},
                {"步骤": "查看「轨迹列表」", "预期": "首行展示「已签收」状态"}]}]

**步骤与预期必须写成成对的数组**：数组有 N 个元素，代码就生成 N 步、N 条预期，
自动一一对应。不要自己写「1、2、3、」编号，不要写「测试步骤」「预期结果」字段。

规则（逐条遵守，违反任何一条不如不改）：
1. **保持原意**：只改问题点名的地方，业务动作、字段、数值、文案一字不动地保留。
2. **标题不许改**：`用例标题` 必须与输入完全一致（它是回填的定位键）。
3. **不编造**：需求没写的数值、文案、档位，写成「【待确认】」，不要猜一个填上。
4. **一句一动作**：每个「步骤」只允许一个动作，动词开头且带「」对象。照这些样子写：
   点击「查询」／在「运单号」输入框中输入「YT1234567890」／设置「配送方式」为「自提」／
   选择「近 7 天」／勾选「记住运单号」／清空「运单号」／查看「轨迹列表」／
   上传「身份证照片」／返回「轨迹查询页」。
   反例（一律不合规，禁止出现）：「输入运单号并点击查询」「打开订阅开关」「点击返回」。
   一句里两个动作 → 拆成两个数组元素，**各自的「预期」都要写**。
5. **预期可判定**：给具体文案或数值/状态，禁「正常」「合理」「成功显示」这类模糊表述。
6. **不改的用例不要输出**：只输出问题清单里点到的用例。"""


def _rank(issue: dict) -> int:
    code = str(issue.get("code") or "")
    return _RULE_ORDER.index(code) if code in _RULE_ORDER else len(_RULE_ORDER)


def targets(cases: list[dict], blocked: list[dict],
            limit: int = MAX_TARGETS) -> list[tuple[str, list[dict]]]:
    """按门禁阻断里的 `title` 定位到具体用例，返回 [(标题, [问题...])]。

    没有 `title` 或 `title` 对不上任何用例的阻断（G2/G3 模块级结论）会被丢掉——
    它们不是「改一条用例」能解决的，硬塞进返修只会让模型乱改。
    """
    known = {str(c.get("用例标题") or "").strip() for c in cases}
    picked: dict[str, list[dict]] = {}
    for issue in blocked or []:
        title = str(issue.get("title") or "").strip()
        if not title or title not in known:
            continue
        picked.setdefault(title, []).append(issue)
    ordered = sorted(picked.items(), key=lambda kv: min(_rank(i) for i in kv[1]))
    return ordered[:max(1, limit)]


def build_prompt(pairs: list[tuple[str, list[dict]]], cases: list[dict]) -> str:
    """拼返修请求。只放被点名的用例，不放整批——体积直接决定会不会再撞窗口。"""
    index = {str(c.get("用例标题") or "").strip(): c for c in cases}
    lines = []
    for title, issues in pairs:
        for it in issues:
            step = it.get("step")
            where = f"第{step}步：" if step else ""
            lines.append(f"- 「{title}」{where}{it.get('detail', '')}")
    payload = [index[t] for t, _ in pairs if t in index]
    return (
        "## 问题清单\n" + "\n".join(lines) + "\n\n"
        "## 待修用例（JSON）\n"
        + json.dumps(payload, ensure_ascii=False, indent=1)
        + "\n\n只输出修改后的用例 JSON 数组（标题保持不变）。"
    )


def _merge(cases: list[dict], fixed: list[dict]) -> tuple[list[dict], int, int]:
    """按标题回填。返回 (新用例列表, 改动条数, 对不上的条数)。"""
    pos = {str(c.get("用例标题") or "").strip(): i for i, c in enumerate(cases)}
    out = list(cases)
    changed = dropped = 0
    for item in fixed:
        if not isinstance(item, dict):
            continue
        title = str(item.get("用例标题") or item.get("title") or "").strip()
        i = pos.get(title)
        if i is None:
            # 模型擅自改了标题就回填不了。宁可丢弃也不按位置猜——位置一错
            # 就会把 A 的步骤写到 B 上，比不修更坏。
            dropped += 1
            continue
        patch = _patch_of(item)
        if not patch:
            continue
        merged = {**out[i], **patch}
        if merged != out[i]:
            out[i] = merged
            changed += 1
    return out, changed, dropped


def _patch_of(item: dict) -> dict:
    """把模型返回的一条转成「只覆盖步骤/预期」的补丁，拿不到就返回空。

    两处刻意收窄：
    - **只覆盖这两列**。返修只该动句式，标题/优先级/模块一旦被顺手改掉，
      评审根本看不出改了什么（而且它本来就看不到模型原始输出）。
    - **步骤与预期必须成对**。模型被要求输出 `步骤与预期` 数组，N 个元素就生成
      N 步 N 预期，从结构上消灭「4 步对 3 预期」。兼容旧格式时也强制先比条数，
      不等就直接放弃——实测正是这里出的问题（模型拆了步忘了补预期，越改越差）。
    """
    from core.agents.case_agent import repair as _rep

    pairs = item.get("步骤与预期") or item.get("pairs")
    if isinstance(pairs, list) and pairs:
        steps, exp = [], []
        for no, one in enumerate(pairs, 1):
            if not isinstance(one, dict):
                return {}
            step = str(one.get("步骤") or one.get("step") or "").strip()
            want = str(one.get("预期") or one.get("expected") or "").strip()
            if not step or not want:
                return {}
            steps.append(f"{no}、{step}")
            exp.append(f"{no}、{want}")
        return {"测试步骤": "\n".join(steps), "预期结果": "\n".join(exp)}

    steps = _rep.renumber(str(item.get("测试步骤") or item.get("steps") or ""))
    exp = _rep.renumber(str(item.get("预期结果") or item.get("expected") or ""))
    if steps and exp and len(steps.splitlines()) == len(exp.splitlines()):
        return {"测试步骤": steps, "预期结果": exp}
    return {}


def _entry_issues(cases: list[dict], kind: str) -> list[int]:
    """逐条数「条目级阻断」（带 title 的才算）。模块级结论（G2/G3）不计入。

    单条跑门禁会额外报 G2/G3（一个模块只有一条用例，永远缺维度），那些没有
    title，按 title 过滤掉正好；条目级问题（G5 句式、G6 基础规则）两种跑法一致。
    """
    from core.generator import gate

    counts = []
    for case in cases:
        try:
            blocked = gate.run_gate([case], kind).get("blocked") or []
        except Exception:  # noqa: BLE001  门禁坏了就当没改善，保留原文更安全
            counts.append(0)
            continue
        counts.append(sum(1 for b in blocked if b.get("title")))
    return counts


def _keep_only_better(original: list[dict], merged: list[dict],
                      kind: str) -> tuple[list[dict], int]:
    """逐条复检：改动后条目级问题必须**变少**才采用，否则回滚原文。

    两道闸，缺一不可：
    1. 门禁复检——实测出现过「返修说改好 4 条，阻断数一条没降」：模型把
       「打开订阅开关」改成「点击订阅开关」，动作变了、依然缺对象。
    2. 语义漂移——问题变少 ≠ 语义没变。实测把「等待轨迹更新」改成了
       「查看推送短信」：句式合规了、阻断也少了，但场景整个被换掉，评审根本
       看不出这条还在测什么。字符二元组重合度低于阈值即视为漂移，回滚原文
       （中英文都适用：合法改写会保留运单号/查询这类内容词，重合度够；
       换场景则两串文本几乎不共享二元组）。
    """
    before = _entry_issues(original, kind)
    after = _entry_issues(merged, kind)
    out = list(merged)
    reverted = 0
    for i, case in enumerate(merged):
        if i >= len(original) or case is original[i]:
            continue                       # 没动过的条目，原样保留
        if after[i] >= before[i]:
            out[i] = original[i]           # 没变少（含变多）→ 回滚
            reverted += 1
            continue
        if _drifted(original[i], case):
            out[i] = original[i]           # 阻断少了但场景换了 → 同样回滚
            reverted += 1
    return out, reverted


# 语义重合度阈值：合法改写（保留字段名/数值/文案）实测重合度 0.4+，
# 换场景（等待轨迹更新→查看推送短信）在 0.1 以下。取 0.25 留余量。
_DRIFT_RATIO = 0.25


def _bigrams(text: str) -> set[str]:
    s = re.sub(r"\s+", "", str(text or ""))
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) > 1 else {s} if s else set()


def _drifted(old: dict, new: dict) -> bool:
    """改动后的步骤+预期与原文的内容重合度过低 = 场景被换掉了。"""
    cols = ("测试步骤", "预期结果")
    a = " ".join(str(old.get(c) or "") for c in cols)
    b = " ".join(str(new.get(c) or "") for c in cols)
    ga, gb = _bigrams(a), _bigrams(b)
    if not ga or not gb:
        return False                       # 没有可比内容（空步骤）不判漂移
    inter = len(ga & gb)
    return inter / max(1, len(ga | gb)) < _DRIFT_RATIO


def repair_cases(cases: list[dict], kind: str = "", model: str = "",
                 chat=None, limit: int = MAX_TARGETS) -> dict:
    """跑一轮定点返修。

    返回 `{"cases": [...], "changed": n, "note": "..."}`。**任何失败都返回原用例**，
    调用方不需要判断，直接落库即可。
    """
    from core.agents.case_agent import tools_gate

    out = {"cases": cases, "changed": 0, "note": "", "elapsed": 0.0}
    if not cases:
        return out
    # 先机械自愈：编号/空行/预期对齐能确定性修掉的，不要占用模型的返修额度。
    fixed = repair.repair(cases)
    try:
        from core.generator import gate
        blocked = gate.run_gate(fixed, kind).get("blocked") or []
    except Exception as e:  # noqa: BLE001  门禁自身坏了就直接用自愈结果
        out.update(cases=fixed, note=f"门禁不可用（{type(e).__name__}），只做了格式自愈")
        return out

    pairs = targets(fixed, blocked, limit)
    if not pairs:
        why = "无条目级阻断" if blocked else "门禁通过"
        out.update(cases=fixed, note=f"{why}，未返修")
        return out

    if chat is None:
        from core.generator.case_generator import chat as _chat
        chat = _chat
    if not model:
        out.update(cases=fixed, note="未指定返修模型，跳过返修")
        return out

    prompt = build_prompt(pairs, fixed)
    t0 = time.time()
    try:
        body, _ = chat(model, [{"role": "system", "content": SYSTEM},
                               {"role": "user", "content": prompt}],
                       timeout=REPAIR_TIMEOUT)
    except Exception as e:  # noqa: BLE001
        out.update(cases=fixed, elapsed=round(time.time() - t0, 1),
                   note=f"返修请求失败（{type(e).__name__}），按原样落库")
        return out
    elapsed = round(time.time() - t0, 1)
    raw = ((body.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    if "_err" in body or not raw.strip():
        out.update(cases=fixed, elapsed=elapsed,
                   note=f"返修未返回内容（{str(body.get('_err'))[:60]}），按原样落库")
        return out
    data = _parse(raw)
    if not data:
        out.update(cases=fixed, elapsed=elapsed, note="返修结果无法解析，按原样落库")
        return out

    merged, changed, dropped = _merge(fixed, data)
    kept, reverted = _keep_only_better(fixed, merged, kind)
    accepted = changed - reverted
    note = f"返修 {len(pairs)} 条，复检通过 {accepted} 条"
    if reverted:
        note += f"（{reverted} 条复检没变好，已回滚原文）"
    if dropped:
        note += f"（{dropped} 条标题被改，未采用）"
    out.update(cases=kept, changed=accepted, elapsed=elapsed, note=note,
               targets=[t for t, _ in pairs])
    return out
