"""Render a self-contained HTML report from allure-pytest results.

Allure's HTML report needs its Java CLI, which is not available here. This
module reads the standard ``allure-results`` JSON files that allure-pytest
writes and renders an equivalent single-file HTML report, so the report can be
opened without any extra tooling.
"""

from __future__ import annotations

import json
import os
from datetime import datetime

STATUS_CN = {"passed": "通过", "failed": "失败", "broken": "错误", "skipped": "跳过"}
STATUS_COLOR = {"passed": "#2da44e", "failed": "#cf222e",
                "broken": "#bf8700", "skipped": "#57606a"}


def read_results(results_dir: str) -> list[dict]:
    out = []
    if not os.path.isdir(results_dir):
        return out
    for fn in sorted(os.listdir(results_dir)):
        if not fn.endswith("-result.json"):
            continue
        try:
            out.append(json.load(open(os.path.join(results_dir, fn), encoding="utf-8")))
        except Exception:  # noqa: BLE001
            continue
    return out


def summarize(results: list[dict]) -> dict:
    s = {"passed": 0, "failed": 0, "broken": 0, "skipped": 0, "total": len(results)}
    for r in results:
        s[r.get("status", "broken")] = s.get(r.get("status", "broken"), 0) + 1
    return s


def _steps(r: dict) -> list[dict]:
    out = []
    for st in r.get("steps", []) or []:
        out.append({
            "name": st.get("name", ""),
            "status": st.get("status", "passed"),
            "start": st.get("start", 0),
            "stop": st.get("stop", 0),
            "details": (st.get("statusDetails") or {}).get("message", ""),
        })
    return out


def render(results: list[dict], title: str, meta: dict | None = None) -> str:
    s = summarize(results)
    rate = f"{s['passed'] / s['total'] * 100:.1f}%" if s["total"] else "-"
    meta = meta or {}

    rows = ""
    for i, r in enumerate(results, 1):
        st = r.get("status", "broken")
        color = STATUS_COLOR.get(st, "#57606a")
        start = r.get("start", 0)
        when = datetime.fromtimestamp(start / 1000).strftime("%H:%M:%S") if start else "-"
        dur = (r.get("stop", 0) - start) / 1000 if r.get("stop") else 0
        detail = (r.get("statusDetails") or {}).get("message", "")
        label = r.get("name") or f"case {i}"
        rows += f"""
<tr><td>{i}</td>
<td><a href="#" onclick="return tog('d{i}')">{html_esc(label)}</a></td>
<td><span style="color:{color};font-weight:600">{STATUS_CN.get(st, st)}</span></td>
<td>{when}</td><td>{dur:.1f}s</td>
<td>{html_esc(r.get("fullName", ""))}</td></tr>
<tr id="d{i}" style="display:none"><td></td><td colspan="5">
<div class="det">
{("<b>失败信息</b><pre>" + html_esc(detail[:2000]) + "</pre>") if detail else "无附加信息"}
{_render_steps(_steps(r))}
</div></td></tr>"""

    return f"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>{html_esc(title)}</title><style>
body{{font-family:-apple-system,"PingFang SC",sans-serif;margin:0;padding:24px;
 background:#f5f6f8;color:#1f2328;font-size:13px}}
.wrap{{max-width:1200px;margin:0 auto}}
h1{{font-size:20px;margin:0 0 4px}}
.sub{{color:#656d76;font-size:12px;margin-bottom:16px}}
.cards{{display:flex;gap:12px;margin-bottom:16px;flex-wrap:wrap}}
.card{{background:#fff;border:1px solid #d8dee4;border-radius:10px;
 padding:14px 20px;min-width:110px}}
.card b{{display:block;font-size:22px;margin-bottom:2px}}
.card span{{color:#656d76;font-size:12px}}
table{{border-collapse:collapse;width:100%;background:#fff;
 border:1px solid #d8dee4;border-radius:8px;overflow:hidden}}
th{{background:#4472C4;color:#fff;padding:8px 10px;text-align:left}}
td{{border-bottom:1px solid #eaeef2;padding:8px 10px;vertical-align:top}}
a{{color:#0969da;text-decoration:none}}
pre{{background:#fbfcfd;border:1px solid #e3e8ee;padding:8px;font-size:11.5px;
 white-space:pre-wrap;border-radius:6px}}
.det{{padding:6px 0}}
.step{{font-size:12px;color:#424a53;padding:3px 0}}
</style></head><body><div class="wrap">
<h1>{html_esc(title)}</h1>
<div class="sub">生成时间：{datetime.now().strftime("%Y-%m-%d %H:%M:%S")} ·
Allure 兼容报告（无 Java 依赖）{html_esc(" · " + str(meta.get("desc",""))) if meta.get("desc") else ""}</div>
<div class="cards">
<div class="card"><b>{s['total']}</b><span>总用例</span></div>
<div class="card"><b style="color:#2da44e">{s['passed']}</b><span>通过</span></div>
<div class="card"><b style="color:#cf222e">{s['failed']}</b><span>失败</span></div>
<div class="card"><b style="color:#bf8700">{s['broken']}</b><span>错误</span></div>
<div class="card"><b style="color:#57606a">{s['skipped']}</b><span>跳过</span></div>
<div class="card"><b>{rate}</b><span>通过率</span></div>
</div>
<table><tr><th>#</th><th>用例</th><th>结果</th><th>时间</th><th>耗时</th><th>定位</th></tr>
{rows or '<tr><td colspan="6">无执行数据</td></tr>'}</table>
</div><script>
function tog(id){{var e=document.getElementById(id);
e.style.display=e.style.display==='none'?'table-row':'none';return false}}
</script></body></html>"""


def _render_steps(steps: list[dict]) -> str:
    if not steps:
        return ""
    out = "<div style='margin-top:6px'><b>步骤</b>"
    for st in steps:
        color = STATUS_COLOR.get(st["status"], "#57606a")
        out += (f"<div class='step'><span style='color:{color}'>●</span> "
                f"{html_esc(st['name'])}</div>")
        if st["details"]:
            out += f"<pre>{html_esc(st['details'][:800])}</pre>"
    return out + "</div>"


def html_esc(s) -> str:
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def write_report(results_dir: str, out_path: str, title: str,
                 meta: dict | None = None) -> str:
    html = render(read_results(results_dir), title, meta)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    return out_path
