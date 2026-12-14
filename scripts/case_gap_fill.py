"""覆盖补录：把「一条用例都没命中的需求点」单独补成功能用例（2026-12-01）。

根因：一个单元一次成型，模型对表格行/权限段/状态机段只挑一部分写，剩下的
需求点永远没人写——`traceability.check` 能把它们点出来，但此前只报数不补。
本脚本按单元把未覆盖需求点挑回来，一次调用只补这些点，产出与主链路同 schema
的功能用例，追加进交付稿同一 sheet。

用法：
  .venv/bin/python scripts/case_gap_fill.py <xlsx> --project <项目> [--write] [--cap 6]
  --write 追加写入；不带则只体检打印未覆盖点
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.env_bootstrap import load  # noqa: E402
from core import kb_store  # noqa: E402
from core.generator import chapter_scope, gen_plan, traceability  # noqa: E402
from core.generator.case_generator import chat  # noqa: E402
from core.generator.case_validity import judge  # noqa: E402
from core.agents.case_agent.graph_util import parse_json_array  # noqa: E402

MODEL = "opencode_go:deepseek-v4.1-flash"
TIMEOUT = 180
CHUNK = 12           # 每批需求点数：与返修同样的截断风险，一批 12 条输出可控
COLS = ["用例编号", "用例标题", "前置条件", "测试步骤", "预期结果",
        "优先级", "备注", "页面菜单", "测试结果", "截图"]

SYSTEM = """你是功能测试用例补录器：只针对给定的需求点补用例，不重复已有用例。
只输出 JSON 数组，数组外无任何文字，元素字段：
{"用例标题":"…","前置条件":"1. …","测试步骤":"1. …","预期结果":"1. …","优先级":"P0|P1|P2","页面菜单":"…","备注":"…"}
规则：
1. 每条用例必须对应一个给定需求点，标题写清该点的业务动作与结果，不写「校验需求点」这种元描述。
2. 步骤 2-6 步，前置条件 1-3 条，编号从 1 起，每行一步。
3. 预期按步骤逐条编号，每条必须带可直接看到的落点（数字/「取值」/显示/置灰/提示/条数），禁止「系统正常」「页面可见」空话，禁止整句照抄需求原文。
4. 页面菜单只写需求「触发方式（入口）」声明过的入口（`分组 > 功能`）；没声明就留空。筛选区/弹窗/列表是页面区块，不算入口。
5. 需求没说清的取值写「【待确认】」，不编造数值和字段。
6. 已被现有用例覆盖的点不要再写。
6b. 用例标题必须以【正向】/【异常】/【边界】开头（自检 F 维按这个判类型，缺前缀算不合格）。
7. 需求点来自权限矩阵、字段规格表、业务规则/状态机时，**每一条都要出一条用例**（逐行对应），
   不许只挑代表性的几条——漏的就是这些结构行。"""


def read_cases(path: str) -> list[dict]:
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    out = []
    for ws in wb.worksheets:
        head = [str(c.value or "").strip() for c in ws[1]]
        if head[:5] != COLS[:5]:
            continue
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or not row[0]:
                continue
            rec = {COLS[i]: (row[i] if i < len(row) else "") for i in range(len(COLS))}
            rec["模块"] = ws.title          # 模块=sheet 名，补录要写回同一个 sheet
            out.append(rec)
    wb.close()
    return out


def _requirements(project: str) -> tuple[str, list[dict]]:
    ch = kb_store.load_kb("prd_baseline_chapters", project) or {}
    keys = [k for k in ch if not (ch.get(k) or {}).get("title_only")]
    req = chapter_scope.compose(
        keys, ch, extra="", change_text="", brief=True,
        background=chapter_scope.load_default_background(project)
        + chapter_scope.sibling_sections(keys, ch), with_deps=True)
    return req, gen_plan.build(project).get("units") or []


def gaps(project: str, requirement: str, cases: list[dict], soft: float = 0.15) -> list[dict]:
    pts = traceability.extract_points(requirement, tag_chapters=True)
    res = traceability.check(pts, cases, soft=soft, project=project)
    return list(res.get("uncovered") or [])


def _unit_text(unit: dict, ch: dict) -> str:
    keys = [k for k in (unit.get("keys") or []) if k in ch]
    return chapter_scope.compose(
        keys, ch, extra="", change_text="",
        background=None, with_deps=False, brief=True) if keys else ""


_EXC_KW = ("拦截", "拒绝", "失败", "超", "为空", "未", "异常", "不通过", "置灰", "不可")


def _prefix(title: str) -> str:
    """模型偶尔漏写类型前缀：按标题里的失败/拒绝类信号补，其余按正向。

    ponytail: 关键词判类，只在补录兜底用；模型写了前缀就原样保留。
    """
    t = str(title or "").strip()
    if not t or t.startswith(("【正向】", "【异常】", "【边界】")):
        return t
    return ("【异常】" if any(k in t for k in _EXC_KW) else "【正向】") + t


def _assign(uncovered: list[dict], units: list[dict], ch: dict) -> dict[str, list[dict]]:
    """需求点落在哪个单元的需求文本里就补到哪个单元（点文本本身就是从该段切出来的）。"""
    norm = lambda s: re.sub(r"\s+", "", str(s or ""))
    out: dict[str, list[dict]] = {}
    texts = {u.get("name", ""): norm(_unit_text(u, ch)) for u in units}
    for p in uncovered:
        t = norm(p.get("text") or "")
        for name, txt in texts.items():
            if t and t[:40] in txt:
                out.setdefault(name, []).append(p)
                break
    return out


def _ask(unit: str, points: list[dict], req_snippet: str, model: str) -> list[dict]:
    user = {"所属功能": unit, "需求原文": req_snippet[:1800],
            "需求点": [{"id": p.get("id"), "text": p.get("text")} for p in points]}
    for _ in range(3):
        try:
            body, _c = chat(model, [{"role": "system", "content": SYSTEM},
                                    {"role": "user", "content": json.dumps(user, ensure_ascii=False)}],
                            timeout=TIMEOUT)
            raw = ((body.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            data = parse_json_array(raw) if raw.strip() else []
            if isinstance(data, list) and data:
                return data
        except Exception:  # noqa: BLE001
            continue
    return []


def fill(project: str, requirement: str, cases: list[dict], model: str = MODEL,
         cap: int = 6) -> tuple[list[dict], dict]:
    """返回 (新增用例, 统计)。同一标题不重复；不合规（V3+V9）丢弃。"""
    ch = kb_store.load_kb("prd_baseline_chapters", project) or {}
    units = gen_plan.build(project).get("units") or []
    # 只补「这次真的生成了用例的单元」：部分生成时别把没参与的单元也补出来，
    # 那会凭空多出与本次生成无关的用例（实测部分生成 3 单元时缺口 325 条）。
    mods = {str(c.get("模块") or "").strip() for c in cases} - {""}
    if mods:
        units = [u for u in units if str(u.get("name") or "").strip() in mods]
    per_unit = _assign(gaps(project, requirement, cases), units, ch)
    have = {str(c.get("用例标题") or "").strip() for c in cases}
    new: list[dict] = []
    _miss = sum(len(v) for v in per_unit.values())
    stats = {"units": 0, "points": 0, "cases": 0, "dropped": 0,
             "uncovered": _miss, "left": 0}
    for unit, pts in per_unit.items():
        stats["units"] += 1
        for i in range(0, len(pts), CHUNK):
            part = pts[i:i + CHUNK]
            stats["points"] += len(part)
            snippet = _unit_text({"keys": next((u.get("keys") for u in units
                                                if u.get("name") == unit), [])}, ch)
            for row in _ask(unit, part, snippet, model):
                title = str(row.get("用例标题") or "").strip()
                if not title or title in have:
                    stats["dropped"] += 1
                    continue
                case = {k: str(row.get(k) or "") for k in
                        ("用例标题", "前置条件", "测试步骤", "预期结果", "优先级", "页面菜单", "备注")}
                bad = set(judge(case, requirement))
                if {"V3", "V9"} <= bad:
                    stats["dropped"] += 1
                    continue
                case["模块"] = unit
                case["用例编号"] = ""
                case["测试结果"] = ""
                case["截图"] = ""
                have.add(title)
                new.append(case)
                stats["cases"] = len(new)
                if len(new) >= cap * max(1, stats["units"]):
                    stats["left"] = max(0, _miss - len(new))
                    return new[:cap * max(1, stats["units"])], stats
    stats["left"] = max(0, _miss - len(new))
    return new, stats


def append_xlsx(path: str, cases: list[dict], sheet: str = "", project: str = "",
                meta: dict | None = None) -> int:
    """把新用例追加到对应模块 sheet（不存在则新建），编号续全簿最大号。"""
    from openpyxl import load_workbook

    from core.agents.case_agent.case_ids import next_case_ids
    from scripts.refresh_selfcheck import refresh_derived

    wb = load_workbook(path)
    for case, cid in zip(cases, next_case_ids(wb, "UI", len(cases))):
        name = str(case.get("模块") or "").strip() or sheet
        ws = wb[name] if name in wb.sheetnames else None
        if ws is None:
            ws = wb.create_sheet(name)
            ws.append(COLS)
        case["用例标题"] = _prefix(case.get("用例标题"))
        case["用例编号"] = cid
        ws.append([case.get(k, "") for k in COLS])
    n = len(cases)
    from core.agents.case_agent.write_meta import save_delivery
    save_delivery(wb, path, cases,
                  meta or ({"project": project} if project else None))
    # 追加改变了用例集合，派生页必须同一动作里重拍，否则是过期快照
    if n:
        r = refresh_derived(path, project)
        if not r.get("ok"):
            print("派生页重拍跳过:", r, file=sys.stderr)
    return n


def main() -> int:
    load()
    ap = argparse.ArgumentParser()
    ap.add_argument("xlsx")
    ap.add_argument("--project", required=True)
    ap.add_argument("--cap", type=int, default=6)
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    cases = read_cases(a.xlsx)
    req, _units = _requirements(a.project)
    miss = gaps(a.project, req, cases)
    print(f"用例 {len(cases)} 条；未覆盖需求点 {len(miss)} 条")
    for p in miss[:10]:
        print(" -", p.get("id"), str(p.get("text"))[:60])
    if not a.write:
        return 0
    new, stats = fill(a.project, req, cases, cap=a.cap)
    print("补录", stats, "生成", len(new))
    if new:
        print("追加", append_xlsx(a.xlsx, new), "条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
