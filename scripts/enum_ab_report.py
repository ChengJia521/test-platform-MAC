# -*- coding: utf-8 -*-
"""枚举验收 Markdown 报告格式化（由 summary 渲染，数字全部来自 summary）。"""
from __future__ import annotations


def _trace_text(trace):
    rounds = (trace or {}).get("rounds") or {}
    return "；".join(
        f"{name}=有效TP {rec.get('tp_traceable', 0)} / 专项补充 "
        f"{rec.get('special_supplement', 0)} / 不可溯源 {rec.get('untraceable', 0)}"
        for name, rec in rounds.items()) or "—"


def format_report(summary: dict) -> str:
    rounds = summary["rounds"]
    dm = {"point_scope_ratio": summary["point_scope_ratio"]}
    diff = {"counts": summary["review_diff"]}
    lines = ["# enum_ab 验收报告", "",
             f"- 项目/范围：{summary['project']} / {','.join(summary['scope'])}",
             f"- 项目根：state={summary.get('project_state_root', '—')}；"
             f"落库={summary.get('project_archive_root', '—')}；"
             f"一致性={'PASS' if summary.get('project_roots_consistent') else 'FAIL'}",
             f"- 冻结契约指纹（有效点 ID 升序 SHA-256）："
             f"{summary.get('contract_fingerprint', '—')}",
             f"- 场景数：{summary['scenarios']}（{summary['dim_counts']}）",
             f"- 权限场景：{summary['dim_counts'].get('permission', 0)}"
             f"（正向 {summary['permission'].get('positive', 0)} / "
             f"负向 {summary['permission'].get('negative', 0)}）",
             f"- 多选/永久/状态/旅程：{summary['dim_counts']}",
             f"- 旅程主路径步数：{summary['journey_main_steps']}；"
             f"分支路径：{summary['journey_branches']}",
             f"- 评审 diff：{diff['counts']}",
             f"- 测试点：草稿 {summary['points_draft']} → "
             f"冻结 {summary['points_frozen']}（有效 "
             f"{summary['points_frozen_effective']}，占位 "
             f"{summary['placeholder_points']}）",
             f"- 两轮模型渲染：{rounds}",
             f"- 交付 xlsx 实际用例行数（含 TP 编号）："
             f"{summary['delivered_case_count']}；指标用例数："
             f"{summary['metrics_case_count']}；一致性检查："
             f"{'PASS' if summary['delivered_case_count_consistent'] else 'FAIL'}",
             f"- 强覆盖（断言计，含防回声）：{rounds[0]['strong']}/"
             f"{rounds[1]['strong']} /36（阈值≥24）",
             f"- 强覆盖定向提升后：{rounds[0]['strong_before']}→"
             f"{rounds[0]['strong']} / {rounds[1]['strong_before']}→"
             f"{rounds[1]['strong']} /36（目标≥30，原底线≥24不动）",
             f"- 契约核心覆盖（jointly_missing 门禁 ≤0.25，最终落库交付集）："
             f"{summary['jointly_missing']}（补渲染前 "
             f"{summary['jointly_missing_before_gap']}）",
             f"- 核心覆盖 core_coverage_r1={summary['core_coverage_r1']}"
             f"（补渲染前 {summary['core_coverage_r1_before_gap']}）；"
             f"r2={summary['core_coverage_r2']}（补渲染前 "
             f"{summary['core_coverage_r2_before_gap']}）；核心点数 "
             f"{summary['core_points']}；空核 {summary['core_empty']}；"
             f"占位点 {summary['placeholder_points']}",
             f"- 两轮契约锚定漂移 drift_core：{summary['drift_core']}"
             f"（补渲染前原始集，阈值<0.30）；补渲染后 "
             f"drift_core_after_supplement={summary['drift_core_after_supplement']}"
             f"（仅观察）",
             f"- 断言范围变化 scope_variability：{summary['scope_variability']}；"
             f"每 TP 要点数 max/min 比值：{dm['point_scope_ratio']}（观察字段）",
             f"- 措辞变化 wording_variability：{summary['wording_variability']}"
             f"（仅作观察，不影响门禁）",
             f"- 契约漂移（冻结点集 vs 落库备注 TP 集）："
             f"{summary['contract_drift']['status']} "
             f"{summary['contract_drift'].get('value') if summary['contract_drift']['status'] == 'ok' else summary['contract_drift'].get('note')}",
             f"- 逐条溯源（交付 xlsx 备注，有效 TP / 专项补充 / 不可溯源）："
             f"{_trace_text(summary.get('traceability'))}"
             f"（门禁：untraceable=0 "
             f"{'PASS' if (summary.get('traceability') or {}).get('passed') else 'FAIL'}）",
             f"- 有效测试点在最终交付 xlsx 中缺失数（门禁=0）："
             f"{summary.get('effective_points_missing')} "
             f"{'PASS' if summary.get('checks', {}).get('effective_points_missing_zero') else 'FAIL'}",
             f"- 追溯：{summary['trace']}；未处置未用元素数："
             f"{summary['trace'].get('undisposed_elements', 0)}；"
             f"页面未用元素清单：{'在' if summary['page_has_unused_list'] else '缺失'}",
             "", "## 验收项", ""]
    for k, v in summary["checks"].items():
        mark = "SKIP" if v is None else ("x" if v else " ")
        lines.append(f"- [{mark}] {k}")
    lines += ["", "说明：两轮渲染走 review_render.render_and_write → 既有模型链 "
              "case_generator.generate（模型链未改）→ write_cases 漏斗；补渲染用例"
              "同样走 write_cases 漏斗后按最终落库集重算；断言口径为 "
              "rule_ledger.link_atomic + observable_expected 防回声校验。",
              "未用 PRD 元素为 4.2 范围内未挂到测试点的章节/字段行/流程步骤等，"
              "完整清单见 trace.json 与 page.html。"]
    return "\n".join(lines) + "\n"
