"""写盘前的抢救与跨线程暂存（从 tools_io 拆出，2026-12-14 第三轮返工）。

两件事都属于「落库那一刻的兜底」，与工具参数解析无关：
1. `split_by_gate`：检查点三问拦全批时逐条分拣，能过的落盘、不过的留档（不许静默丢）；
2. 大纲编号的进程级暂存：ToolNode 在线程池里跑工具，read_chapter 写的 ContextVar
   到 write_cases 那个线程读不到，只能靠这份兜底。
"""

from __future__ import annotations

import threading

from core.agents.case_agent.tools_context import current_job
from core.generator.checkpoint_lint import check_one

__all__ = ["split_by_gate", "note_outline", "read_outline",
           "unit_name", "dropped_rows", "ensure_outline", "dup_pairs", "dup_row",
           "drift_row", "outline_text"]

# shortcut: 进程内假定一次只跑一个生成任务；并发多项目时后者会覆盖前者，
# 要支持并发就改成按 project 分键。
_OUTLINE: list[str] = []
# 本次生成已见到的章节范围（按项目累积）：分批各自只报自己那批的 scope_keys，
# 后一批不能把前一批的 TP 覆盖掉（2026-12-14 C 组 TP 27/10 漂移）。
_OUTLINE_SCOPE: dict[str, list[str]] = {}
_LOCK = threading.RLock()


def reset_outline_scope(project: str = "") -> None:
    """开始新生成任务前清掉上一轮累积的章节范围与进程级大纲兜底。"""
    with _LOCK:
        _OUTLINE.clear()
        if project:
            _OUTLINE_SCOPE.pop(project, None)
        else:
            _OUTLINE_SCOPE.clear()
        job = current_job()
        if job is not None:
            with job.lock:
                job.outline_scope.clear()


def split_by_gate(cases: list[dict]) -> tuple[list[dict], list[dict]]:
    """按检查点三问逐条判：能过的留下，不过的连原因一起留档。"""
    keep, drop = [], []
    for c in cases or []:
        if not isinstance(c, dict):
            continue
        issues = check_one(c)
        if not issues:
            keep.append(c)
            continue
        drop.append({"id": str(c.get("用例编号") or c.get("用例标题") or "?")[:60],
                     "title": str(c.get("用例标题") or "")[:40],
                     "why": "；".join(f"[{i['rule']}]{i['why']}" for i in issues[:3])})
    return keep, drop


def note_outline(ids: list[str] | None) -> None:
    vals = [x for x in (ids or []) if x]
    with _LOCK:
        job = current_job()
        if job is not None:
            with job.lock:
                job.outline[:] = vals
            return
        _OUTLINE[:] = vals


def read_outline(box: dict) -> list[str]:
    """有任务时以 job.outline 为准（缺失才看 box）；离线才回落进程级兜底。"""
    job = current_job()
    if job is not None:
        with job.lock:
            if job.outline:
                return list(job.outline)
        return [x for x in ((box or {}).get("outline") or []) if x]
    got = [x for x in ((box or {}).get("outline") or []) if x]
    if got:
        return got
    with _LOCK:
        return list(_OUTLINE)


def unit_name(m: dict) -> str:
    """单元名 + 分片标记，形如「授权（2of3）：失败」。"""
    parts = int(m.get("parts") or 1)
    return (str(m.get("unit") or "未命名单元")
            + (f"（{m.get('part')}of{parts}）" if parts > 1 else "")
            + f"：{m.get('why') or '未产出'}")


def dropped_rows(meta: dict) -> list[tuple[str, str]]:
    """整批被拦后单条留档的用例：不落盘但不能消失（2026-12-14 返工 1）。"""
    drop = [d for d in (meta.get("dropped_cases") or []) if isinstance(d, dict)]
    if not drop:
        return []
    detail = "；".join(f"{d.get('id')}（{d.get('why')}）" for d in drop[:8])
    return [("未落盘用例", f"{len(drop)} 条未过检查点三问，已留档未写入：{detail}"
                          + ("…" if len(drop) > 8 else "")
                          + "。改完标题/预期后单独提交")]


def ensure_outline(project: str, scope_keys: list[str] | None) -> list[str]:
    """本次勾选章节的测试点大纲：每次按范围全量重算并登记。

    老写法只在「没登记」时算一次，而 read_chapter 每读一章就 `set_outline` 覆盖一次，
    大纲于是等于**最后读到的那一章**——同一次生成换条调用路径就从 6 条变 1 条
    （2026-12-14 r6a/r6c 实测）。现在按勾选章节顺序重算整套、统一编号 TP-01…，
    同章节同输入结果稳定，覆盖校验对着整套点说话。
    """
    try:
        from core import kb_store
        from core.generator import test_outline as _to
        ch = kb_store.load_kb("prd_baseline_chapters", project) or {}
        keys = [str(k) for k in (scope_keys or []) if str(k).strip()]
        if project and keys:
            job = current_job()
            with _LOCK:
                if job is not None:
                    with job.lock:
                        for k in keys:
                            if k not in job.outline_scope:
                                job.outline_scope.append(k)
                        keys = list(job.outline_scope)
                else:
                    seen = _OUTLINE_SCOPE.setdefault(project, [])
                    for k in keys:
                        if k not in seen:
                            seen.append(k)
                    keys = list(seen)
        body = {k: v for k, v in ch.items() if not (v or {}).get("title_only")}

        def _ids(ks):
            out: list[str] = []
            for k in ks:
                text = str((ch.get(k) or {}).get("text") or "")
                out += [str((p or {}).get("id") or "") for p in _to.build(text, str(k))]
            return out

        ids = _ids(keys) if keys else []
        # 范围只命中 1 章却登记了整套章节时，说明 scope 传窄了（C 组 r2 实测 TP 6 vs 27）：
        # 按全章节重算，至少保证同一次「全章节生成」TP 数不随调用路径变。
        if keys and len(keys) < 2 and len(body) >= 2:
            ids = _ids(list(body))
        ids = [f"TP-{i:02d}" for i in range(1, len([i for i in ids if i]) + 1)]
        try:
            from core.generator import rule_ledger as _rl
            ids += _rl.contract_ids(project)
        except Exception:  # noqa: BLE001 无规则清单不影响大纲
            pass
        if ids:
            note_outline(ids)
    except Exception:  # noqa: BLE001  算不出大纲不该挡落库
        return []
    return read_outline({})


