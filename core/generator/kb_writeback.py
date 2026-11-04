"""执行结果回写知识库：让平台「越跑越准」的那一环。

此前的缺口：`golden_cases` 只有读端（生成时按关键词召回、evaluate_quality 比对），
**没有任何写入端**——真机跑通的好用例沉淀不下来，失败根因也不回流成生成约束，
准确率只能靠人工维护知识库。

两条回写线（与 `feedback_store` 的读端一一对应）：

| 来源 | 去处 | 作用 |
|---|---|---|
| 全绿 run 的用例 | golden_cases | 正面参考：同场景再来时照着这个写法 |
| 反复出现的失败根因 | review_feedback | 负面约束：走既有蒸馏链进首轮指令 |

准入为什么必须严：知识库一污染，后面每次生成都照着坏例子写，代价远大于少沉淀
几条。所以：① 只认**全绿** run（有失败时没有 nodeid↔用例的可靠映射，无法逐条
确认，宁可这轮不沉淀）；② 单条还要过质量准入（预期可判定、无未决待确认、
断言不是 TODO）；③ 同模块同标题不重复写；④ 每条带环境指纹（run_id + 侦察快照
时间），环境换了能识别过期；⑤ 失败根因同一根因出现 ≥N 次才写，偶发不污染。
"""

from __future__ import annotations

import os
import re
import time

MAX_PER_MODULE = 200            # 单模块金样例上限：知识库必须有界
_PENDING_ID = re.compile(r"T-\d{2,}")

__all__ = ["write_back", "golden_candidates", "failure_roots", "reject_reason",
           "enabled"]


def enabled(project: str = "") -> tuple[bool, int]:
    """项目开关与阈值：`config/kb_writeback.json` {enabled, min_repeat}。

    默认**开**：准入已经很严（只认全绿 + 可判定 + 无待确认），收益大于风险；
    不想要的项目把它设成 false 即可，不必改代码。
    """
    try:
        from core import project_config as _pc
        cfg = _pc.load(project, "kb_writeback.json", None) or {}
    except Exception:                        # noqa: BLE001
        cfg = {}
    if not isinstance(cfg, dict):
        cfg = {}
    on = cfg.get("enabled", True)
    try:
        repeat = max(1, int(cfg.get("min_repeat", 2)))
    except (TypeError, ValueError):
        repeat = 2
    return bool(on), repeat


def _read_json(path: str):
    try:
        import json
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _blob(case: dict) -> str:
    return " ".join(str(case.get(k) or "") for k in
                    ("用例标题", "测试步骤", "预期结果"))


def reject_reason(case: dict) -> str:
    """单条用例能不能进金样例：返回空串=可以，否则是拒收原因。

    拒收条件都对得上「跑绿不代表跑对」：步骤没有、预期是空话、断言还没补、
    或还挂着未决的待确认——这种用例进知识库等于教模型写坏例子。
    """
    if not str(case.get("测试步骤") or "").strip():
        return "无测试步骤"
    exp = str(case.get("预期结果") or "").strip()
    if len(exp) < 4:
        return "预期为空或过短"
    if "TODO" in exp.upper():
        return "断言仍是 TODO"
    mark = str(case.get("备注") or "") + " " + _blob(case)
    if "待确认" in mark or "待产品确认" in mark or _PENDING_ID.search(mark):
        return "存在未决的待确认"
    return ""


def golden_candidates(cases: list[dict]) -> tuple[list[dict], list[tuple[str, str]]]:
    """按模块分组筛出可沉淀用例：返回 (通过的用例, [(标题, 拒收原因)])。"""
    ok: list[dict] = []
    skipped: list[tuple[str, str]] = []
    for c in cases or []:
        if not isinstance(c, dict):
            continue
        title = str(c.get("用例标题") or "").strip()
        if not title:
            skipped.append(("（无标题）", "缺用例标题"))
            continue
        why = reject_reason(c)
        if why:
            skipped.append((title, why))
            continue
        ok.append(c)
    return ok, skipped


def failure_roots(run_dir: str, project: str = "") -> dict[tuple[str, str], dict]:
    """失败明细 → {(类别, 根因): {n, why, fix}}（没有失败返回空 dict）。"""
    try:
        from core.ui import defect_draft as _dd
        diag = _dd.diagnose_failures(run_dir, project)
    except Exception:                        # noqa: BLE001  归因坏了不该挡回写
        return {}
    out: dict[tuple[str, str], dict] = {}
    for it in diag.get("items") or []:
        key = (str(it.get("category") or "其他"),
               str(it.get("root") or "未归类"))
        slot = out.setdefault(key, {"n": 0,
                                    "why": str(it.get("why") or ""),
                                    "fix": str(it.get("fix") or "")})
        slot["n"] += 1
    return out


