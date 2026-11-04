"""web_agent 的工具层：只做「入参解析 + 转调现有模块」，不重写翻译业务。

复用边界（硬约束）：
- 脚本一律由 `core.ui.script_generator.generate()` 产出，本文件不拼脚本；
- 执行一律走 `web/app2.py` 的 `_run_pytest()`（同一 venv 解释器、同一 allure 链路），
  延迟导入避免 core 反向依赖 web 的导入期副作用；
- 判断规则（计划字段、修复红线、失败定性）全在 spec.py，这里只转调。
工具只能返回文本，结构化结果暂存 _PENDING，由 graph.py 的 tools 节点取回写进 state。
"""

from __future__ import annotations

import ast
import json
import os
import re
import secrets
import shutil
import tempfile
import time

from langchain_core.tools import tool

import core.store as store
from core.agents.web_agent import spec
from core.ui.script_generator import generate as ui_generate, is_automatable

_PENDING: dict = {}   # 本轮会话中间产物：script/plan/approved/run/diagnosis/repairs/token
_PLANS: dict = {}     # 待确认计划：token -> {plan, approved}（跨轮保留，重启失效）
_MAX_OUTPUT = 6000    # 回给模型/页面的 pytest 输出上限，防止撑爆上下文


# ------------------------------------------------------------------ 会话状态
def reset() -> None:
    """开始新一轮会话前清空中间产物（待确认计划保留，等人工点确认）。"""
    _PENDING.clear()


def snapshot() -> dict:
    """给 graph.py 的 tools 节点回填 state 用。"""
    return {"script_path": _PENDING.get("script") or "",
            "plan": _PENDING.get("plan") or {},
            "plan_approved": bool(_PENDING.get("approved")),
            "diagnosis": _PENDING.get("diagnosis") or {},
            "repairs": list(_PENDING.get("repairs") or []),
            "run_result": _PENDING.get("run") or {}}


def pending_token() -> str:
    """本轮待确认计划的令牌（只交给页面渲染确认按钮，不进模型上下文）。"""
    return str(_PENDING.get("token") or "")


def seed(script: str = "", base_url: str = "") -> None:
    """把页面带进来的既有脚本/地址放进会话（repair 模式的起点）。"""
    if script:
        _PENDING["script"] = script
    if base_url:
        _PENDING["base_url"] = base_url


def approve(token: str) -> bool:
    """人工确认：只有 web 层拿得到令牌，模型无法自行放行。"""
    rec = _PLANS.get(str(token or ""))
    if not rec:
        return False
    rec["approved"] = True
    _PENDING.update({"approved": True, "plan": rec["plan"], "token": str(token)})
    return True


# ------------------------------------------------------------------ 内部工具
def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _short(text, limit: int = 160) -> str:
    flat = re.sub(r"\s+", " ", str(text)).strip()
    return flat if len(flat) <= limit else flat[:limit] + "…"


def _app2():
    """延迟导入 web 执行器（复用同一解释器/报告链路，避免两套实现漂移）。"""
    import web.app2 as mod
    return mod


# ------------------------------------------------------------------ 工具 1
@tool
def list_cases_to_automate(case_file: str = "") -> str:
    """列出用例文件里可自动化的 UI 用例（标题 / 步骤 / 预期 / 不可自动化原因）。

    case_file 留空时返回平台已有的 UI 用例文件清单，供你选一个再调用。
    返回 JSON：{ok, total, automatable:[...], skipped:[...]}。
    """
    try:
        if not case_file:
            files = [{"file": f["file"], "name": f["name"], "project": f["project"]}
                     for f in store.list_case_files(kind="ui")]
            return _dump({"ok": True, "files": files[:20],
                          "hint": "把其中一个 file 传给 case_file 再调用本工具"})
        if not os.path.exists(case_file):
            return _dump({"ok": False, "error": f"用例文件不存在：{case_file}"})
        cases = spec.read_cases(case_file)
        ok, skip = [], []
        for c in cases:
            good, reason = is_automatable(c)
            item = {"title": c.get("用例标题", ""), "steps": c.get("测试步骤", ""),
                    "expect": c.get("预期结果", ""), "priority": c.get("优先级", ""),
                    "page": c.get("页面菜单") or c.get("模块") or c.get("_sheet", "")}
            (ok.append(item) if good else skip.append({**item, "reason": reason}))
        _PENDING["case_file"] = case_file
        return _dump({"ok": True, "total": len(cases), "automatable": ok,
                      "skipped": skip[:20],
                      "hint": "可自动化用例会交给 gen_ui_script，不要自己写脚本"})
    except Exception as e:  # noqa: BLE001
        return f"[list_cases_to_automate 失败] {type(e).__name__}: {e}"


