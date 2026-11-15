"""失败归因收敛 + 缺陷草稿导出：把 pytest 失败变成「该改什么、报给谁」。

分层（各管一段，不重复造轮子）：
- `failure_taxonomy.classify`：单条失败信息 → F/C/E/B/S + root + 修法（已存在）；
- 本模块 `categorize`：再收敛成用户口径的五类——
    定位层级 / 断言 / 用例缺陷 / 数据依赖 / 地图依赖
  （F/C → 定位层级；E/B → 断言；page-not-reached/precondition-gap → 用例缺陷；
  暂无数据/接口报错 → 数据依赖；地图 canvas → 地图依赖）；
- `diagnose_failures(run_dir)`：读 result.json + locator_fail_*.json，
  每条失败带上「定位来源层级」证据；`export_drafts` 一键出缺陷草稿
  （含截图引用、失败层级、修复建议），人只做确认不改写。
"""

from __future__ import annotations

import glob
import json
import os
import re

from core.ui import failure_taxonomy as _ft

CATGS = ("定位层级", "断言", "用例缺陷", "数据依赖", "地图依赖")

# 数据依赖的典型文案（真机证据：查无数据/接口报错，不是产品缺陷）
_DATA_WORDS = ("暂无", "接口报错", "查询失败", "无数据", "网络", "接口失败")
_MAP_ROOTS = ("map-canvas",)
_CASE_ROOTS = ("page-not-reached", "precondition-gap", "unimplemented",
               "name-extraction")
_LOC_ROOTS = ("select-container-role", "upload-panel-not-open", "table-locator",
              "ctx-miss")

# 「数据缺口」判定：断言要的那一行在未通过列表里根本不存在，页面给的是别的行
# → 数据文件没覆盖该场景，不是产品缺陷。locator_assert._expect_row 会写
# 【数据缺口】前缀；`这一行/实际行` 是判定前缀之前的旧脚本口径（run 210009 等）。
_DATA_GAP_WORDS = ("未通过列表里没有", "实际行")


def categorize(diag: dict) -> str:
    """classify 的产物 → 五类之一（给排工与缺陷草稿用）。"""
    root = str((diag or {}).get("root") or "")
    cls = str((diag or {}).get("cls") or "")
    why = str((diag or {}).get("why") or "")
    if root in _MAP_ROOTS:
        return "地图依赖"
    if root in _CASE_ROOTS:
        return "用例缺陷"
    if root in _LOC_ROOTS or cls in (_ft.F, _ft.C):
        return "定位层级"
    if any(w in why for w in _DATA_WORDS):
        return "数据依赖"
    if cls in (_ft.E, _ft.B):
        return "断言"
    return "定位层级" if cls == _ft.F else "断言"


def _fail_levels(run_dir: str, extra_dirs=None) -> dict:
    """locator_fail_*.json → {目标名: 层级信息}（失败即产物的证据）。

    extra_dirs：脚本目录等旁路目录。生成脚本把产物写在自己旁边（脚本目录），
    不在 run 目录里——只扫 run 目录会丢掉整条定位层级记录（实测 by_level 全空，
    归因就看不出「走了哪几层降级链」）。
    """
    out: dict[str, dict] = {}
    dirs = [run_dir] + [d for d in (extra_dirs or []) if d]
    for base in dirs:
        for path in glob.glob(os.path.join(base, "**", "locator_fail_*.json"),
                              recursive=True):
            try:
                data = json.load(open(path, encoding="utf-8"))
            except Exception:                      # noqa: BLE001
                continue
            key = str(data.get("target") or "")
            if key and key not in out:
                out[key] = {"file": os.path.relpath(path, run_dir),
                            "levels": data.get("levels") or [],
                            "screenshot": data.get("screenshot") or ""}
    return out


def _allure_failures(run_dir: str) -> list[dict]:
    """从 `report/allure-results` 取失败明细（真机唯一的逐条状态来源）。

    为什么必须走这里：`result.json` 只有 total/passed/failed 的**计数**，
    没有 `failures` 明细（2026-10-29 真机 run 210009 实测，该键根本不存在）。
    只读 result.json["failures"] 等于永远 0 条，缺陷推送就成了摆设。
    """
    from core.reporter import allure_lite
    rows = allure_lite.read_results(os.path.join(run_dir, "report", "allure-results"))
    out = []
    for r in rows:
        st = str(r.get("status") or "")
        if st not in ("failed", "broken"):
            continue
        msg = (r.get("statusDetails") or {}).get("message", "")
        out.append({"nodeid": str(r.get("name") or ""),
                    "message": " ".join(str(msg).split()),
                    "status": st,
                    "labels": [l.get("value") for l in (r.get("labels") or [])]})
    return out


def _shots_by_short(run_dir: str) -> dict:
    """`result.json["shot_details"]` 的键是完整 nodeid，失败明细的 name 是短的。"""
    try:
        data = json.load(open(os.path.join(run_dir, "result.json"), encoding="utf-8"))
    except Exception:                              # noqa: BLE001
        return {}
    return {str(k).rsplit("::", 1)[-1]: v
            for k, v in (data.get("shot_details") or {}).items()}