def _env_stamp(project: str, run_dir: str, result: dict) -> dict:
    """环境指纹：这条金样例是在哪个 run、哪份侦察快照下跑通的。"""
    recon = ""
    try:
        from core.generator import env_audit as _ea
        recon = str((_ea.snapshot(project) or {}).get("at") or "")
    except Exception:                        # noqa: BLE001
        pass
    return {"run_id": str(result.get("run_id")
                          or os.path.basename(os.path.normpath(run_dir))),
            "captured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "recon_at": recon}


def _cases_of(result: dict, run_dir: str) -> list[dict]:
    """本次执行用的用例文件：result.json 记的路径优先，归档副本兜底。"""
    from core.agents.case_agent import spec_io
    cands = [str(result.get("case_file") or ""),
             os.path.join(run_dir, "input.xlsx")]
    for p in cands:
        if p and os.path.isfile(p):
            try:
                return spec_io.read_workbook(p)
            except Exception:                # noqa: BLE001  读不了就试下一个
                continue
    return []


def _write_golden(project: str, cases: list[dict], stamp: dict,
                  max_per_module: int, dry_run: bool = False) -> dict:
    from core import kb_store
    from core.agents.case_agent.spec_def import MODULE_KEY
    data = kb_store.load_own("golden_cases", project) or {}
    if not isinstance(data, dict):
        data = {}
    added, skipped = 0, []
    for c in cases:
        module = str(c.get(MODULE_KEY) or "未分模块")
        bucket = data.setdefault(module, {"cases": []})
        items = bucket.setdefault("cases", [])
        exist = {str(x.get("用例标题") or "") for x in items}
        if c["用例标题"] in exist:
            skipped.append((c["用例标题"], "已存在"))
            continue
        if len(items) >= max_per_module:
            skipped.append((c["用例标题"], "该模块已达上限"))
            continue
        items.append({"用例标题": c["用例标题"],
                      "测试步骤": c.get("测试步骤", ""),
                      "预期结果": c.get("预期结果", ""),
                      "优先级": c.get("优先级", ""),
                      "env": dict(stamp)})
        added += 1
    if added and not dry_run:
        kb_store.save_kb("golden_cases", project, data)
    return {"added": added, "skipped": skipped}


def write_back(run_dir: str, project: str = "", min_repeat: int = 2,
               max_per_module: int = MAX_PER_MODULE,
               dry_run: bool = False) -> dict:
    """一个 run 目录 → 回写知识库。返回 {ok, golden, feedback, reason}。

    幂等：同标题的用例不重复写；同 root 的反馈按理由文本去重，重复调用不叠加。
    dry_run=True：只算「会写什么」，一个字节都不落盘（CLI 默认走这条）。
    """
    from core import kb_store
    from core.generator import feedback_store as _fb

    res: dict = {"ok": False, "golden": {"added": 0, "skipped": [], "reason": ""},
                 "feedback": {"added": 0, "roots": {}}, "reason": ""}
    if not os.path.isdir(run_dir):
        res["reason"] = "run 目录不存在"
        return res
    result = _read_json(os.path.join(run_dir, "result.json")) or {}
    if not result:
        res["reason"] = "缺 result.json（该次执行可能被中断）"
        return res
    project = str(project or result.get("project") or "")
    stamp = _env_stamp(project, run_dir, result)

    failed = int(result.get("failed") or 0)
    total = int(result.get("total") or 0)
    if failed:
        res["golden"]["reason"] = (
            f"本次 {failed}/{total} 条失败：失败清单与用例表没有可靠映射，"
            "无法逐条确认通过，本轮不沉淀金样例")
    elif not total:
        res["golden"]["reason"] = "本次 0 条执行结果，无可沉淀"
    else:
        cases = _cases_of(result, run_dir)
        if not cases:
            res["golden"]["reason"] = "找不到本次的用例文件（case_file/input.xlsx）"
        else:
            ok, skipped = golden_candidates(cases)
            got = _write_golden(project, ok, stamp, max_per_module, dry_run)
            res["golden"] = {"added": got["added"],
                             "skipped": skipped + got["skipped"],
                             "reason": ""}

    roots = failure_roots(run_dir, project)
    seen = {str(x.get("reason") or "")
            for x in (kb_store.load_own("review_feedback", project) or [])}
    for (cat, root), info in roots.items():
        n = int(info.get("n") or 0)
        if n < max(1, int(min_repeat)):
            continue
        reason = (f"{cat}类场景在真机上反复因「{root}」失败（{n} 次）；"
                  f"这类步骤写法要满足：{info.get('fix') or info.get('why') or '先补足前置条件与等待'}")
        if reason in seen:
            continue
        if not dry_run:
            _fb.add_feedback(title=f"{cat}·{root}", reason=reason, project=project)
        seen.add(reason)
        res["feedback"]["added"] += 1
        res["feedback"]["roots"][f"{cat}·{root}"] = n

    res["ok"] = bool(res["golden"]["added"] or res["feedback"]["added"]
                     or not res["golden"]["reason"])
    return res
