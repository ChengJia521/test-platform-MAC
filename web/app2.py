#!/usr/bin/env python3
"""Web app: 6-section navigation for the test platform.

Sections: 首页 / 用例生成 / UI自动化 / 接口测试 / 性能测试(占位) / 测试报告
"""

import html
import json
import os
import re
import shutil
import time
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import core.runs as runs  # noqa: E402
import core.store as store  # noqa: E402
from core import kb_store  # noqa: E402
from core.generator.case_generator import build_prompt, generate  # noqa: E402
from core.generator.feedback_store import (  # noqa: E402
    feedback_rules, relevant_feedback, add_feedback, add_edit,
)
from core.generator.glossary import load_glossary  # noqa: E402
from core.ui.script_generator import generate as gen_ui_script, is_automatable  # noqa: E402
from core.ui import selectors as ui_selectors  # noqa: E402
# 环境侦察的页面层单独一块（app2 已经很长）：卡片 + POST 结果页。
# 它反过来要用 app2 的 page/esc 时才延迟 import，所以这里模块级 import 不成环。
import web.case_env_views as case_env_views  # noqa: E402
import web.recon_views as recon_views  # noqa: E402

# 用例生成已交给 Agent：标准 10 列与样式在 spec，任务进度在 case_jobs。
from core.agents.case_agent import spec  # noqa: E402
from core.agents.case_agent.sheets import EXTRA_SHEETS  # noqa: E402 附加 sheet 跳过用
import web.case_jobs as case_jobs  # noqa: E402
# 追问闭环（2026-11-04）：台账（未闭环问题唯一权威存储）+ 追问文档读写。
import web.question_store as question_store  # noqa: E402
import web.questions_doc as questions_doc  # noqa: E402
# 需求对齐（生成前置确认，2026-11-05）：提纲/编辑页与注入都在 web/align_views。
import web.align_views as align_views  # noqa: E402
# 缺陷转回归（bugs/ 单据 → R- 用例，2026-11-05）：生成与并入都在 web/bug_views。
import web.bug_views as bug_views  # noqa: E402
# UI 执行的异步化：pytest 放后台线程 + 子进程跑，页面轮询真实进度。
import web.exec_jobs as exec_jobs  # noqa: E402
# 静态外观（赛博风 CSS）单独放 assets：视图函数改起来不用在 4000 行里翻样式。
from web.assets import CSS  # noqa: E402


# 入口开关：UI 自动化功能未开发完毕，默认暂停——导航点击只弹提示、直达 URL 也进不去，
# 后端链路与代码资产全部保留（打开这个开关即恢复）。
UI_AUTOMATION_PAUSED = True
UI_PAUSED_MSG = "功能未开发完毕，暂停使用"

NAV = [
    ("/", "首页", "⌂"), ("/cases", "用例生成", "✎"),
    ("/library", "用例库", "▤"), ("/ui", "UI自动化", "◎"),
    ("/api", "接口测试", "◇"), ("/perf", "性能测试", "◈"),
    ("/runs", "历史运行", "◷"), ("/report", "测试报告", "▣"),
    ("/cases/review", "测试点评审", "✓"), ("/forensics", "待澄清取证", "?"),
]

NAV_ICONS = {href: icon for href, _, icon in NAV}


def page(title, path, body, back=None):
    """渲染整页。back=(href, label) 时在正文顶部插一条统一的「← 返回」栏。

    平台是多步流程（选文件 → 勾选用例 → 执行 → 结果），各步都给显式返回入口，
    用户不用靠浏览器后退键猜历史栈。
    """
    nav = []
    for href, label, icon in NAV:
        on = " on" if href == path else ""
        if href == "/ui" and UI_AUTOMATION_PAUSED:
            nav.append(f'<a href="#" data-icon="{icon}" class="{on} paused" '
                       f'onclick="alert(\'{UI_PAUSED_MSG}\');return false" '
                       f'title="{label}：{UI_PAUSED_MSG}">{label} · 暂停</a>')
        else:
            nav.append(f'<a href="{href}" data-icon="{icon}" class="{on}">{label}</a>')
    nav = "".join(nav)
    backbar = ""
    if back:
        href, label = back
        backbar = ('<div style="margin:0 0 12px">'
                   f'<a class="btn gray sm" href="{href}">← 返回{label}</a></div>')
    # 顶栏只留全局动作；主导航固定在左侧。UI 自动化暂停的提示依旧由侧栏 onclick 弹。
    return f"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>{html_esc(title)}</title><style>{CSS}</style></head><body>
