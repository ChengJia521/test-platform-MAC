"""UI 跑批收尾的自动分析落盘（V3.2 配套能力：判完自动沉淀）。

为什么接进收尾而不是靠人工跑 scripts/diagnose_failures.py：
归因工具都在（failure_taxonomy 五类定性、defect_draft 缺陷草稿），但一直是
手动脚本——真机跑完往往直接看报告页红绿，归因文件从没自动落过盘。挂到
_finalize_run 收尾（与 _kb_writeback 并列），跑完即产出三份文件：

    runs/<run_id>/failure_analysis.json   逐条失败 F/C/E/B/S + 五类 + 根因聚类
    runs/<run_id>/defect_drafts.md        缺陷草稿（人工确认后提交，不改写）
    runs/<run_id>/progress-report.md      会话进度报告（总数/通过率/失败清单）

红线：纯只读分析 + 落文件，不改执行结论、不改 result.json 的计数口径；
任何异常静默跳过（增益不是依赖）。失败知识回灌已由 kb_writeback 承担
（config/kb_writeback.json 开关，默认可关），这里不重复实现第二套。
"""

from __future__ import annotations

import json
import os

# 进度报告最多列的失败明细条数（全部失败在 failure_analysis.json 里）
_MAX_ROWS = 30


def _progress_report(run_dir: str, analysis_file: str = "") -> str:
    """会话进度报告：不用翻 allure HTML 就能一眼看到跑到哪、卡在哪。"""
    from core.reporter import allure_lite
    results = allure_lite.read_results(
        os.path.join(run_dir, "report", "allure-results"))
    s = allure_lite.summarize(results)
    cats: dict[str, int] = {}
    rows: list[dict] = []
    if analysis_file and os.path.isfile(analysis_file):
        try:
            with open(analysis_file, encoding="utf-8") as f:
                diag = json.load(f)
            cats = diag.get("by_cat") or {}
            rows = diag.get("items") or []
        except Exception:                              # noqa: BLE001
            cats, rows = {}, []
    lines = ["# 执行进度报告（自动生成）", "",
             "- 总数 %d：通过 %d / 失败 %d / 错误 %d / 跳过 %d"
             % (s.get("total", 0), s.get("passed", 0), s.get("failed", 0),
                s.get("broken", 0), s.get("skipped", 0))]
    if s.get("total"):
        rate = s.get("passed", 0) / s["total"] * 100
        lines.append("- 通过率：%.1f%%" % rate)
    if cats:
        lines.append("- 失败归类：%s" % "、".join(
            "%s %d" % (k, v) for k, v in sorted(cats.items())))
    failed = [r for r in results if r.get("status") in ("failed", "broken")]
    if failed:
        lines += ["", "## 失败清单（前 %d 条）" % _MAX_ROWS, "",
                  "| 用例 | 状态 | 归类 | 一句话原因 |", "|---|---|---|---|"]
        why_of = {str(it.get("case") or ""): it for it in rows}
        for r in failed[:_MAX_ROWS]:
            name = str(r.get("name") or "")
            it = why_of.get(name) or why_of.get(name.rsplit("::", 1)[-1]) or {}
            msg = " ".join(str((r.get("statusDetails") or {}).get("message", ""))
                           .split())
            lines.append("| %s | %s | %s | %s |"
                         % (name[:44], r.get("status"),
                            it.get("category") or "—",
                            (it.get("why") or msg)[:80]))
        if len(failed) > _MAX_ROWS:
            lines.append("")
            lines.append("…其余 %d 条见 failure_analysis.json"
                         % (len(failed) - _MAX_ROWS))
    path = os.path.join(run_dir, "progress-report.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


def post_analysis(run_dir: str, project: str = "") -> dict:
    """一次 run 目录 → 三份分析文件。返回 {文件名: 相对 run 目录的路径}。

    没有失败时只出进度报告（缺陷草稿空着没有意义）；全部异常静默跳过。
    """
    paths: dict[str, str] = {}
    analysis_file = ""
    try:
        from core.ui import defect_draft as dd
        diag = dd.diagnose_failures(run_dir, project, extra_dirs=_script_dir(run_dir))
        if diag.get("total"):
            analysis_file = os.path.join(run_dir, "failure_analysis.json")
            with open(analysis_file, "w", encoding="utf-8") as f:
                json.dump(diag, f, ensure_ascii=False, indent=1)
            paths["failure_analysis"] = "failure_analysis.json"
            draft = dd.export_drafts(run_dir, project=project)
            paths["defect_drafts"] = os.path.relpath(draft, run_dir)
    except Exception as e:                     # noqa: BLE001  增益不是依赖
        print("[run-report] 失败分析跳过：%s: %s" % (type(e).__name__, e))
    try:
        paths["progress_report"] = "progress-report.md"
        _progress_report(run_dir, analysis_file)
    except Exception as e:                     # noqa: BLE001
        paths.pop("progress_report", None)
        print("[run-report] 进度报告跳过：%s: %s" % (type(e).__name__, e))
    _cleanup_locator_fail(run_dir)   # 归因已落盘，定位产物别再堆在脚本目录
    return paths


def _script_dir(run_dir: str) -> list[str]:
    """本次执行的脚本目录（定位失败产物 locator_fail_*.json 的落点）。

    脚本由生成器归档在 `scripts/ui/` 下，不在 run 目录里——产物写在脚本旁边，
    只扫 run 目录会丢掉定位层级记录。
    """
    try:
        with open(os.path.join(run_dir, "result.json"), encoding="utf-8") as f:
            script = str((json.load(f) or {}).get("script") or "")
    except Exception:                          # noqa: BLE001
        return []
    return [os.path.dirname(script)] if script else []


def _cleanup_locator_fail(run_dir: str) -> int:
    """定位失败产物已由 diagnose_failures 读进 failure_analysis.json，读完即删。

    每次定位失败写一份，一次全量跑能攒上百个；它们只服务于本次归因。
    """
    n = 0
    # run 目录自己也要扫：早先版本把产物写在 run 目录，脚本目录是新口径
    for base in [run_dir] + _script_dir(run_dir):
        if not os.path.isdir(base):
            continue
        for name in os.listdir(base):
            if name.startswith("locator_fail_") and name.endswith(".json"):
                try:
                    os.remove(os.path.join(base, name))
                    n += 1
                except OSError:
                    pass
    return n


__all__ = ["post_analysis"]