# ------------------------------------------------------------------ 工具 2
@tool
def gen_ui_script(case_file: str, base_url: str = "http://127.0.0.1:8081") -> str:
    """把用例文件里可自动化的用例翻译成 playwright pytest 脚本并归档。

    直接调用平台确定性翻译器（core.ui.script_generator.generate），你不手写脚本。
    返回 JSON：{ok, file, functions, skipped, risks}。risks 是越界项扫描（凭据/外网/系统调用）。
    """
    try:
        if not case_file or not os.path.exists(case_file):
            return _dump({"ok": False, "error": f"用例文件不存在：{case_file}"})
        cases = [c for c in spec.read_cases(case_file) if is_automatable(c)[0]]
        if not cases:
            return _dump({"ok": False, "error": "没有可自动化用例，请先换用例文件"})
        project = spec.case_project(case_file)
        script, skipped = ui_generate(cases, base_url, project)
        rec = store.save_script(project, "ui", store.new_run_id("ui"), script)
        risks = spec.scan_script(script)
        _PENDING["script"] = rec["file"]
        _PENDING["base_url"] = base_url
        return _dump({"ok": True, "file": rec["file"], "project": project,
                      "functions": script.count("\ndef test_"),
                      "skipped": skipped, "risks": risks,
                      "blocked": any(r["level"] == "high" for r in risks)})
    except Exception as e:  # noqa: BLE001
        return f"[gen_ui_script 失败] {type(e).__name__}: {e}"


# ------------------------------------------------------------------ 工具 3
@tool
def plan_gate(case_file: str = "", base_url: str = "http://127.0.0.1:8081",
              browser: str = "chromium", note: str = "") -> str:
    """执行前产出「执行计划 + 影响范围」并交人工确认；未确认禁止调用 run_pytest。

    返回 status=approved 才可继续；status=pending_approval 表示已挂起，
    用一句话告知等待人工点击确认即可结束，不要反复重试。
    """
    try:
        script = _PENDING.get("script") or ""
        cases = spec.read_cases(case_file) if case_file and os.path.exists(case_file) else []
        ok_names = [c.get("用例标题", "") for c in cases if is_automatable(c)[0]]
        plan = spec.build_plan(case_file, base_url, browser or "chromium", script,
                               automatable=ok_names,
                               risks=spec.scan_script(open(script, encoding="utf-8").read())
                               if script else [])
        plan["note"] = note
        _PENDING["plan"] = plan
        if _PENDING.get("approved"):
            return _dump({"ok": True, "status": "approved", "plan": plan,
                          "next": "人工已确认，可调用 gen_ui_script（若还没脚本）后 run_pytest"})
        token = secrets.token_urlsafe(9)
        _PLANS[token] = {"plan": plan, "approved": False,
                         "created": time.strftime("%Y-%m-%d %H:%M:%S")}
        _PENDING["token"] = token
        return _dump({"ok": True, "status": "pending_approval", "plan": plan,
                      "next": "计划已挂起等人工在页面确认；本轮到此结束，不要调用 run_pytest"})
    except Exception as e:  # noqa: BLE001
        return f"[plan_gate 失败] {type(e).__name__}: {e}"


# ------------------------------------------------------------------ 工具 4
@tool
def run_pytest(script: str = "", base_url: str = "", browser: str = "chromium",
               user: str = "", password: str = "") -> str:
    """用平台自带解释器受控执行脚本，回传通过/失败数、失败堆栈、截图路径。

    script 留空则用本次生成的脚本。**必须人工确认计划后才可调用**，
    否则会被门禁拦下。user/password 由页面传入，你不要向用户索要。
    """
    try:
        if not _PENDING.get("approved"):
            return _dump({"ok": False, "blocked": True,
                          "error": "执行计划未获人工确认（或令牌失效），本次拒绝执行",
                          "next": "先调用 plan_gate 生成计划，等真人在页面确认后再执行"})
        path = script or _PENDING.get("script") or ""
        bad = spec.guard_script_path(path)
        if bad:
            return _dump({"ok": False, "error": bad})
        url = base_url or _PENDING.get("base_url") or "http://127.0.0.1:8081"
        app2 = _app2()
        # pytest-playwright 的失败截图：让 diagnose_failure 有图可看，不额外装包。
        # --output 必须给纯 ASCII 路径：实测 0.10.0 在含中文/反斜杠的路径下
        # 会抛 FileNotFoundError，并把整轮执行记成 error。
        shots_dir = tempfile.mkdtemp(prefix="webagent-shots-")
        env = dict(os.environ, BASE_URL=url, TEST_USER=user, TEST_PASS=password,
                   BROWSER=browser or "chromium")
        try:
            if app2._has_module(app2.PYTEST_PY, "pytest_playwright"):
                # 路径必须用正斜杠：PYTEST_ADDOPTS 走 POSIX shlex 解析，
                # Windows 反斜杠会被当转义符吃掉，截图就落到别的目录（实测）。
                env["PYTEST_ADDOPTS"] = " ".join(filter(None, [
                    os.environ.get("PYTEST_ADDOPTS", ""), "--screenshot=only-on-failure",
                    f"--output={shots_dir.replace(os.sep, '/')}"]))
        except Exception:  # noqa: BLE001
            pass
        rc, out, html = app2._run_pytest(path, "ui", "Web Agent 执行报告", env)
        # 截图跟着报告走：报告在 runs/<时间戳>/report/ 下，artifacts 就放它隔壁，
        # 保证「报告 + 失败截图」同属一次执行的归档目录，回看不会两张皮。
        art = os.path.join(os.path.dirname(html), "artifacts") if html else \
            os.path.join(store.report_dir(spec.script_project(path)), "artifacts")
        shots = []
        for dp, _, fs in os.walk(shots_dir):
            for f in fs:
                if f.endswith(".png"):
                    os.makedirs(art, exist_ok=True)
                    shutil.copy(os.path.join(dp, f), os.path.join(art, f))
                    shots.append(os.path.join(art, f))
        shutil.rmtree(shots_dir, ignore_errors=True)
        result = {"ok": rc == 0, "returncode": rc, **spec.pytest_counts(out),
                  "script": path, "url": url, "report": html,
                  "screenshots": sorted(shots)[-5:],
                  "output": (out or "")[-_MAX_OUTPUT:]}
        _PENDING["run"] = result
        return _dump(result)
    except Exception as e:  # noqa: BLE001
        return f"[run_pytest 失败] {type(e).__name__}: {e}"


