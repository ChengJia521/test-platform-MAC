"""用例库召回：把「同场景、真跑通过」的历史用例当写法样例注入首轮指令。

为什么要这一层：`golden_cases` 早就攒了全绿用例，但读端只有 `kb_search` 工具——
模型想不起来调，库再大收益也是 0（同「打回口径从没被生成侧读过」那个坑）。

三条口径，缺一条就会帮倒忙：
1. **只召回全绿**。写入侧只收全绿 run（`kb_writeback`），但库里还有早期导入的
   手工数据，所以召回侧再判一次：有环境指纹（`env.run_id`）或「测试结果」明确
   通过才算。**没跑过的用例不能当范例**——那是把未经检验的写法复制一遍。
2. **样例只对齐写法，不减少覆盖**。模型看到「上次只有 5 条」很容易就只写 5 条，
   所以注入头必须写死这条纪律（同 lesson_inject 的「打回 ≠ 不测」）。
3. **零命中就返回空串**，提示词逐字不变——注入是增益，不是依赖。

为什么不进 system：按需求召回的内容每批都不同，进 system 会让缓存整片失效，
还挤占常驻体积闸；放首轮 user（与 lesson / 页面事实同层）。
"""

from __future__ import annotations

import os
import re

# 整段预算（字符）：样例是"参考"，不能挤掉需求正文与规则。超了从尾部丢。
BUDGET = 900
MAX_CASES = 6
# 相关性门槛：需求行与用例的 2-gram 余弦实测有效命中在 0.10 以上；
# 低门槛会召回"同模块但不同场景"的写法，反而误导。
MIN_SCORE = 0.10
# 需求行太多时只取前 N 行打分（性能；生成前这一步不该拖住首轮）。
MAX_LINES = 120

_GREEN = ("pass", "通过", "p", "ok", "true", "yes", "y")
_NUM = re.compile(r"^\s*(?:[（(]?\d+[)）、.]|[-*•])\s*")

_HEAD = ("## 本项目历史全绿用例（同类场景照这个写法；样例里没有的场景照样要写，"
         "不得因为样例少而少测）\n")


def enabled() -> bool:
    """环境开关：CASE_LIBRARY=0 一键停用（与 CASE_FEEDBACK 同风格）。"""
    return str(os.environ.get("CASE_LIBRARY", "") or "").strip().lower() not in (
        "0", "off", "false", "no")


def is_green(case: dict) -> bool:
    """这条历史用例有没有「真跑通过」的证据。

    证据优先取环境指纹：`kb_writeback` 只给全绿 run 写库，写进去的都带 run_id。
    早期手工导入的数据没有指纹，退而看「测试结果」列；两者都没有 → 不认
    （宁可少召回，也不能把没执行过的写法当范例）。
    """
    env = case.get("env")
    if isinstance(env, dict) and str(env.get("run_id") or "").strip():
        return True
    return str(case.get("测试结果") or "").strip().lower() in _GREEN


def _lines(text: str) -> list[str]:
    """需求切行：去掉编号与短引导行，作为相关性打分的粒度。"""
    out: list[str] = []
    for raw in str(text or "").splitlines():
        s = _NUM.sub("", raw.strip()).strip()
        if len(s) >= 6 and not s.endswith("：") and s not in out:
            out.append(s)
        if len(out) >= MAX_LINES:
            break
    return out


def _grams(text: str) -> set[str]:
    from core.generator.traceability import _grams as grams
    return grams(text)


def _cos(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / ((len(a) * len(b)) ** 0.5)


def candidates(project: str = "") -> list[dict]:
    """库里的全绿候选（含模块名与用例本体）；库读不出来就当没有。"""
    try:
        from core import kb_store
        data = kb_store.load_merged("golden_cases", project) or {}
    except Exception:  # noqa: BLE001  库坏了不该让生成起不来
        return []
    out: list[dict] = []
    for module, bucket in (data or {}).items():
        for case in ((bucket or {}).get("cases") or []):
            if not isinstance(case, dict):
                continue
            if case.get("kind") == "contract_ref":  # 点契约引用，非可执行金样例
                continue
            title = str(case.get("用例标题") or "").strip()
            expect = str(case.get("预期结果") or "").strip()
            # 只有标题没预期的条目对齐不了写法（历史导入数据里就有这种），跳过
            if len(title) < 4 or len(expect) < 4 or not is_green(case):
                continue
            out.append({"module": str(module), "title": title, "expect": expect})
    return out


def retrieve(requirement: str, project: str = "",
             limit: int = MAX_CASES) -> list[dict]:
    """按需求相似度取 top N（同标题去重）。返回带 score 的条目，降序。"""
    if not enabled():
        return []
    pools = candidates(project)
    if not pools:
        return []
    lines = [_grams(ln) for ln in _lines(requirement)]
    if not lines:
        return []
    scored: list[dict] = []
    for it in pools:
        # 只拿标题+预期打分：模块名里往往就写着需求的功能名（形如「A-XX查询」），
        # 拼进去会让该模块下**所有**用例都虚高命中，召回退化成「随机抽同模块用例」。
        g = _grams(f"{it['title']} {it['expect']}")
        best = max((_cos(g, ln) for ln in lines), default=0.0)
        if best < MIN_SCORE:
            continue
        scored.append({**it, "score": round(best, 3)})
    scored.sort(key=lambda x: -x["score"])
    out, seen = [], set()
    for it in scored:
        key = re.sub(r"\s+", "", it["title"])
        if key in seen:
            continue
        seen.add(key)
        out.append(it)
        if len(out) >= limit:
            break
    return out


def block(requirement: str, project: str = "") -> str:
    """渲染注入段；无可召回条目时返回空串（提示词逐字不变）。"""
    hits = retrieve(requirement, project)
    if not hits:
        return ""
    text = _HEAD
    for it in hits:
        # 预期压成单行再截：历史用例的预期常是多行步骤，原样贴会把注入段撑成一大片，
        # 而样例只需要「写到什么粒度」，不需要把老用例全文抄给模型。
        exp = re.sub(r"\s+", " ", it["expect"]).strip()
        if len(exp) > 80:
            exp = exp[:80] + "…"
        line = f"- 〔{it['module']}〕{it['title'][:40]} → 预期：{exp}"
        if len(text) + len(line) + 1 > BUDGET:
            break
        text += line + "\n"
    return text


def summary(hits: list[dict] | None = None, project: str = "",
            requirement: str = "") -> str:
    """一行日志：召回了几条、最高相关度多少（0 条也要说清，别让人以为没执行）。"""
    if hits is None:
        hits = retrieve(requirement, project)
    if not hits:
        return "未命中（库里没有与本次需求相关的全绿用例）"
    return (f"命中 {len(hits)} 条全绿用例做写法参考"
            f"（最高相关度 {hits[0]['score']}，模块：{'、'.join(sorted({h['module'] for h in hits}))[:60]}）")


__all__ = ["enabled", "is_green", "candidates", "retrieve", "block", "summary"]