def _title_key(c: dict) -> str:
    t = str(c.get("用例标题") or "")
    for ch in " 	【】[]()（）:：，,。.、":
        t = t.replace(ch, "")
    return t


def dup_pairs(cases: list[dict]) -> list[tuple[str, str]]:
    """跨批疑似重复：标题归一化后同题，或步骤操作对象高度重合（返工 3）。

    只报不删：重复与否要看评审上下文，删错比多一条更贵。
    """
    from core.generator.chain_dup import semantic_dup, scene_key
    seen: dict[str, str] = {}
    keys: list[tuple[str, tuple, set]] = []
    prev_cases: list[tuple[str, dict]] = []
    out: list[tuple[str, str]] = []
    for c in cases or []:
        if not isinstance(c, dict):
            continue
        cid = str(c.get("用例编号") or c.get("用例标题") or "?")[:24]
        k = _title_key(c)
        if k and k in seen:
            out.append((seen[k], cid))
            prev_cases.append((cid, c))
            continue
        if k:
            seen[k] = cid
        hit = next((pid for pid, pc in prev_cases
                    if semantic_dup(pc, c)), None)
        if hit:
            out.append((hit, cid))
            prev_cases.append((cid, c))
            continue
        try:
            sk = scene_key(c)
        except Exception:  # noqa: BLE001  取不到场景就不比
            prev_cases.append((cid, c))
            continue
        objs = set(sk[2] or ())
        for prev_id, prev_obj in keys:
            if objs and prev_obj and len(objs & prev_obj) >= 2 and sk[0][:2] == prev_id[:2]:
                out.append((prev_id, cid))
                break
        else:
            keys.append((cid, objs))
        prev_cases.append((cid, c))
    return out


def dup_row(cases: list[dict]) -> tuple[str, str] | None:
    """自检页「疑似重复」一行：0 对也写（「判重行在页」才可核对）。"""
    pairs = dup_pairs(cases)
    if not pairs:
        return ("疑似重复", f"0 对（去重前 {len(cases)} 条 / 去重后 {len(cases)} 条）")
    detail = "；".join(f"{a}≈{b}" for a, b in pairs[:8]) + ("…" if len(pairs) > 8 else "")
    return ("疑似重复", f"{len(pairs)} 对（去重前 {len(cases)} 条 / 去重后 "
                       f"{len(cases) - len(pairs)} 条）：{detail}")


def drift_row(cases: list[dict]) -> tuple[str, str]:
    """自检页「两轮漂移率」：基线由 TESTPLATFORM_DRIFT_BASELINE 指上一轮 xlsx。

    没有基线就如实写「未设基线」，不拿本批自比冒充两轮——那样永远是 0%。
    """
    import os
    from core.generator import case_dedup
    path = str(os.environ.get("TESTPLATFORM_DRIFT_BASELINE") or "").strip()
    if not path:
        return ("两轮漂移率", "未设基线（TESTPLATFORM_DRIFT_BASELINE=上一轮交付稿 xlsx）")
    try:
        from core.agents.case_agent import spec_io
        base = spec_io.read_workbook(path)
        d = case_dedup.drift(base, cases)
    except Exception as e:  # noqa: BLE001  基线读不到不影响交付，只该在页上说清
        return ("两轮漂移率", f"基线读取失败（{type(e).__name__}: {e}）")
    if not d["compared"]:
        return ("两轮漂移率", "无可对齐编号（两轮没有同号用例）")
    return ("两轮漂移率",
            f"{d['compared']} 条同号可比：标题漂移 {d['title_drift']} 条"
            f"（{d['drift_rate']:.0%}）、场景指纹漂移 {d['fp_drift']} 条"
            f"（{d['fp_rate']:.0%}）；场景 ID 稳定命中 {d.get('stable_id_matched', 0)} 条；"
            "只报不删")


def outline_text(meta: dict) -> str:
    """大纲行（返工 3）：TP 总 N / 已覆盖 M / 未展开清单（返工 3 要求这三段都在）。"""
    if not meta.get("outline_registered"):
        return "未登记：本次 read_chapter 没有产出测试点，覆盖校验未生效"
    total = meta.get("outline_total")
    missing = [str(x) for x in (meta.get("outline_missing") or [])]
    if total is None:
        return ("未展开 %d 个：%s" % (len(missing), "、".join(missing[:10]))) if missing \
            else "全部测试点都有用例覆盖"
    total = int(total)
    return "TP 总 %d / 已覆盖 %d / 未展开 %d%s" % (
        total, total - len(missing), len(missing),
        ("：" + "、".join(missing[:10]) + ("…" if len(missing) > 10 else "")) if missing else "")
