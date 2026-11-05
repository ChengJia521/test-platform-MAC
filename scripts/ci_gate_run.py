#!/usr/bin/env python3
"""门禁「运行样本」取数：挑哪一次 run、它够不够格当全量。

为什么单拆一个文件：`ci_gate.py` 卡在 300 行上限内，而「通过率维」的取数
逻辑并不简单——它要回答两个问题，混在采集函数里最容易含糊过去：

1. **用哪一次 run**：目录倒序取最新是错的。真机子集验证（16 条）与全量执行
   （98 条）落在同一批 `runs/<时间戳>/` 里，最新的那个往往正是子集验证。
   拿它算「全量通过率」→ 一次验证就把门禁打红，红久了就没人看门禁。
2. **不达标怎么办**：不能默默退化成「用子集凑数」，也不能直接返回 0 了事
   （那和「真跑了全量但全挂」分不开）。正确做法是把「样本不合格」当成
   独立结论带出去，由门禁判红并说清原因。

样本是不是全量的判据**不看执行端是否自称子集**（调用方未必传，传了也无从
核实），而看客观事实：这次跑的脚本里有几个用例 vs 用例文件里一共有多少条。
分母来自用例文件，跟「谁认为自己是全量」无关，所以换项目/换脚本都成立。
"""

from __future__ import annotations

import ast
import glob
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 覆盖率低于这个比例就不算全量样本。0.8 的口径：允许人工摘掉少量环境阻塞
# 用例后重跑，但不接受「只跑了某几个模块」冒充全量。
DEFAULT_MIN_COVER = 0.8

# 覆盖率高于这个比例同样不可信：脚本里的 test 函数数远超用例条数，只可能是
# 分母取错了（用例文件被换成了另一份）。**只设下限不设上限**曾被踩到——
# 改完代码顺手生成了个 13 条的新用例文件，历史 run 的 98 个 test 一除就成了
# 754%，被判成「全量覆盖」，通过率维于是拿一次旧 run 报了假绿。
DEFAULT_MAX_COVER = 1.5


def runs_root(project: str) -> str:
    return os.path.join(ROOT, "data", "projects", project, "runs")


def base_url(cfg: dict) -> str:
    """站点根地址：显式配置 → 项目环境档案 → 空串。

    空串是合法的（URL 断言缺 `page_facts` 佐证会降级成 TODO，不会编造），
    所以这里不报错；硬编码某个 IP 才是真错——换环境就静默测错站点。
    """
    url = str(cfg.get("base_url") or "").strip()
    if url:
        return url
    try:
        from core.generator import env_profile
        return str(env_profile.load(str(cfg.get("project") or "")).get("base_url")
                   or "").strip()
    except Exception:                          # noqa: BLE001
        return ""


def case_xlsx_of(cfg: dict) -> str:
    """用例文件定位：显式配置 → 项目 cases 目录里最新的 .xlsx。

    找不到返回空串（调用方据此判「未配置」），**不猜路径**——猜错会拿旧快照
    算分母，通过率分母错了比不跑更误导。`*.bak*` 是人工备份，不当用例源。
    """
    p = str(cfg.get("case_xlsx") or "").strip()
    if p:
        # 显式配置优先，但相对路径要按仓库根解析：脚本被从别处调用（cwd 不是
        # 仓库根）时直接 isfile 会判假，然后静默退回「自动挑最新」——分母就换
        # 成另一个文件了，报出来的通过率整体失真且看不出来。
        if os.path.isfile(p):
            return p
        alt = p if os.path.isabs(p) else os.path.join(ROOT, p)
        return alt if os.path.isfile(alt) else ""
    project = str(cfg.get("project") or "").strip()
    if not project:
        return ""
    cands = [f for f in glob.glob(os.path.join(
        ROOT, "data", "projects", project, "cases", "*", "*.xlsx"))
        if ".bak" not in os.path.basename(f)]
    if not cands:
        return ""
    return max(cands, key=os.path.getmtime)


def case_count(xlsx: str) -> int:
    """用例文件里的用例条数（遍历所有含「用例标题」表头的 sheet）。"""
    if not xlsx or not os.path.isfile(xlsx):
        return 0
    try:
        from core.agents.case_agent import spec_io
        return len(spec_io.read_workbook(xlsx))
    except Exception:                          # noqa: BLE001
        return 0