<div class="app"><aside class="side"><div class="logo">测试可视化平台</div>
<nav>{nav}</nav><div class="foot">
<a class="btn gray sm" href="/settings">接入禅道/Jira数据</a></div></aside>
<div class="main"><div class="topbar"><span class="hint">测试可视化平台 · 用例与执行管理</span></div>
<div class="wrap">{backbar}{body}</div></div></div>
<script>
function tog(id){{var e=document.getElementById(id); if(!e) return;
 var open=e.getAttribute('data-disp')||'block';
 var hidden=getComputedStyle(e).display==='none';
 e.style.display=hidden?open:'none'}}
</script></body></html>"""


def esc(s):
    return html.escape(str(s))


html_esc = esc


# 首页/概览页要统计用例条数，但 xlsx 逐文件 openpyxl 扫描很慢（72 个文件约 2.7s）。
# 这里按「文件绝对路径 + mtime」缓存单文件用例数：同一请求里被多次聚合（全局 /
# 分项目 / 分日期）不会重复开文件，文件没变则跨请求直接命中缓存。首页加载因此从
# 反复全量扫描（~8s，首次冷启动更久）降到首次一次性扫描、之后近乎即时。
_CASE_COUNT_CACHE = {}  # (abspath, mtime) -> 该文件用例数





# 拼接规则的真源在 core.generator.chapter_scope（web 与命令行共用一份，避免
# 两个入口口径漂移）。这里 re-export 常量名，既有测试与页面仍按 app.BASELINE_LABEL
# 取用，行为逐字不变。
from core.generator.chapter_scope import (  # noqa: E402
    BASELINE_LABEL,
    CHANGE_LABEL,
)
from core.generator.chapter_scope import (  # noqa: E402
    build_requirement as _build_requirement,
    compose as _compose,
    normalize_keys as _normalize_keys,
)


# 待澄清占位标题（T-xx）：预期结果本来就是「需产品确认」，不能自动放行。
T_PLACEHOLDER = re.compile(r"^T-\d+")


# 干净 P0 的判据之一：高危写操作（删/清/覆盖/发布这类不可逆动作）一律留人工。
# 这些是通用动作词，不含任何项目/业务名词。
_HIGH_RISK_WORDS = ("删除", "批量删", "清空", "覆盖", "回滚", "重置数据",
                    "发布", "下架", "作废", "撤销", "注销", "解绑")
_MIN_EXPECT = 20          # 预期结果少于这个字数＝大概率没有可判定的断言


# ------------------------------------------------------- 打回后的单条补生成
# 打回 → 自动单条补生成 → 「补充审核区」人工确认后才并入主文件。
# 批次登记放内存（与 case_jobs 同一定位）：单用户本地服务，重启丢失可接受。
_REGENS: dict[str, dict] = {}
MAX_REGEN_ROUNDS = 2          # 同一用例累计打回 ≥2 次停止自动重试


# ------------------------------------------------------------------ UI自动化
# ------------------------------------------------------- UI 测试环境记忆（本地 json）
# 记住上次填的测试地址/帐号/密码，下次打开 UI 自动化页自动带出。刻意不用数据库：
# 单机自用，读写一个小 json 就够；要换一份环境直接删掉该文件即可。
# 注意：密码是**明文**存在本机文件里，与「浏览器记住密码」同级，仅限自用机器。
UI_ENV_FILE = os.path.join(ROOT, "data", "ui_env.json")


def _load_ui_env(project: str | None = None) -> dict:
    """按项目读测试环境：选了项目只读该项目 env_profile.json，没选才用全局兜底。

    全局 ui_env.json 是早期单项目遗留（存的是某一份某项目地址），所有项目共用会串，
    所以一旦传了 project 就绝不再掺全局——某项目没配就显示空，让用户去配。
    字段统一成 url / user / pass，供各视图与执行链共用。
    """
    keys = ("url", "user", "pass")
    if project:
        try:
            from core.generator import env_profile as _ep
            prof = _ep.load(project) or {}
        except Exception:                        # noqa: BLE001  配置缺失当没配
            prof = {}
        if not prof:
            return {k: "" for k in keys}
        login = prof.get("login") if isinstance(prof.get("login"), dict) else {}
        acct = {}
        accounts = prof.get("accounts")
        if isinstance(accounts, list) and accounts and isinstance(accounts[0], dict):
            acct = accounts[0]
        return {
            "url": str(login.get("url") or prof.get("base_url") or ""),
            "user": str(acct.get("user") or acct.get("role") or ""),
            "pass": str(acct.get("password") or ""),
        }
    try:
        with open(UI_ENV_FILE, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    return {k: str(d.get(k, "") or "") for k in keys}


def _save_ui_env(url: str, user: str, pwd: str) -> None:
    """记住测试环境：只覆盖「这次真有值」的字段，空值保留上次的。

    历史坑：第 2 步弹窗没把账号带回来时，这里会把已记住的账号密码整体写成空串，
    执行时 TEST_USER/TEST_PASS 全是空、登录必然失败——而现象只是「每条用例都
    超时」，根本看不出是账号丢了。清空请直接删 data/ui_env.json。
    """
    cur = _load_ui_env()
    merged = {"url": url or cur["url"], "user": user or cur["user"],
              "pass": pwd or cur["pass"]}
    if not any(merged.values()) or merged == cur:
        return
    try:
        os.makedirs(os.path.dirname(UI_ENV_FILE), exist_ok=True)
        with open(UI_ENV_FILE, "w", encoding="utf-8") as f:
            json.dump(dict(merged, saved_at=time.strftime("%Y-%m-%d %H:%M:%S")),
                      f, ensure_ascii=False, indent=2)
    except OSError:
        pass          # 记不住不影响主流程，静默跳过


# 跑 pytest 用的解释器：平台自己跑在 dsh python 上（无 requests/pytest），
# 而 requests+pytest 只装在这里。
# 部署到其它机器时**不用改源码**：解析顺序为
#   1) 环境变量 PYTEST_PY（显式覆盖，优先级最高）
#   2) 项目自带虚拟环境 .venv（随项目走，换机器直接用）
#   3) 下方写死的 macOS 默认路径（仅当该文件确实存在时才采用）
#   4) 回退到 PATH 里的 python3 / python / py（Windows 上多为 python）
PYTEST_PY_DEFAULT = "/Library/Frameworks/Python.framework/Versions/3.11/bin/python3"


def _venv_py() -> str | None:
    """解释器：项目自带的 .venv（Windows 在 Scripts/，其它在 bin/）。"""
    for rel in (os.path.join(".venv", "Scripts", "python.exe"),
                os.path.join(".venv", "bin", "python")):
        path = os.path.join(ROOT, rel)
        if os.path.exists(path):
            return path
    return None


def _resolve_pytest_py() -> str:
    import shutil
    env = os.environ.get("PYTEST_PY", "").strip()
    if env:
        return env
    venv = _venv_py()
    if venv:
        return venv
    if os.path.exists(PYTEST_PY_DEFAULT):
        return PYTEST_PY_DEFAULT
    for cand in ("python3", "python", "py"):
        if shutil.which(cand):
            return cand
    return "python3"


PYTEST_PY = _resolve_pytest_py()

# pytest-playwright 认可的 --browser 取值；不属于其中的一律回退 chromium。
_BROWSERS = ("chromium", "firefox", "webkit")

# 单轮 pytest 的硬超时（秒）。跑 80+ 条 UI 用例时：headless 约 15~25 分钟，
# 每条用例的导航等待与上传后端延迟是主要开销；给到 60 分钟留足余量。
# 超时值只有这一个真源，超时提示文案由它推导，避免两处写死后对不上。
EXEC_TIMEOUT = 3600
EXEC_TIMEOUT_TXT = f"{EXEC_TIMEOUT // 60} 分钟"


def _pytest_env(env: dict) -> dict:
    """清洗并补全子进程环境变量：以当前进程环境为底，调用方给的值覆盖上去。

    必须继承 os.environ。调用方往往只传 BASE_URL/TEST_USER 这类表单字段，
    这样的子进程没有 SystemRoot/PATH/TEMP，Windows 上连 `import asyncio` 都
    初始化不了（实测 OSError WinError 10106「无法加载或初始化请求的服务提供程序」），
    pytest 在收集阶段就整轮死掉、进度永远停在 0。

    None 一律转空串：env 里混进 None（表单字段缺失、配置存了 null、Agent
    没传参）时，Windows 拼环境变量块会在启动前抛 TypeError，连 pytest 都进不去。
    """
    def _clean(src: dict) -> dict:
        return {k: ("" if v is None else str(v)) for k, v in src.items()}

    out = _clean(dict(os.environ))
    out.update(_clean(dict(env)))
    # 让子进程统一用 UTF-8 写管道（默认会跟随本地 GBK 代码页），父进程解码才有
    # 唯一确定的答案；用户显式设置过就不覆盖。
    out.setdefault("PYTHONIOENCODING", "utf-8")
    _bypass_proxy(out, out.get("BASE_URL", ""))
    return out


COLLECT_NAME = "collect.json"


SHOT_INDEX_NAME = "shots.jsonl"


_SHOT_CSS = """
<style>
.shotlist{max-height:560px;overflow:auto;display:flex;flex-direction:column;gap:10px}
.shotrow{display:flex;gap:14px;align-items:flex-start;padding:10px 12px;border:1px solid rgba(0,240,255,.18);
 border-radius:10px;background:rgba(10,16,28,.45)}