# ------------------------------------------------------------------ 工具 5
@tool
def diagnose_failure(log: str = "", screenshot: str = "", script: str = "") -> str:
    """对失败堆栈+截图定位原因：脚本问题 / 产品缺陷 / 环境或数据问题。只判断不改码。

    log 留空则用最近一次 run_pytest 的输出。返回 {category, confidence, evidence, advice}。
    判为产品缺陷时只报告，禁止改断言；判为脚本问题时再考虑 repair_script。
    """
    try:
        text = log or (_PENDING.get("run") or {}).get("output", "")
        res = spec.classify(text)
        shots = [screenshot] if screenshot else (_PENDING.get("run") or {}).get(
            "screenshots") or []
        res["screenshots"] = [s for s in shots if s]
        res["script"] = script or _PENDING.get("script") or ""
        _PENDING["diagnosis"] = res
        return _dump({"ok": True, **res})
    except Exception as e:  # noqa: BLE001
        return f"[diagnose_failure 失败] {type(e).__name__}: {e}"


# ------------------------------------------------------------------ 工具 6
@tool
def repair_script(old: str, new: str, reason: str = "", script: str = "") -> str:
    """只修脚本侧（定位器/选择器/等待/数据文件映射）：把脚本里的 old 原文替换为 new。

    old 必须在脚本里唯一出现；禁止改断言预期、禁止引入依赖与系统调用。
    产品缺陷不要调用本工具。返回 {ok, file, backup, repairs}。
    """
    try:
        path = script or _PENDING.get("script") or ""
        bad = spec.guard_script_path(path)
        if bad:
            return _dump({"ok": False, "error": bad})
        denied = spec.guard_repair(old, new)
        if denied:
            return _dump({"ok": False, "error": denied,
                          "next": "只改定位器/等待；产品缺陷请只报告"})
        text = open(path, encoding="utf-8").read()
        n = text.count(old)
        if n != 1:
            return _dump({"ok": False,
                          "error": f"old 在脚本里出现 {n} 次，必须唯一命中；"
                                   f"请给出更长、更精确的原文片段"})
        updated = text.replace(old, new)
        try:
            ast.parse(updated)
        except SyntaxError as e:
            return _dump({"ok": False, "error": f"修复后语法错误（第 {e.lineno} 行）：{e.msg}"})
        backup = f"{path}.bak-{time.strftime('%Y%m%d%H%M%S')}"
        with open(backup, "w", encoding="utf-8") as f:
            f.write(text)
        with open(path, "w", encoding="utf-8") as f:
            f.write(updated)
        rec = {"old": _short(old, 200), "new": _short(new, 200), "reason": reason,
               "line": text[:text.index(old)].count("\n") + 1,
               "at": time.strftime("%H:%M:%S")}
        _PENDING.setdefault("repairs", []).append(rec)
        return _dump({"ok": True, "file": path, "backup": backup, "repair": rec,
                      "repairs": len(_PENDING["repairs"]),
                      "next": "改完调用 run_pytest 复验；同一处最多修 2 次"})
    except Exception as e:  # noqa: BLE001
        return f"[repair_script 失败] {type(e).__name__}: {e}"
