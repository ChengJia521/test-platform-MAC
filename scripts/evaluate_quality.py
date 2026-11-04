#!/usr/bin/env python3
"""Turn benchmark output into a readable quality report.

Scores each model on:
  - theme coverage (did it produce cases for the themes humans covered?)
  - volume (did it hit the requested case count?)
  - step quality (numbered, concrete steps)
  - assertion quality (verifiable expectations, not vague wording)
  - cost (tokens + wall time)
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import kb_store  # noqa: E402  金样例按项目分文件，统一走知识库层

VAGUE = ["正常显示", "合理展示", "正常展示", "显示正常", "用户体验良好", "较为流畅"]
THEMES = {
    "登录/权限": ["登陆", "登录", "租户", "多用户", "菜单", "权限"],
    "下载中心/导出": ["下载中心", "导出", "csv", "处理中", "处理完成", "处理失败", "删除"],
    "车牌号格式校验": ["非法格式", "省份", "地市", "位数", "特殊字符", "XSS", "超长", "为空", "空格", "大小写"],
    "车牌颜色规则": ["车牌颜色", "黄绿", "蓝色", "黄色", "自动填充", "自动判定"],
    "在线/离线状态": ["在线", "离线", "无实时位置", "不存在", "暂无"],
    "异常/降级": ["报错", "超时", "网络", "加载失败", "坐标异常", "服务异常", "异常"],
    "方向/边界": ["方向", "360", "边界"],
    "交互细节": ["enter", "防抖", "缓存", "多次点击", "重复"],
}


def quality(cases):
    if not cases:
        return {}
    n = len(cases)
    step_ok = 0
    for c in cases:
        st = c.get("测试步骤", [])
        if isinstance(st, list) and len(st) >= 2 and all(
            str(s).strip()[:1].isdigit() or str(s).strip().startswith(("进入", "点击", "输入", "查看", "选择"))
            for s in st if str(s).strip()
        ):
            step_ok += 1
    exp_len = sum(len(str(c.get("预期结果", ""))) for c in cases) / n
    vague = sum(
        1 for c in cases
        if any(v in str(c.get("预期结果", "")) for v in VAGUE)
        and len(str(c.get("预期结果", ""))) < 30
    )
    has_pre = sum(1 for c in cases if str(c.get("前置条件", "")).strip())
    return {
        "n": n,
        "step_ok_pct": round(step_ok / n * 100),
        "avg_exp_len": round(exp_len),
        "vague_pct": round(vague / n * 100),
        "precondition_pct": round(has_pre / n * 100),
    }


def main():
    """用法：python scripts/evaluate_quality.py [项目名] [sheet名]

    金样例按项目分文件（`data/kb/golden_cases/<项目>.json`），所以要比对哪个项目
    的历史用例就传哪个项目名；不传则退回通用的 `_shared.json`。
    """
    project = sys.argv[1] if len(sys.argv) > 1 else ""
    b = json.load(open("data/eval/benchmark.json", encoding="utf-8"))
    sheets = kb_store.load_kb("golden_cases", project) or {}
    sheet = sys.argv[2] if len(sys.argv) > 2 else next(iter(sheets), "")
    golden = (sheets.get(sheet) or {}).get("cases") or []
    if not golden:
        print("没有可对照的金标用例：%s / %s" % (project or "_shared", sheet))
        return 1

    # Human baseline: which themes the 48 real cases cover.
    gtxt = "\n".join(str(c.get("用例标题", "")) for c in golden)
    human = {t: sum(1 for ln in gtxt.split("\n") if any(k in ln for k in kws))
             for t, kws in THEMES.items()}

    print("# 模型选型评估报告\n")
    print(f"对照组：人工编写 {len(golden)} 条用例（模块：车辆实时位置查询）\n")
    print("## 人工用例主题分布\n")
    print("| 主题 | 人工用例数 |")
    print("|---|---|")
    for t, n in human.items():
        print(f"| {t} | {n} |")

    print("\n## 各模型表现\n")
    print("| 模型 | 模式 | 条数 | 主题覆盖 | 耗时 | Token | 步骤规范率 | 预期长度 | 模糊率 | 前置条件率 |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    rows = []
    # benchmark.json 只保留指标，用例正文在 benchmark_cases.json 里（分开存放，
    # 免得 agent 为了几个汇总数字把 140KB 正文读进上下文）。文件不在时质量列留空。
    cases_path = "data/eval/benchmark_cases.json"
    all_cases = (json.load(open(cases_path, encoding="utf-8"))
                 if os.path.exists(cases_path) else {})
    for model, modes in b.items():
        for mode in ["baseline", "enriched"]:
            r = modes.get(mode, {})
            data = all_cases.get(model, {}).get(mode)
            if not data:
                print(f"| {model} | {mode} | {r.get('cases',0)} | {r.get('theme_covered',0)}/8 "
                      f"| {r.get('elapsed',0):.0f}s | {r.get('tokens',0)} | - | - | - | - |")
                continue
            q = quality(data)
            cov = r.get("theme_covered", 0)
            rows.append({
                "model": model, "mode": mode, "cov": cov,
                "tok": r.get("tokens", 0), "t": r.get("elapsed", 0), **q,
            })
            print(f"| {model} | {mode} | {q['n']} | {cov}/8 | {r.get('elapsed',0):.0f}s "
                  f"| {r.get('tokens',0)} | {q['step_ok_pct']}% | {q['avg_exp_len']} "
                  f"| {q['vague_pct']}% | {q['precondition_pct']}% |")

    print("\n## 主题命中明细（enriched 模式）\n")
    print("| 主题 | 人工 | " + " | ".join(m for m in b) + " |")
    print("|---|---|" + "---|" * len(b))
    for t in THEMES:
        cells = []
        for model in b:
            r = b[model].get("enriched", {})
            cells.append(str(r.get("theme_hit", {}).get(t, "-")))
        print(f"| {t} | {human[t]} | " + " | ".join(cells) + " |")

    print("\n## 综合评分\n")
    print("| 模型 | 主题覆盖(40) | 条数(20) | 质量(20) | 成本(20) | 总分 |")
    print("|---|---|---|---|---|---|")
    scored = []
    for r in rows:
        if r["mode"] != "enriched":
            continue
        cov_s = r["cov"] / 8 * 40
        # 30-40 requested; score linearly up to 30.
        vol_s = min(r["n"], 30) / 30 * 20
        qual_s = (r["step_ok_pct"] / 100 * 10) + ((100 - r["vague_pct"]) / 100 * 10)
        # Cheaper is better: 20 at <=6000 tokens down to 5 at >=14000.
        tok = r["tok"] or 14000
        cost_s = max(5, 20 - max(0, (tok - 6000) / 800) * 1.5)
        total = cov_s + vol_s + qual_s + cost_s
        scored.append((total, r["model"]))
        print(f"| {r['model']} | {cov_s:.0f} | {vol_s:.0f} | {qual_s:.0f} | {cost_s:.0f} | **{total:.0f}** |")

    scored.sort(reverse=True)
    print("\n## 结论\n")
    if scored:
        for i, (s, m) in enumerate(scored, 1):
            print(f"{i}. **{m}** — {s:.0f} 分")
        print(f"\n推荐主力：**{scored[0][1]}**")
        if len(scored) > 1:
            print(f"推荐评审：**{scored[1][1]}**")


if __name__ == "__main__":
    main()