.shotmeta{flex:1;min-width:0}
.shotname{color:#e6f6ff;font-size:13.5px;font-weight:600;word-break:break-all;line-height:1.45}
.shoturl{color:#8fb6cc;font-size:11.5px;margin-top:4px;word-break:break-all}
.shotmsg{color:#ff9db0;font-size:11.5px;margin-top:4px;word-break:break-all}
.shotthumb{flex:0 0 220px;display:block;border:1px solid rgba(0,240,255,.35);border-radius:8px;overflow:hidden;
 background:#03050a;line-height:0}
.shotthumb img{width:220px;height:124px;object-fit:cover;object-position:top left;display:block}
.shotnone{flex:0 0 220px;height:124px;border:1px dashed rgba(143,182,204,.35);border-radius:8px;
 display:flex;align-items:center;justify-content:center;color:#6f92a8;font-size:11.5px;text-align:center;padding:8px}
.bd{display:inline-block;font-size:11px;padding:1px 7px;border-radius:9px;margin-bottom:5px}
.bd.failed{background:rgba(255,92,122,.16);color:#ff9db0;border:1px solid rgba(255,92,122,.45)}
.bd.broken{background:rgba(232,196,106,.14);color:#e8c46a;border:1px solid rgba(232,196,106,.45)}
</style>
"""


# ------------------------------------------------------------------ Web 测试 Agent
# 最近一次 UI 执行的输出（内存，重启失效；单人本地服务，不做并发保护）。
_LAST_UI_OUT: dict = {}


# Agent 结论 → 人话，进度页与结果页共用口径。
_AGENT_LABELS = {"pending_approval": "等待人工确认计划", "done": "已完成",
                 "fallback": "已降级为直连执行", "error": "失败",
                 # 意图门分流：这句话不属于本 Agent（core/intent_router）
                 "redirect": "已分流到对应入口"}


def _has_module(py: str, mod: str) -> bool:
    """Probe in the interpreter that will actually run pytest.

    The platform runs on a different python than PYTEST_PY, so find_spec() here
    would look in the wrong site-packages.
    """
    import subprocess
    probe = ("import importlib.util,sys;sys.exit(0 if "
             f"importlib.util.find_spec('{mod}') else 1)")
    return subprocess.run([py, "-c", probe], capture_output=True).returncode == 0


def _has_allure(py: str) -> bool:
    return _has_module(py, "allure_pytest")



# ---- 拆出的职责模块（原 web/app2.py 内容，单文件 ≤400 行闸）----
from web.app2_home import *  # noqa: E402,F401,F403
from web.app2_cases_form import *  # noqa: E402,F401,F403
from web.app2_cases_run import *  # noqa: E402,F401,F403
from web.app2_cases_risk import *  # noqa: E402,F401,F403
from web.app2_cases_result import *  # noqa: E402,F401,F403
from web.app2_cases_regen import *  # noqa: E402,F401,F403
from web.app2_cases_regen_save import *  # noqa: E402,F401,F403
from web.app2_cases_save import *  # noqa: E402,F401,F403
from web.app2_questions import *  # noqa: E402,F401,F403
from web.app2_ui_extract import *  # noqa: E402,F401,F403
from web.app2_ui_run import *  # noqa: E402,F401,F403
from web.app2_ui_exec import *  # noqa: E402,F401,F403
from web.app2_ui_exec_done import *  # noqa: E402,F401,F403
from web.app2_ui_progress import *  # noqa: E402,F401,F403
from web.app2_ui_result import *  # noqa: E402,F401,F403
from web.app2_ui_agent import *  # noqa: E402,F401,F403
from web.app2_api import *  # noqa: E402,F401,F403
from web.app2_report import *  # noqa: E402,F401,F403
from web.app2_settings import *  # noqa: E402,F401,F403

# 把 app2 命名空间注入各拆分模块，供其函数按名引用常量与兄弟函数。
import sys as _sys  # noqa: E402
_PARTS = ['app2_api', 'app2_cases_form', 'app2_cases_regen', 'app2_cases_regen_save', 'app2_cases_result', 'app2_cases_risk', 'app2_cases_run', 'app2_cases_save', 'app2_home', 'app2_questions', 'app2_report', 'app2_settings', 'app2_ui_agent', 'app2_ui_exec', 'app2_ui_exec_done', 'app2_ui_extract', 'app2_ui_progress', 'app2_ui_result', 'app2_ui_run']
for _n in _PARTS:
    _mod = _sys.modules['web.' + _n]
    for _k, _v in list(globals().items()):
        if not _k.startswith('__') and _k not in _mod.__dict__:
            setattr(_mod, _k, _v)