def script_cases(script: str) -> int:
    """脚本里 `def test_*` 的个数 = 本次实际覆盖的用例条数。

    为什么不读 result.json 的 base_cases：那个字段靠收集阶段算，收集失败时
    写 0（真机上出现过 total=16 / base_cases=0），拿它当分母会把所有 run 都
    判成「不合格」。脚本的 test 函数数是执行前就确定的事实。
    """
    if not script or not os.path.isfile(script):
        return 0
    try:
        with open(script, encoding="utf-8", errors="replace") as f:
            tree = ast.parse(f.read())
    except (OSError, SyntaxError):
        return 0
    return sum(1 for n in tree.body
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
               and n.name.startswith("test_"))


def _read_result(rdir: str) -> dict:
    try:
        with open(os.path.join(rdir, "result.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:                          # noqa: BLE001
        return {}


def _run_candidates(project: str) -> list[str]:
    """有 result.json 的 run 目录名，按时间戳倒序。"""
    base = runs_root(project)
    names = sorted((os.path.basename(d) for d in glob.glob(os.path.join(base, "*"))),
                   reverse=True)
    return [n for n in names
            if os.path.isfile(os.path.join(base, n, "result.json"))]


def run_snapshot(project: str, name: str) -> int:
    """这次 run 自己那份用例快照的条数（`runs/<id>/input.xlsx`），没有就 0。

    为什么要用快照而不是「项目 cases 下最新的 xlsx」：用例文件是活的。同一批
    run 里既有按旧文件（98 条）跑的，也可能有按新文件（刚重新生成、13 条）跑的。
    一律拿「最新」当分母，历史 run 的分母会被后来的文件改掉，覆盖率随之失真。
    快照是**执行当时**那份文件，和这个 run 天生对齐。
    """
    return case_count(os.path.join(runs_root(project), name, "input.xlsx"))


def _sample(project: str, name: str, full: int) -> dict:
    rdir = os.path.join(runs_root(project), name)
    d = _read_result(rdir)
    cases = script_cases(os.path.join(rdir, "script.py")) or int(d.get("base_cases") or 0)
    snap = run_snapshot(project, name)
    denom = snap or full
    cover = (float(cases) / denom) if denom else 0.0
    return {
        "run": name,
        "passed": int(d.get("passed") or 0),
        "total": int(d.get("total") or 0),
        "failed": int(d.get("failed") or 0),
        "skipped": int(d.get("skipped") or 0),
        "cases": cases, "full_cases": denom, "cover": cover,
        "denom_src": "run" if snap else "config",
    }


def pick(cfg: dict) -> dict:
    """选一次 run 并判定样本是否够格当全量。返回 structure 见 `_sample`。"""
    project = str(cfg.get("project") or "")
    full = case_count(case_xlsx_of(cfg))
    min_cover = float(cfg.get("min_run_cover") or DEFAULT_MIN_COVER)
    max_cover = float(cfg.get("max_run_cover") or DEFAULT_MAX_COVER)

    pinned = str(cfg.get("run_id") or "").strip()
    if pinned:
        # 显式指定就按它算（人工验某个 run 的场景），只在附注里提示覆盖率，
        # 不改判定——否则 --run-id 就没法用来验子集。
        s = _sample(project, pinned, full)
        if not s["total"] and not os.path.isdir(os.path.join(runs_root(project), pinned)):
            return {**s, "ok": False, "note": "指定的 run 不存在：%s" % pinned}
        if full and s["cover"] < min_cover:
            s["note"] = "按 --run-id 指定，仅覆盖 %s/%s 条用例（%.0f%%）" % (
                s["cases"], full, s["cover"] * 100)
        return {**s, "ok": True}

    cands = _run_candidates(project)
    if not cands:
        return {"passed": 0, "total": 0, "run": "", "cases": 0,
                "full_cases": full, "cover": 0.0, "ok": False,
                "note": "runs 下没有 result.json（先跑一次全量）"}

    for name in cands:
        s = _sample(project, name, full)
        if not s["full_cases"]:
            # 没配用例文件、快照也没有 → 拿不到分母。只能说「最近一次」，并明确
            # 标注分母缺失，不让它在报告里显得像全量结论。
            return {**s, "ok": True,
                    "note": "未配置用例文件，分母未知（不校验是否全量）"}
        if s["cover"] > max_cover:
            continue                    # 分母对不上这个 run，不能拿它当样本
        if s["cover"] >= min_cover:
            return {**s, "ok": True}

    # 一次都不达标：报最近那次 + 不合格原因，绝不降级成「用子集凑数」。
    s = _sample(project, cands[0], full)
    if s["cover"] > max_cover:
        why = ("{run}：脚本里 {c} 个用例 / 分母 {f} 条（{p:.0f}%），分母与 run 明显不匹配"
               "（用例文件可能已被替换，且该 run 没留 input.xlsx 快照）；请重跑全量"
               ).format(run=s["run"], c=s["cases"], f=s["full_cases"], p=s["cover"] * 100)
    else:
        why = ("最近 run 只覆盖 {c}/{f} 条用例（{p:.0f}%），低于全量门槛 {m:.0f}%；"
               "请重跑全量，或用 --run-id 指定").format(
                   c=s["cases"], f=s["full_cases"], p=s["cover"] * 100, m=min_cover * 100)
    return {**s, "ok": False, "note": why}


def sample_xlsx(cfg: dict) -> tuple[str, str]:
    """质量维（审计 + 可判定率）该拿哪份用例：本次 run 的快照优先。

    为什么和通过率用同一份：两维拿不同文件，报告会自相矛盾——通过率说「98 条
    里 80 条过」，可判定率却在算另一份 13 条的断言，读者无法把两句话对上。
    快照就是那次全量跑的输入，天然同源。没有快照（老 run / 没跑过）才退回
    配置 → 项目最新文件，返回值第二项说明来源，报告里要能看出差别。
    """
    s = pick(cfg)
    name = str(s.get("run") or "")
    project = str(cfg.get("project") or "")
    explicit = str(cfg.get("case_xlsx") or "").strip()
    if explicit:
        # 显式配置就只认它：路径写错要当场报「未配置」，**不能**退回 run 快照
        # 兜底——那会把配置错误静默成一个看起来正常的绿色结果。解析走同一个
        # `case_xlsx_of`，否则两处对相对路径的处理不一致（一处认一处不认）。
        return case_xlsx_of(cfg), "config"
    if name and s.get("denom_src") == "run":
        p = os.path.join(runs_root(project), name, "input.xlsx")
        if os.path.isfile(p):
            return p, "run:%s" % name
    return case_xlsx_of(cfg), "config"


def collect_pass_rate(cfg: dict) -> dict:
    """给 `ci_gate.evaluate` 用的通过率快照（口径与交付文档一致）。"""
    s = pick(cfg)
    if not s.get("ok") and not s.get("run"):
        if not cfg.get("require_run", True):
            return {"skip": True, "note": s.get("note", "无运行记录")}
    out = {k: s.get(k, 0) for k in
           ("passed", "total", "failed", "skipped", "run", "cases",
            "full_cases", "cover")}
    if s.get("note"):
        out["note"] = s["note"]
    if not s.get("ok"):
        # 样本不合格：total 归零，让判定维走「没测到东西」分支而不是算个假比率。
        out["reject"] = True
    return out


def case_todo_stat(script: str) -> dict:
    """按**用例**统计「有几步真的能判定」：返回 {cases, todo_cases}。

    为什么单列这个口径：可判定率的分母是断言条数（373 条），报出来是 75%，
    容易被读成「四分之一用例测不了」。按用例看是另一回事——一条用例只要有一处
    TODO，人工就得进去补，实测 98 条里 88 条如此。两个数字一起看才不会自我安慰，
    所以门禁把这条也打出来（不参与判定，判定仍按断言口径，避免口径漂移）。
    """
    import re
    parts = re.split(r"(?m)^def (test_\w+)", str(script or ""))
    names, bodies = parts[1::2], parts[2::2]
    if not names:
        return {"cases": 0, "todo_cases": 0}
    todo = sum(1 for b in bodies if "TODO" in b)
    return {"cases": len(names), "todo_cases": todo}
