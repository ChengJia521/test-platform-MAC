"""CI 门禁的契约漂移维（从 ci_gate 拆出，保持单文件 ≤300 行）。

为什么独立成文件：这一维的取数方式与其余四维不同——它不跑任何东西，只读
两份契约文件做纯函数对比。拆开后 `ci_gate.evaluate` 仍是纯判定，两个文件
各自都能单测。

纪律（V3.2）：
- 没配本轮契约 → SKIP（明确标注，不冒充通过）；
- 有本轮契约但没基线 → no_baseline，**算失败**——没有基线时不许静默通过；
- 拿基线跟自身比永远「无漂移」，那种绿灯是假的，所以绝不这么比。
"""

from __future__ import annotations

import glob
import hashlib
import json
import os

__all__ = ["collect", "dim", "_discover"]

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _effective(points):
    from scripts.enum_ab_drift import is_placeholder_point
    return {str(p.get("id")): p for p in (points or [])
            if p.get("id") and not is_placeholder_point(p)}


def _fingerprint(effective):
    ids = sorted(effective)
    return hashlib.sha256("\n".join(ids).encode("utf-8")).hexdigest()


def _archive_drift(archive, live_path):
    """归档 points_frozen 与当前项目冻结点的差异。"""
    try:
        frozen = json.load(open(os.path.join(archive, "points_frozen.json"),
                                encoding="utf-8"))
        summary = json.load(open(os.path.join(archive, "summary.json"),
                                 encoding="utf-8"))
    except (OSError, ValueError) as e:
        return {"status": "error", "note": "归档契约读不到：%s" % e}
    cur = _effective(frozen)
    fp = _fingerprint(cur)
    recorded = str(summary.get("contract_fingerprint") or "")
    if not recorded or recorded != fp:
        return {"status": "drift", "apis": [{"id": "contract_fingerprint"}],
                "unit": "测试点", "archive": os.path.basename(archive),
                "summary": "归档契约指纹与 points_frozen 不一致"}
    project = str(summary.get("project") or "")
    if not project:
        return {"status": "no_baseline", "note": "归档 summary 缺 project，无法定位当前冻结"}
    try:
        state = json.load(open(live_path(project), encoding="utf-8"))
    except (OSError, ValueError):
        return {"status": "no_baseline", "note": "项目当前冻结点读不到"}
    base = _effective((state.get("frozen") or {}).get("points"))
    if not base:
        return {"status": "no_baseline", "note": "项目当前冻结为空"}
    diff = sorted(set(cur) ^ set(base))
    diff += sorted(k for k in set(cur) & set(base) if cur[k] != base[k])
    name = os.path.basename(archive)
    if diff:
        return {"status": "drift", "apis": [{"id": x} for x in diff],
                "unit": "测试点", "archive": name,
                "summary": "归档契约漂移（指纹 %s）" % fp[:12]}
    return {"status": "same", "apis": [], "unit": "测试点", "archive": name,
            "summary": "归档契约与当前冻结一致（指纹 %s）" % fp[:12]}


def _discover(root=None, live_path=None):
    """找最近一次 enum_ab_check 归档；多归档同秒无法唯一确定则返回歧义。"""
    root = root or ROOT
    pat = os.path.join(root, "data", "eval", "*", "enum_ab*")
    cands = []
    for d in glob.glob(pat):
        sp = os.path.join(d, "summary.json")
        pp = os.path.join(d, "points_frozen.json")
        if not (os.path.isdir(d) and os.path.isfile(sp) and os.path.isfile(pp)):
            continue
        try:
            s = json.load(open(sp, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if s.get("contract_fingerprint") and s.get("project"):
            cands.append((os.path.getmtime(sp), d, s))
    if not cands:
        return {"skip": True, "note": "未发现可用的归档契约（enum_ab_check 归档 points_frozen.json + summary.contract_fingerprint）"}
    cands.sort(key=lambda x: x[0], reverse=True)
    if len(cands) > 1 and abs(cands[0][0] - cands[1][0]) < 1e-6:
        names = ", ".join(os.path.basename(x[1]) for x in cands[:2])
        return {"skip": True, "note": "多归档并存无法唯一确定本轮（%s）；显式 --contract 归档目录或转写 --contract 可解除" % names}
    _, archive, _ = cands[0]
    if live_path is None:
        def live_path(project):
            return os.path.join(root, "data", "projects", project,
                                "review", "testpoints.json")
    return _archive_drift(archive, live_path)


def collect(cfg: dict) -> dict:
    """已归档契约（基线） vs 本轮新捕获契约（cfg.contract_current）。"""
    path = str(cfg.get("contract_current") or "").strip()
    if not path:
        return _discover(str(cfg.get("_root") or ROOT))
    if os.path.isdir(path):
        root = str(cfg.get("_root") or ROOT)
        return _archive_drift(path, lambda project: os.path.join(
            root, "data", "projects", project, "review", "testpoints.json"))
    from core.api import contract_drift as _cd
    from core.api import openapi_converge as _oc
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError) as e:         # noqa: BLE001
        return {"status": "error", "note": "新契约读不到：%s" % e}
    if isinstance(raw, dict) and raw.get("contract_fingerprint"):
        return _archive_drift(os.path.dirname(os.path.abspath(path)), lambda project: os.path.join(
            str(cfg.get("_root") or ROOT), "data", "projects", project,
            "review", "testpoints.json"))
    cur = (raw or {}).get("spec") or {}
    try:
        base = (_oc.load(cfg["project"]) or {}).get("spec") or {}
    except Exception:                          # noqa: BLE001  基线坏了按无基线处理
        base = {}
    return _cd.drift(base, cur)


def dim(drift: dict, cfg: dict) -> dict:
    """一条漂移快照 → 门禁维度条目（ok/skip/detail/threshold）。"""
    threshold = "漂移接口 ≤%s" % cfg["max_drift"]
    if drift.get("skip"):
        return {"key": "drift", "label": "契约漂移", "ok": True, "skip": True,
                "detail": drift.get("note", "已跳过"), "threshold": ""}
    if not drift:
        # 完全没采集到（快照里缺这一项）：不许当成「无漂移」放过去。
        return {"key": "drift", "label": "契约漂移", "ok": False,
                "detail": "未采集到契约对比结果", "threshold": threshold}
    status = str(drift.get("status") or "")
    if status == "error":
        ok, detail = False, str(drift.get("note") or "契约读取失败")
    elif status == "no_baseline":
        ok, detail = False, "没有契约基线（先跑一次捕获收敛出基线）"
    else:
        n = len(drift.get("apis") or [])
        ok = n <= int(cfg["max_drift"])
        detail = "%s（%d 个%s）" % (
            drift.get("summary") or "—", n, drift.get("unit") or "接口")
    return {"key": "drift", "label": "契约漂移", "ok": ok,
            "detail": detail, "threshold": threshold}