def load_failures(run_dir: str) -> list[dict]:
    """统一取失败明细：result.json 有 `failures` 就用它，否则读 allure。"""
    rj = os.path.join(run_dir, "result.json")
    raw: list[dict] = []
    if os.path.isfile(rj):
        try:
            raw = json.load(open(rj, encoding="utf-8")).get("failures") or []
        except Exception:                          # noqa: BLE001
            raw = []
    rows = raw or _allure_failures(run_dir)
    shots = _shots_by_short(run_dir)
    for it in rows:
        name = str(it.get("nodeid") or "")
        info = shots.get(name.rsplit("::", 1)[-1]) or {}
        if info.get("shot"):
            it.setdefault("screenshot", info["shot"])
    return rows


def is_data_gap(message: str) -> bool:
    """这条失败是不是「数据文件没覆盖该场景」而不是产品缺陷。"""
    msg = str(message or "")
    if "【数据缺口】" in msg:
        return True
    return all(w in msg for w in _DATA_GAP_WORDS)


def diagnose_failures(run_dir: str, project: str = "", extra_dirs=None) -> dict:
    """一个 run 目录 → 归因汇总。没有失败明细返回 {total: 0}。

    project 用于加载该项目的失败归因词表（config/vocab_failure.json，如自定义
    下拉字段名/上传入口词）；为空 = 纯通用判定。
    extra_dirs：旁路目录（脚本目录等），见 _fail_levels。
    """
    if not os.path.isdir(run_dir):
        return {"total": 0, "by_cat": {}, "items": []}
    _ft.use(project)
    rows = load_failures(run_dir)
    if not rows:
        return {"total": 0, "by_cat": {}, "items": []}
    levels = _fail_levels(run_dir, extra_dirs)
    items = []
    for f in rows:
        msg = str(f.get("message") or "")
        diag = _ft.classify(msg)
        cat = categorize(diag)
        element = str(diag.get("element") or "")
        item = {"case": str(f.get("nodeid") or ""), "cls": diag.get("cls"),
                "root": diag.get("root"), "category": cat,
                "element": element, "why": diag.get("why"),
                "fix": diag.get("fix")}
        if f.get("screenshot"):
            item["screenshot"] = str(f["screenshot"])
        # 数据缺口不是产品缺陷：推给开发只会把「补数据文件」变成「改代码」
        if is_data_gap(msg):
            item["category"] = "数据依赖"
            item["data_gap"] = True
        hit = levels.get(element)
        if hit:
            item["locator_levels"] = hit["levels"]
            item["screenshot"] = item.get("screenshot") or hit["screenshot"]
        # 漂移回捞（P1，借 Healenium 治愈台账）：库里探到过、这次真机报
        # 「页面上不存在」（B 类）→ 这句话八成被开发改了，记 _stale.json 待复采。
        # 只认「库里有」的文案：断言本来抄错的不算漂移，别淹台账。
        if diag.get("cls") == _ft.B and diag.get("expect") and project:
            try:
                from core.ui import state_facts as _sf
                if _sf.has(str(diag["expect"]), project):
                    _sf.mark_stale(project, str(diag["expect"]),
                                   case=str(f.get("nodeid") or ""))
                    item["drift_suspect"] = True
            except Exception:                     # noqa: BLE001  回捞是增益不是依赖
                pass
        items.append(item)
    by_cat: dict[str, int] = {c: 0 for c in CATGS}
    for it in items:
        by_cat[it["category"]] = by_cat.get(it["category"], 0) + 1
    by_level: dict[str, int] = {}
    for it in items:
        for ln in it.get("locator_levels") or []:
            lv = str(ln).split("->")[-1].split("(")[0].strip()
            by_level[lv] = by_level.get(lv, 0) + 1
    return {"total": len(items), "by_cat": {k: v for k, v in by_cat.items() if v},
            "by_level": by_level, "items": items}


def export_drafts(run_dir: str, out_dir: str = "", project: str = "") -> str:
    """缺陷草稿（markdown）写进 run 目录，返回文件路径。"""
    diag = diagnose_failures(run_dir, project)
    out = out_dir or run_dir
    os.makedirs(out, exist_ok=True)
    lines = ["# 缺陷草稿（自动生成，人工确认后提交）", "",
             "- 运行目录：%s" % run_dir,
             "- 失败 %d 条，归类：%s" % (
                 diag["total"],
                 "、".join("%s %d" % (k, v)
                           for k, v in sorted(diag["by_cat"].items())) or "无"),
             ""]
    for i, it in enumerate(diag["items"], 1):
        lines += ["## %d. %s" % (i, it["case"]), "",
                  "- 分类：%s（%s / %s）" % (it["category"], it["cls"],
                                             it["root"]),
                  "- 元素：%s" % (it["element"] or "—"),
                  "- 现象：%s" % (it["why"] or "—"),
                  "- 修复建议：%s" % (it["fix"] or "待人工分析")]
        if it.get("locator_levels"):
            lines.append("- 定位层级轨迹：%s" % "；".join(it["locator_levels"]))
        if it.get("screenshot"):
            lines.append("- 截图：%s" % it["screenshot"])
        lines.append("")
    path = os.path.join(out, "defect_drafts.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path
